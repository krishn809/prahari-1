import asyncio
import copy
import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from services.api.db import Store
from services.api.schema import ApproveIn, EmergencyGuideIn, EstopIn, IncActIn, ModeIn, PolicyIn, RejectIn, ReportIn, RescueIn, SosIn, WhatIfIn
from services.fleet.orch import Fleet
from services.ingest.emergency import HELPLINES, INDIA_LOCATIONS, analyze_emergency, get_directory, nearest_zone_id, search_locations
from services.ingest.intake import ingest, now_iso, parse_cap
from services.ingest.live import fetch_cap_alerts, get_live_intel
from services.intel.extract import estimate_demand, llm_extract
from services.strategy.check import verify
from services.strategy.ration import make_plan
from sim.run import run_bench

ROOT = Path(__file__).resolve().parent.parent.parent
DATA = ROOT / "data"
WEB = ROOT / "web"


class World:
    def __init__(self, use_db=True):
        self.db = Store() if use_db else None
        self.clients = set()
        self.bench_cache = None
        self.reset(load_seed=False)

    def reset(self, load_seed=True):
        cfg = json.loads((DATA / "india_coastal.json").read_text(encoding="utf-8"))
        self.cfg = copy.deepcopy(cfg)
        self.depots = self.cfg["depots"]
        self.zones = self.cfg["zones"]
        self.roads = self.cfg["roads"]
        self.blocked = set(self.cfg["blocked"])
        self.val = dict(self.cfg["value"])
        self.lam = int(self.cfg["fairness"])
        self.offline = True
        self.seen = set()
        self.dups = 0
        self.incidents = []
        self.inc_seq = 1
        self.sos_seq = 1
        self.sos_log = []
        self.plans = []
        self.active_plan = None
        self.pending_plan = None
        self.plan_seq = 1
        self.recon = []
        self.fleet = Fleet(self.cfg["robots"], self.depots, self.zones, self.cfg["geofence"], bbox=self.cfg.get("bbox"))
        self.bench_cache = None
        if self.db:
            self.db.clear()
            self.db.audit("sys", "reset", f"scenario={self.cfg['name']}")
        if load_seed:
            self.load_wave()
            self.gen_plan(trigger="init")

    def log(self, actor, action, detail):
        if self.db:
            self.db.audit(actor, action, detail)

    def add_reports(self, items, actor="ingest"):
        kept, dups = ingest(items, self.seen)
        self.dups += dups
        added = []
        for rep in kept:
            if self.offline:
                from services.intel.extract import rules_extract
                inc, mode = rules_extract(rep, self.zones, self.inc_seq), "rules"
            else:
                inc, mode = llm_extract(rep, self.zones, self.inc_seq)
            inc["extractor"] = mode
            self.inc_seq += 1
            self.incidents.append(inc)
            added.append(inc)
            if self.db:
                self.db.save_report(rep["source"], rep["kind"], inc)
            if inc["confidence"] < 0.65 and inc["status"] != "flagged":
                self.fleet.add_task("survey", inc["zone"], f"recon:{inc['incident_id']}", prio=inc["severity"], auto=True)
        if added:
            self.log(actor, "reports_ingested", f"kept={len(added)} dups={dups}")
        return added, dups

    def load_wave(self):
        cap_xml = (DATA / "sachet_sample.xml").read_text(encoding="utf-8")
        cap_items = parse_cap(cap_xml)
        rep_items = json.loads((DATA / "reports_seed.json").read_text(encoding="utf-8"))
        return self.add_reports(cap_items + rep_items, actor="feed")

    def gen_plan(self, trigger="manual"):
        dem, sev, recon = estimate_demand(self.zones, self.incidents)
        self.recon = recon
        prev = self.pending_plan or self.active_plan
        p = make_plan(self.depots, self.zones, self.roads, self.blocked, dem, sev, self.val, self.lam, prev=prev)
        chk = verify(p, self.depots, self.zones, self.roads, self.blocked, recon=recon)
        pid = f"PLN-{self.plan_seq:03d}"
        self.plan_seq += 1
        p["id"] = pid
        p["ts"] = now_iso()
        p["trigger"] = trigger
        p["status"] = "pending"
        p["check"] = chk
        p["demand"] = dem
        p["severity"] = sev
        self.pending_plan = p
        self.plans.append(p)
        if len(self.plans) > 20:
            self.plans = self.plans[-20:]
        if self.db:
            self.db.save_plan(pid, "pending", p)
        self.log("strategy", "plan_created", f"{pid} trigger={trigger} solver={p['solver']} ms={p['solve_ms']} diff={p['diff']['total']}")
        return p

    def approve(self, pid, role, actor):
        if role not in ("commander", "admin"):
            raise HTTPException(403, "commander role required")
        p = next((a for a in self.plans if a["id"] == pid), None)
        if not p:
            raise HTTPException(404, "plan not found")
        if not p["check"]["ok"]:
            raise HTTPException(400, "plan failed safety checks")
        p["status"] = "approved"
        p["approved_by"] = actor
        self.active_plan = p
        if self.pending_plan and self.pending_plan["id"] == pid:
            self.pending_plan = None
        if self.db:
            self.db.save_plan(pid, "approved", p)
        self.log(actor, "plan_approved", pid)
        for s in sorted(p["shipments"], key=lambda a: -a["qty"])[:4]:
            self.fleet.add_task(
                "deliver",
                s["zone"],
                f"{pid}:{s['resource']}:{s['qty']}",
                prio=p["severity"].get(s["zone"], 5),
                meta=s,
                auto=False,
            )
        return p

    def reject(self, pid, reason, role, actor):
        if role not in ("commander", "admin", "operator"):
            raise HTTPException(403, "operator or commander role required")
        p = next((a for a in self.plans if a["id"] == pid), None)
        if not p:
            raise HTTPException(404, "plan not found")
        p["status"] = "rejected"
        p["reject_reason"] = reason
        if self.pending_plan and self.pending_plan["id"] == pid:
            self.pending_plan = None
        if self.db:
            self.db.save_plan(pid, "rejected", p, reason=reason)
        self.log(actor, "plan_rejected", f"{pid}: {reason}")
        return p

    def snapshot(self):
        dem, sev, recon = estimate_demand(self.zones, self.incidents)
        return {
            "ts": now_iso(),
            "synthetic": True,
            "scenario": self.cfg["name"],
            "offline": self.offline,
            "depots": self.depots,
            "bbox": self.cfg.get("bbox"),
            "regions": self.cfg.get("regions", {}),
            "zones": {
                z: {**v, "est_demand": dem[z], "est_sev": sev[z]}
                for z, v in self.zones.items()
            },
            "roads": self.roads,
            "blocked": sorted(self.blocked),
            "geofence": self.cfg["geofence"],
            "policy": {"fairness": self.lam, "value": self.val, "severity": {z: self.zones[z]["severity"] for z in self.zones}},
            "incidents": self.incidents[-30:],
            "dups_dropped": self.dups,
            "recon_queue": recon,
            "active_plan": self.active_plan,
            "pending_plan": self.pending_plan,
            "plan_history": [
                {
                    "id": p["id"], "status": p["status"], "trigger": p["trigger"],
                    "worst": p["stats"]["worst_overall"], "fill": p["stats"]["fill_rate"],
                    "ms": p["solve_ms"], "ts": p["ts"],
                }
                for p in reversed(self.plans[-8:])
            ],
            "fleet": self.fleet.snap(),
            "audit": self.db.get_audit(25) if self.db else [],
        }

    async def broadcast(self):
        if not self.clients:
            return
        msg = json.dumps(self.snapshot())
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


IS_SERVERLESS = bool(os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"))
W = World()
_last_tick = time.time()


def tick_if_serverless():
    global _last_tick
    if not IS_SERVERLESS:
        return
    now = time.time()
    dt = min(1.5, max(0.0, now - _last_tick))
    if dt >= 0.2:
        W.fleet.step(dt * 0.6)
        _last_tick = now


async def ticker():
    while True:
        await asyncio.sleep(0.6)
        W.fleet.step(0.35)
        await W.broadcast()


@asynccontextmanager
async def lifespan(_app):
    task = None if IS_SERVERLESS else asyncio.create_task(ticker())
    yield
    if task:
        task.cancel()


app = FastAPI(title="PRAHARI", lifespan=lifespan)


@app.get("/state")
def get_state():
    tick_if_serverless()
    return W.snapshot()


@app.post("/reports")
async def post_report(body: ReportIn):
    added, dups = W.add_reports([{"text": body.text, "kind": body.kind, "source": body.source}], actor="operator")
    plan = W.gen_plan(trigger="report") if added else None
    await W.broadcast()
    return {"added": added, "dups": dups, "plan_id": plan["id"] if plan else None}


@app.post("/plans")
async def post_plan():
    p = W.gen_plan(trigger="manual")
    await W.broadcast()
    return p


@app.post("/plans/{pid}/approve")
async def post_approve(pid: str, body: ApproveIn):
    p = W.approve(pid, body.role, body.actor)
    await W.broadcast()
    return p


@app.post("/plans/{pid}/reject")
async def post_reject(pid: str, body: RejectIn):
    p = W.reject(pid, body.reason, body.role, body.actor)
    await W.broadcast()
    return p


@app.post("/fleet/estop")
async def post_estop(body: EstopIn):
    W.fleet.set_estop(body.on)
    W.log(body.actor, "estop", "ON" if body.on else "OFF")
    await W.broadcast()
    return {"estop": W.fleet.estop}


@app.post("/fleet/{rid}/kill")
async def post_kill(rid: str):
    if not W.fleet.kill(rid):
        raise HTTPException(404, "robot not found")
    W.log("operator", "robot_killed", rid)
    await W.broadcast()
    return {"ok": True, "robot": rid}


@app.post("/fleet/{rid}/revive")
async def post_revive(rid: str):
    if not W.fleet.revive(rid):
        raise HTTPException(404, "robot not found")
    W.log("operator", "robot_revived", rid)
    await W.broadcast()
    return {"ok": True, "robot": rid}


@app.post("/roads/{eid}/toggle")
async def toggle_road(eid: str):
    if not any(e["id"] == eid for e in W.roads):
        raise HTTPException(404, "road not found")
    if eid in W.blocked:
        W.blocked.remove(eid)
        act = "road_opened"
    else:
        W.blocked.add(eid)
        act = "road_blocked"
    W.log("operator", act, eid)
    p = W.gen_plan(trigger=f"{act}:{eid}")
    await W.broadcast()
    return {"road": eid, "blocked": eid in W.blocked, "plan_id": p["id"], "diff": p["diff"]}


@app.post("/policy")
async def post_policy(body: PolicyIn):
    if body.fairness is not None:
        W.lam = body.fairness
    if body.value:
        for k, v in body.value.items():
            if k in W.val:
                W.val[k] = max(1, int(v))
    if body.severity:
        for z, v in body.severity.items():
            if z in W.zones:
                W.zones[z]["severity"] = max(1, min(10, int(v)))
    W.bench_cache = None
    W.log(body.actor, "policy_updated", f"lam={W.lam} val={W.val}")
    p = W.gen_plan(trigger="policy")
    await W.broadcast()
    return {"policy": {"fairness": W.lam, "value": W.val}, "plan_id": p["id"]}


@app.post("/mode")
async def post_mode(body: ModeIn):
    W.offline = body.offline
    if body.link_ok is not None:
        W.fleet.link_ok = body.link_ok
    W.log(body.actor, "mode_change", f"offline={W.offline} link={W.fleet.link_ok}")
    await W.broadcast()
    return {"offline": W.offline, "link_ok": W.fleet.link_ok}


@app.post("/sim/seed")
async def sim_seed():
    added, dups = W.load_wave()
    p = W.gen_plan(trigger="cap_wave")
    await W.broadcast()
    return {"added": len(added), "dups": dups, "plan_id": p["id"]}


@app.get("/live/intel")
def get_live(refresh: int = 0):
    return get_live_intel(force=bool(refresh))


@app.post("/live/ingest")
async def live_ingest():
    cap_items, src, is_live = fetch_cap_alerts(allow_network=True)
    added, dups = W.add_reports(cap_items, actor=src)
    p = W.gen_plan(trigger="live_sachet" if is_live else "cached_sachet") if added else (W.pending_plan or W.active_plan)
    await W.broadcast()
    return {
        "live": is_live,
        "source": src,
        "added": len(added),
        "dups": dups,
        "plan_id": p["id"] if p else None,
    }


@app.get("/emergency/locations")
def emergency_locations():
    return get_directory()


@app.get("/emergency/search")
def emergency_search(q: str = ""):
    return search_locations(q, allow_network=True)


@app.post("/emergency/guide")
def emergency_guide(body: EmergencyGuideIn):
    return analyze_emergency(
        state=body.state,
        district=body.district,
        taluka=body.taluka,
        city=body.city,
        emergency_type=body.emergency_type,
        people_affected=body.people_affected,
        danger_level=body.danger_level,
        description=body.description,
        lat=body.lat,
        lon=body.lon,
        allow_network=True,
    )


@app.post("/emergency/sos")
async def emergency_sos(body: SosIn):
    lat, lon = body.lat, body.lon
    if lat is None or lon is None:
        m = next(
            (r for r in INDIA_LOCATIONS if r["city"].lower() == (body.city or "").lower()),
            None,
        ) or next(
            (r for r in INDIA_LOCATIONS if r["district"].lower() == (body.district or "").lower()),
            None,
        ) or next(
            (r for r in INDIA_LOCATIONS if r["state"].lower() == (body.state or "").lower()),
            INDIA_LOCATIONS[0],
        )
        lat, lon = m["lat"], m["lon"]

    zid = nearest_zone_id(float(lat), float(lon), W.zones)
    sos_id = f"SOS-{W.sos_seq:03d}"
    W.sos_seq += 1
    inc_id = f"INC-{W.inc_seq:04d}"
    W.inc_seq += 1

    place = ", ".join([p for p in (body.city, body.taluka, body.district, body.state) if p]) or W.zones[zid]["name"]
    et_low = body.emergency_type.lower()
    inc_type = (
        "medical_need" if "medical" in et_low
        else ("flood_trapped" if "flood" in et_low or "surge" in et_low or "cyclone" in et_low else "relief_request")
    )
    res_list = ["water", "medkit"] if "medical" in et_low else ["water", "medkit", "food"]

    inc = {
        "incident_id": inc_id,
        "zone": zid,
        "type": inc_type,
        "location": {"lat": round(float(lat), 5), "lon": round(float(lon), 5), "accuracy_m": 25},
        "people_affected": {"estimate": int(body.people_affected), "low": int(body.people_affected), "high": int(body.people_affected)},
        "severity": 10,
        "confidence": 0.96,
        "resources": res_list,
        "sources": [f"sos:{sos_id}"],
        "status": "verified",
        "flags": ["sos_priority"],
        "raw": f"[SOS {sos_id}] {body.emergency_type} at {place}: {body.description}"[:160],
        "observed_at": now_iso(),
        "extractor": "sos_direct",
    }
    W.incidents.append(inc)
    if W.db:
        W.db.save_report(f"sos:{sos_id}", "field", inc)

    task = W.fleet.add_task(
        "rescue",
        zid,
        f"{sos_id}:{zid}",
        prio=10,
        meta={"note": f"SOS {sos_id} — {body.emergency_type} at {place}"},
        auto=False,
    )
    W.log(body.actor, "sos_triggered", f"{sos_id} {body.emergency_type} @ {place} ({round(float(lat),4)},{round(float(lon),4)}) -> {zid}")
    plan = W.gen_plan(trigger=f"sos:{sos_id}")

    share_text = (
        f"SOS {sos_id} | {body.emergency_type} | Danger: {body.danger_level} | "
        f"People: {body.people_affected} | Location: {place} "
        f"({round(float(lat),5)}, {round(float(lon),5)}) | Details: {body.description[:180]}"
    )
    receipt = {
        "sos_id": sos_id,
        "incident_id": inc_id,
        "zone": zid,
        "zone_name": W.zones[zid]["name"],
        "plan_id": plan["id"],
        "task_id": task["id"] if task else None,
        "assigned_unit": task["bot_id"] if task else None,
        "estop_active": W.fleet.estop,
        "place": place,
        "lat": round(float(lat), 5),
        "lon": round(float(lon), 5),
        "ts": now_iso(),
        "share_text": share_text,
        "helplines": HELPLINES,
    }
    W.sos_log.append(receipt)
    await W.broadcast()
    return receipt


@app.post("/sim/reset")
async def sim_reset():
    W.reset(load_seed=False)
    await W.broadcast()
    return {"ok": True}


@app.post("/whatif")
def post_whatif(body: WhatIfIn):
    blk = set(W.blocked) | {e for e in body.block if any(r["id"] == e for r in W.roads)}
    lam = W.lam if body.fairness is None else body.fairness
    val = dict(W.val)
    if body.value:
        for k, v in body.value.items():
            if k in val:
                val[k] = max(1, int(v))
    dem, sev, recon = estimate_demand(W.zones, W.incidents)
    if body.severity:
        for z, v in body.severity.items():
            if z in sev:
                sev[z] = max(1, min(10, int(v)))
    cur_p = W.pending_plan or W.active_plan
    p = make_plan(W.depots, W.zones, W.roads, blk, dem, sev, val, lam, prev=cur_p)
    p["check"] = verify(p, W.depots, W.zones, W.roads, blk, recon=recon)
    p["delta_worst"] = round(p["stats"]["worst_overall"] - (cur_p["stats"]["worst_overall"] if cur_p else 0.0), 1)
    p["delta_fill"] = round(p["stats"]["fill_rate"] - (cur_p["stats"]["fill_rate"] if cur_p else 0.0), 1)
    return p


@app.post("/incidents/{iid}/verify")
async def verify_inc(iid: str, body: IncActIn):
    inc = next((a for a in W.incidents if a["incident_id"] == iid), None)
    if not inc:
        raise HTTPException(404, "incident not found")
    inc["status"] = "verified"
    inc["confidence"] = max(inc["confidence"], 0.85)
    inc["flags"] = [f for f in inc.get("flags", []) if f != "rumor_marker"]
    W.log(body.actor, "incident_verified", f"{iid} ({inc['zone']})")
    p = W.gen_plan(trigger=f"verify:{iid}")
    await W.broadcast()
    return {"incident": inc, "plan_id": p["id"]}


@app.post("/incidents/{iid}/dismiss")
async def dismiss_inc(iid: str, body: IncActIn):
    idx = next((i for i, a in enumerate(W.incidents) if a["incident_id"] == iid), None)
    if idx is None:
        raise HTTPException(404, "incident not found")
    inc = W.incidents.pop(idx)
    W.log(body.actor, "incident_dismissed", f"{iid} ({inc['zone']})")
    p = W.gen_plan(trigger=f"dismiss:{iid}")
    await W.broadcast()
    return {"removed": iid, "plan_id": p["id"]}


@app.post("/fleet/rescue")
async def post_rescue(body: RescueIn):
    if body.zone not in W.zones:
        raise HTTPException(404, "zone not found")
    t = W.fleet.add_task("rescue", body.zone, f"rescue:{body.zone}", prio=10, meta={"note": body.note}, auto=False)
    if not t:
        raise HTTPException(400, "could not queue rescue task")
    W.log(body.actor, "rescue_dispatched", f"{body.zone} -> {t['id']} ({t['bot_id'] or 'queued'})")
    await W.broadcast()
    return t


@app.get("/export")
def get_export():
    return {
        "exported_at": now_iso(),
        "scenario": W.cfg["name"],
        "synthetic": True,
        "policy": {"fairness": W.lam, "value": W.val},
        "blocked": sorted(W.blocked),
        "active_plan": W.active_plan,
        "pending_plan": W.pending_plan,
        "incidents": W.incidents,
        "audit": W.db.get_audit(200) if W.db else [],
    }


@app.get("/metrics")
def get_metrics(fresh: int = 0, seeds: int = 30):
    if fresh or W.bench_cache is None:
        cfg = copy.deepcopy(W.cfg)
        cfg["fairness"] = W.lam
        cfg["value"] = dict(W.val)
        W.bench_cache = run_bench(max(5, min(50, seeds)), cfg)
    return W.bench_cache


@app.websocket("/stream")
async def ws_stream(ws: WebSocket):
    await ws.accept()
    W.clients.add(ws)
    await ws.send_text(json.dumps(W.snapshot()))
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        W.clients.discard(ws)


if WEB.exists():
    app.mount("/static", StaticFiles(directory=str(WEB)), name="static")

    @app.get("/")
    def index():
        return FileResponse(str(WEB / "index.html"))

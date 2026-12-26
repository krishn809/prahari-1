import json
import unittest
from pathlib import Path
from fastapi import HTTPException
from fastapi.testclient import TestClient

from services.api.app import World, app
from services.fleet.orch import Fleet
from services.ingest.intake import ingest, parse_cap
from services.intel.extract import estimate_demand, rules_extract
from services.strategy.check import verify
from services.strategy.ration import make_plan
from sim.run import load_city, run_bench

ROOT = Path(__file__).resolve().parent.parent


class TestPrahari(unittest.TestCase):
    def setUp(self):
        self.cfg = load_city()

    def test_readme_sample(self):
        depots = {
            "D1": {"stock": {"water": 600, "medkit": 40}},
            "D2": {"stock": {"water": 300, "medkit": 20}},
        }
        zones = {
            "Z1": {"severity": 5, "demand": {"water": 500, "medkit": 30}},
            "Z2": {"severity": 8, "demand": {"water": 400, "medkit": 50}},
            "Z3": {"severity": 3, "demand": {"water": 300, "medkit": 10}},
        }
        roads = [
            {"id": "e1", "a": "D1", "b": "Z1", "t": 5},
            {"id": "e2", "a": "D1", "b": "Z2", "t": 5},
            {"id": "e3", "a": "D1", "b": "Z3", "t": 5},
            {"id": "e4", "a": "D2", "b": "Z1", "t": 5},
            {"id": "e5", "a": "D2", "b": "Z2", "t": 5},
            {"id": "e6", "a": "D2", "b": "Z3", "t": 5},
        ]
        dem = {z: dict(v["demand"]) for z, v in zones.items()}
        sev = {z: v["severity"] for z, v in zones.items()}
        p = make_plan(depots, zones, roads, ["e4"], dem, sev, {"water": 1, "medkit": 6}, lam=50)
        self.assertTrue(verify(p, depots, zones, roads, ["e4"])["ok"])
        self.assertLessEqual(p["stats"]["worst"]["water"], 26.0)
        self.assertLessEqual(p["stats"]["worst"]["medkit"], 36.0)
        for s in p["shipments"]:
            self.assertNotIn("e4", s["edges"])

    def test_invariants_and_safety_gate(self):
        c = self.cfg
        dem = {z: dict(v["demand"]) for z, v in c["zones"].items()}
        sev = {z: v["severity"] for z, v in c["zones"].items()}
        p = make_plan(c["depots"], c["zones"], c["roads"], c["blocked"], dem, sev, c["value"], lam=50)
        chk = verify(p, c["depots"], c["zones"], c["roads"], c["blocked"])
        self.assertTrue(chk["ok"], chk["errors"])
        used = {}
        for s in p["shipments"]:
            self.assertIsInstance(s["qty"], int)
            self.assertGreater(s["qty"], 0)
            used[(s["depot"], s["resource"])] = used.get((s["depot"], s["resource"]), 0) + s["qty"]
        for (d, r), q in used.items():
            self.assertLessEqual(q, c["depots"][d]["stock"][r])

        bad = {"shipments": [{"depot": "MUM-DEP", "zone": "MUM", "resource": "medkit", "qty": 9999, "edges": ["ADYR-BR"]}],
               "stats": p["stats"]}
        bad_chk = verify(bad, c["depots"], c["zones"], c["roads"], ["ADYR-BR"])
        self.assertFalse(bad_chk["ok"])
        self.assertGreaterEqual(len(bad_chk["errors"]), 2)

    def test_ingest_cap_dedup_hindi_and_injection(self):
        xml = (ROOT / "data" / "sachet_sample.xml").read_text(encoding="utf-8")
        caps = parse_cap(xml)
        self.assertEqual(len(caps), 2)
        reps = json.loads((ROOT / "data" / "reports_seed.json").read_text(encoding="utf-8"))
        seen = set()
        kept, dups = ingest(caps + reps, seen)
        self.assertEqual(dups, 1)

        incs = [rules_extract(r, self.cfg["zones"], i + 1) for i, r in enumerate(kept)]
        hi = [a for a in incs if "CHN" in a["zone"] and "फंसे" in a["raw"]]
        self.assertTrue(hi and hi[0]["type"] == "flood_trapped")

        inj = [a for a in incs if "prompt_injection" in a["flags"]]
        self.assertEqual(len(inj), 1)
        self.assertEqual(inj[0]["status"], "flagged")
        self.assertLess(inj[0]["confidence"], 0.4)

        dem, _, recon = estimate_demand(self.cfg["zones"], incs)
        self.assertEqual(dem["CUD"]["medkit"], self.cfg["zones"]["CUD"]["demand"]["medkit"])
        self.assertIsInstance(recon, list)

    def test_fleet_auction_kill_and_estop(self):
        c = self.cfg
        fl = Fleet(c["robots"], c["depots"], c["zones"], c["geofence"], bbox=c["bbox"])
        t = fl.add_task("survey", "MUM", "recon:1", prio=8, auto=True)
        self.assertEqual(t["state"], "ACTIVE")
        owner = t["bot_id"]
        self.assertIn(owner, ("GARUDA-1", "GARUDA-2"))

        snap = fl.snap()
        self.assertIn("lat", snap["robots"][0])
        self.assertIn("lon", snap["robots"][0])

        fl.kill(owner)
        self.assertEqual(t["state"], "ACTIVE")
        self.assertNotEqual(t["bot_id"], owner)

        fl.set_estop(True)
        bx, by = fl.bots[t["bot_id"]]["x"], fl.bots[t["bot_id"]]["y"]
        fl.step(1.0)
        self.assertEqual(fl.bots[t["bot_id"]]["x"], bx)
        self.assertEqual(fl.bots[t["bot_id"]]["y"], by)

    def test_world_roles_and_replan_diff(self):
        w = World(use_db=False)
        w.load_wave()
        p1 = w.gen_plan("t1")
        with self.assertRaises(HTTPException) as ctx:
            w.approve(p1["id"], role="viewer", actor="u1")
        self.assertEqual(ctx.exception.status_code, 403)
        w.approve(p1["id"], role="commander", actor="NDMA-IC-01")
        w.blocked.add("NH48-M")
        p2 = w.gen_plan("cut:NH48-M")
        self.assertGreater(p2["diff"]["total"], 0)
        self.assertTrue(p2["check"]["ok"])

    def test_api_smoke(self):
        cl = TestClient(app)
        self.assertEqual(cl.get("/").status_code, 200)
        st = cl.get("/state")
        self.assertEqual(st.status_code, 200)
        self.assertIn("regions", st.json())
        self.assertIn("MUM", st.json()["zones"])
        self.assertIn("CHN", st.json()["zones"])
        self.assertIn("BOB", st.json()["zones"])
        r = cl.post("/sim/seed")
        self.assertEqual(r.status_code, 200)
        r2 = cl.post("/roads/ATAL-BR/toggle")
        self.assertEqual(r2.status_code, 200)
        self.assertIn("diff", r2.json())
        self.assertEqual(cl.post("/fleet/estop", json={"on": True}).json()["estop"], True)
        self.assertEqual(cl.post("/fleet/estop", json={"on": False}).json()["estop"], False)

        wi = cl.post("/whatif", json={"block": ["GODA-BR"]})
        self.assertEqual(wi.status_code, 200)
        self.assertIn("delta_worst", wi.json())
        incs = cl.get("/state").json()["incidents"]
        unv = [a for a in incs if a["status"] != "verified"]
        if unv:
            iid = unv[0]["incident_id"]
            self.assertEqual(cl.post(f"/incidents/{iid}/verify", json={}).status_code, 200)
            self.assertEqual(cl.post(f"/incidents/{iid}/dismiss", json={}).status_code, 200)
        self.assertEqual(cl.post("/fleet/rescue", json={"zone": "CHN"}).status_code, 200)
        self.assertEqual(cl.get("/export").status_code, 200)

        live = cl.get("/live/intel")
        self.assertEqual(live.status_code, 200)
        sites = live.json()["sites"]
        for k in ("mumbai", "chennai", "bay_of_bengal"):
            self.assertIn(k, sites)

        # Emergency Intelligence Guide & SOS
        locs = cl.get("/emergency/locations")
        self.assertEqual(locs.status_code, 200)
        self.assertEqual(len(locs.json()["helplines"]), 5)
        self.assertGreater(len(locs.json()["locations"]), 20)

        srch = cl.get("/emergency/search?q=Palghar")
        self.assertEqual(srch.status_code, 200)
        self.assertGreaterEqual(len(srch.json()["results"]), 1)

        guide = cl.post("/emergency/guide", json={
            "state": "Maharashtra",
            "district": "Palghar",
            "taluka": "Palghar",
            "city": "Palghar",
            "emergency_type": "Flood / Waterlogging",
            "people_affected": 4,
            "danger_level": "Yes — immediate danger",
            "description": "Water entered ground floor near main road, elderly person needs assistance.",
        })
        self.assertEqual(guide.status_code, 200)
        gj = guide.json()
        self.assertIn("verified_facts", gj)
        self.assertIn("ai_guidance", gj)
        self.assertEqual(gj["ai_guidance"]["priority_level"], "CRITICAL")
        self.assertGreaterEqual(len(gj["ai_guidance"]["immediate_steps"]), 3)

        sos = cl.post("/emergency/sos", json={
            "state": "Maharashtra",
            "district": "Mumbai Suburban",
            "taluka": "Kurla",
            "city": "Mumbai (Kurla East)",
            "emergency_type": "Flood / Waterlogging",
            "people_affected": 5,
            "danger_level": "Yes — immediate danger",
            "description": "Family stranded on first floor near Mithi River.",
        })
        self.assertEqual(sos.status_code, 200)
        sj = sos.json()
        self.assertTrue(sj["sos_id"].startswith("SOS-"))
        self.assertEqual(sj["zone"], "MUM")
        self.assertIn("share_text", sj)
        # Confirm SOS logged in PRAHARI incidents & audit trail
        after = cl.get("/state").json()
        self.assertTrue(any(i["incident_id"] == sj["incident_id"] for i in after["incidents"]))
        self.assertTrue(any(a["action"] == "sos_triggered" for a in after["audit"]))

    def test_benchmark_30_seeds(self):
        r = run_bench(30, self.cfg)
        self.assertEqual(r["seeds"], 30)
        pm = r["methods"]["prahari"]
        gm = r["methods"]["greedy"]
        fm = r["methods"]["fcfs"]
        self.assertLess(pm["worst_pct_mean"], gm["worst_pct_mean"])
        self.assertLess(pm["worst_pct_mean"], fm["worst_pct_mean"])
        self.assertLess(pm["solve_ms_mean"], 2000)


if __name__ == "__main__":
    unittest.main()

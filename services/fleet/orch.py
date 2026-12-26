import math
import time


def dist(ax, ay, bx, by):
    return math.hypot(ax - bx, ay - by)


def bid(bot, task):
    if not bot["alive"] or bot["estop"] or bot["status"] in ("DEAD", "RETURNING", "OFFLINE"):
        return None
    if bot["bat"] < 18:
        return None
    d = dist(bot["x"], bot["y"], task["tx"], task["ty"])
    tt = d / max(1, bot["speed"])
    bat_pen = max(0.0, (45 - bot["bat"]) * 0.4)
    mismatch = 0.0 if task["kind"] in bot["cap"] else 80.0
    if task["kind"] == "rescue" and "rescue" not in bot["cap"]:
        return None
    bonus = task.get("prio", 5) * 0.6
    return round(tt + bat_pen + mismatch - bonus, 2)


class Fleet:
    def __init__(self, robots, depots, zones, geofence, bbox=None):
        self.depots = depots
        self.zones = zones
        self.geo = geofence
        self.bbox = bbox
        self.estop = False
        self.link_ok = True
        self.bots = {}
        self.tasks = []
        self.tid = 1
        self.events = []
        for r in robots:
            self.bots[r["id"]] = {
                "id": r["id"],
                "kind": r["kind"],
                "x": float(r["x"]),
                "y": float(r["y"]),
                "home": r["home"],
                "bat": float(r["bat"]),
                "speed": float(r["speed"]),
                "cap": list(r["cap"]),
                "alive": True,
                "estop": False,
                "status": "IDLE",
                "task_id": None,
                "hb": time.time(),
            }

    def log(self, msg):
        self.events.append({"ts": round(time.time(), 1), "msg": msg})
        if len(self.events) > 60:
            self.events = self.events[-60:]

    def in_geo(self, x, y):
        g = self.geo
        return g["x"] <= x <= g["x"] + g["w"] and g["y"] <= y <= g["y"] + g["h"]

    def add_task(self, kind, zone, label, prio=5, meta=None, auto=False):
        z = self.zones[zone]
        if kind == "survey" and not self.in_geo(z["x"], z["y"]):
            return None
        for t in self.tasks:
            if t["kind"] == kind and t["zone"] == zone and t["label"] == label and t["state"] in ("PENDING", "ASSIGNED", "ACTIVE"):
                return t
        t = {
            "id": f"T-{self.tid:03d}",
            "kind": kind,
            "zone": zone,
            "label": label,
            "tx": float(z["x"]),
            "ty": float(z["y"]),
            "prio": prio,
            "state": "PENDING",
            "bot_id": None,
            "auto": auto,
            "meta": meta or {},
        }
        self.tid += 1
        self.tasks.append(t)
        self.auction()
        return t

    def auction(self):
        if self.estop:
            return []
        out = []
        pend = sorted([t for t in self.tasks if t["state"] == "PENDING"], key=lambda a: -a["prio"])
        for t in pend:
            best = None
            for b in self.bots.values():
                if b["task_id"] is not None:
                    continue
                if not self.link_ok and not t["auto"]:
                    continue
                sc = bid(b, t)
                if sc is None:
                    continue
                if best is None or sc < best[0]:
                    best = (sc, b)
            if best:
                sc, b = best
                t["state"] = "ASSIGNED"
                t["bot_id"] = b["id"]
                t["bid"] = sc
                b["task_id"] = t["id"]
                b["status"] = "ACTIVE"
                t["state"] = "ACTIVE"
                self.log(f"{t['id']} ({t['kind']} {t['zone']}) -> {b['id']} bid={sc}")
                out.append({"task": t["id"], "bot": b["id"], "bid": sc})
        return out

    def set_estop(self, on):
        self.estop = bool(on)
        for b in self.bots.values():
            b["estop"] = self.estop
            if self.estop and b["alive"]:
                b["status"] = "ESTOP"
            elif not self.estop and b["alive"]:
                b["status"] = "ACTIVE" if b["task_id"] else "IDLE"
        self.log("EMERGENCY STOP ON" if self.estop else "estop cleared")

    def kill(self, rid):
        b = self.bots.get(rid)
        if not b:
            return False
        b["alive"] = False
        b["status"] = "DEAD"
        tid = b["task_id"]
        b["task_id"] = None
        if tid:
            for t in self.tasks:
                if t["id"] == tid and t["state"] in ("ASSIGNED", "ACTIVE"):
                    t["state"] = "FAILED"
                    t["bot_id"] = None
                    self.log(f"{rid} lost heartbeat; re-auctioning {tid}")
                    t["state"] = "PENDING"
        else:
            self.log(f"{rid} offline")
        self.auction()
        return True

    def revive(self, rid):
        b = self.bots.get(rid)
        if not b:
            return False
        b["alive"] = True
        b["bat"] = max(b["bat"], 75.0)
        b["hb"] = time.time()
        b["status"] = "ESTOP" if self.estop else "IDLE"
        self.log(f"{rid} back online")
        self.auction()
        return True

    def step(self, dt=1.0):
        now = time.time()
        if self.estop:
            return
        for b in self.bots.values():
            if not b["alive"]:
                continue
            if now - b["hb"] > 5.0 and b["status"] == "OFFLINE":
                continue
            b["hb"] = now
            hp = self.depots[b["home"]]
            if b["task_id"] is None:
                d_h = dist(b["x"], b["y"], hp["x"], hp["y"])
                if not self.link_ok or b["bat"] < 20:
                    if d_h > 6:
                        sp = b["speed"] * dt
                        b["x"] += (hp["x"] - b["x"]) / d_h * min(sp, d_h)
                        b["y"] += (hp["y"] - b["y"]) / d_h * min(sp, d_h)
                        b["status"] = "RETURNING"
                    else:
                        b["status"] = "IDLE"
                        b["bat"] = min(100.0, b["bat"] + 3.0 * dt)
                elif d_h < 12:
                    b["bat"] = min(100.0, b["bat"] + 2.5 * dt)
                continue

            t = next((a for a in self.tasks if a["id"] == b["task_id"]), None)
            if not t:
                b["task_id"] = None
                b["status"] = "IDLE"
                continue
            if b["bat"] < 15:
                t["state"] = "PENDING"
                t["bot_id"] = None
                b["task_id"] = None
                b["status"] = "RETURNING"
                self.log(f"{b['id']} low battery, handed off {t['id']}")
                self.auction()
                continue

            d = dist(b["x"], b["y"], t["tx"], t["ty"])
            sp = b["speed"] * dt
            if d <= sp + 2:
                b["x"], b["y"] = t["tx"], t["ty"]
                t["state"] = "DONE"
                b["task_id"] = None
                b["status"] = "IDLE"
                self.log(f"{b['id']} completed {t['id']} ({t['zone']})")
            else:
                b["x"] += (t["tx"] - b["x"]) / d * sp
                b["y"] += (t["ty"] - b["y"]) / d * sp
                b["bat"] = max(0.0, b["bat"] - (0.35 if b["kind"] == "drone" else 0.18) * dt)
        self.auction()

    def _xy_to_latlon(self, x, y):
        if not self.bbox:
            return None, None
        w = float(self.bbox.get("w", 1000))
        h = float(self.bbox.get("h", 620))
        lat0 = float(self.bbox.get("lat0", 9.5))
        lon0 = float(self.bbox.get("lon0", 71.0))
        dlat = float(self.bbox.get("dlat", 11.5))
        dlon = float(self.bbox.get("dlon", 16.5))
        lat = round((lat0 + dlat) - (float(y) / h) * dlat, 5)
        lon = round(lon0 + (float(x) / w) * dlon, 5)
        return lat, lon

    def snap(self):
        out_bots = []
        for b in self.bots.values():
            lat, lon = self._xy_to_latlon(b["x"], b["y"])
            row = {
                "id": b["id"],
                "kind": b["kind"],
                "home": b["home"],
                "x": round(b["x"], 1),
                "y": round(b["y"], 1),
                "bat": round(b["bat"], 1),
                "status": b["status"],
                "alive": b["alive"],
                "task_id": b["task_id"],
                "cap": b["cap"],
            }
            if lat is not None and lon is not None:
                row["lat"] = lat
                row["lon"] = lon
            out_bots.append(row)
        return {
            "estop": self.estop,
            "link_ok": self.link_ok,
            "robots": out_bots,
            "tasks": self.tasks[-30:],
            "events": self.events[-15:],
        }

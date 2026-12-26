from services.strategy.router import route_matrix


def verify(plan, depots, zones, roads, blocked, recon=None):
    errs = []
    warns = []
    used = {}
    routes = route_matrix(depots.keys(), zones.keys(), roads, blocked)
    b = set(blocked or [])

    for s in plan["shipments"]:
        d, z, r, q = s["depot"], s["zone"], s["resource"], s["qty"]
        if not isinstance(q, int) or q < 0:
            errs.append(f"bad qty {q} for {d}->{z} {r}")
        if (d, z) not in routes:
            errs.append(f"unreachable route {d}->{z}")
        if any(e in b for e in s.get("edges", [])):
            errs.append(f"shipment uses blocked edge {d}->{z}")
        used[(d, r)] = used.get((d, r), 0) + q

    for (d, r), q in used.items():
        cap = depots.get(d, {}).get("stock", {}).get(r, 0)
        if q > cap:
            errs.append(f"stock exceeded {d} {r}: {q} > {cap}")

    for z, row in plan["stats"]["by_zone"].items():
        if row["pct_short"] > 65:
            warns.append(f"{z} high shortfall ({row['pct_short']}%)")
    if recon:
        warns.append(f"{len(recon)} unverified report(s) queued for drone survey")

    return {
        "ok": len(errs) == 0,
        "errors": errs,
        "warnings": warns,
        "requires_approval": True,
        "autonomy": "one_click_approval",
    }

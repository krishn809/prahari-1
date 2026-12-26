import time
from services.strategy.router import route_matrix
from services.strategy.baselines import greedy_alloc

try:
    import numpy as np
    from scipy.optimize import Bounds, LinearConstraint, milp
    HAS_SCIPY = True
except Exception:
    np = None
    HAS_SCIPY = False

try:
    from ortools.sat.python import cp_model
    HAS_OR = True
except Exception:
    HAS_OR = False


def solve_fair_py(deps, zns, res, stock, demand, sev, val, routes, lam):
    if lam <= 0:
        return greedy_alloc(deps, zns, res, stock, demand, sev, val, routes), {}, "fair_py_greedy"
    rem = {d: dict(stock[d]) for d in deps}
    got = {(z, r): 0 for z in zns for r in res}
    x = {}
    for r in sorted(res, key=lambda k: -val.get(k, 1)):
        active = [z for z in zns if demand[z].get(r, 0) > 0 and any((d, z) in routes for d in deps)]
        while active:
            best_z = max(active, key=lambda z: ((demand[z][r] - got[(z, r)]) / demand[z][r], sev.get(z, 5)))
            need_left = demand[best_z][r] - got[(best_z, r)]
            if need_left <= 0:
                active.remove(best_z)
                continue
            cands = sorted([d for d in deps if (d, best_z) in routes and rem[d].get(r, 0) > 0], key=lambda d: routes[(d, best_z)]["t"])
            if not cands:
                active.remove(best_z)
                continue
            d = cands[0]
            step = max(1, min(need_left, rem[d][r], max(1, demand[best_z][r] // 20)))
            x[(d, best_z, r)] = x.get((d, best_z, r), 0) + step
            rem[d][r] -= step
            got[(best_z, r)] += step
    worst = {}
    for r in res:
        ps = [100.0 * (demand[z][r] - got[(z, r)]) / demand[z][r] for z in zns if demand[z].get(r, 0) > 0]
        worst[r] = round(max(ps), 1) if ps else 0.0
    return x, worst, "fair_py_heuristic"


def solve_or(deps, zns, res, stock, demand, sev, val, routes, lam, prev_x=None):
    m = cp_model.CpModel()
    x, u = {}, {}
    w = {r: m.new_int_var(0, 100, f"w_{r}") for r in res}
    for d in deps:
        for z in zns:
            if (d, z) not in routes:
                continue
            for r in res:
                need = demand[z].get(r, 0)
                if need > 0 and stock[d].get(r, 0) > 0:
                    x[(d, z, r)] = m.new_int_var(0, min(need, stock[d][r]), f"x_{d}_{z}_{r}")
    for d in deps:
        for r in res:
            vars_d = [x[(d, z, r)] for z in zns if (d, z, r) in x]
            if vars_d:
                m.add(sum(vars_d) <= stock[d].get(r, 0))
    for z in zns:
        for r in res:
            need = demand[z].get(r, 0)
            if need <= 0:
                continue
            u[(z, r)] = m.new_int_var(0, need, f"u_{z}_{r}")
            inc = [x[(d, z, r)] for d in deps if (d, z, r) in x]
            m.add(u[(z, r)] == need - (sum(inc) if inc else 0))
            m.add(100 * u[(z, r)] <= w[r] * need)

    obj = [sev[z] * val[r] * u[(z, r)] * 100 for (z, r) in u]
    obj += [int(lam * val[r] * 100) * w[r] for r in res]
    obj += [int(routes[(d, z)]["t"] * 2) * v for (d, z, r), v in x.items()]
    if prev_x:
        for k, v in x.items():
            pv = prev_x.get(k, 0)
            diff = m.new_int_var(0, demand[k[1]][k[2]], f"df_{k[0]}_{k[1]}_{k[2]}")
            m.add(diff >= v - pv)
            m.add(diff >= pv - v)
            obj.append(diff)
    m.minimize(sum(obj))

    sv = cp_model.CpSolver()
    sv.parameters.max_time_in_seconds = 5
    st = sv.solve(m)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, None, "infeasible"
    out_x = {k: int(sv.value(v)) for k, v in x.items() if sv.value(v) > 0}
    out_w = {r: int(sv.value(w[r])) for r in res}
    return out_x, out_w, "ortools_" + sv.status_name(st).lower()


def solve_milp(deps, zns, res, stock, demand, sev, val, routes, lam, prev_x=None):
    x_keys = [
        (d, z, r)
        for d in deps for z in zns for r in res
        if (d, z) in routes and demand[z].get(r, 0) > 0 and stock[d].get(r, 0) > 0
    ]
    u_keys = [(z, r) for z in zns for r in res if demand[z].get(r, 0) > 0]
    w_keys = list(res)
    df_keys = [k for k in x_keys if prev_x and k in prev_x]

    nx, nu, nw, nd = len(x_keys), len(u_keys), len(w_keys), len(df_keys)
    n = nx + nu + nw + nd
    ix = {k: i for i, k in enumerate(x_keys)}
    iu = {k: nx + i for i, k in enumerate(u_keys)}
    iw = {r: nx + nu + i for i, r in enumerate(w_keys)}
    idf = {k: nx + nu + nw + i for i, k in enumerate(df_keys)}

    c = np.zeros(n)
    lb = np.zeros(n)
    ub = np.zeros(n)
    integ = np.ones(n, dtype=int)

    for k, i in ix.items():
        d, z, r = k
        ub[i] = min(demand[z][r], stock[d][r])
        c[i] = routes[(d, z)]["t"] * 0.02
    for k, i in iu.items():
        z, r = k
        ub[i] = demand[z][r]
        c[i] = sev[z] * val[r]
    for r, i in iw.items():
        ub[i] = 100.0
        c[i] = lam * val[r]
        integ[i] = 0
    for k, i in idf.items():
        ub[i] = demand[k[1]][k[2]]
        c[i] = 0.01

    rows, lo, hi = [], [], []

    for d in deps:
        for r in res:
            cols = [ix[(d, z, r)] for z in zns if (d, z, r) in ix]
            if not cols:
                continue
            row = np.zeros(n)
            row[cols] = 1.0
            rows.append(row)
            lo.append(-np.inf)
            hi.append(stock[d].get(r, 0))

    for z, r in u_keys:
        need = demand[z][r]
        row = np.zeros(n)
        row[iu[(z, r)]] = 1.0
        for d in deps:
            if (d, z, r) in ix:
                row[ix[(d, z, r)]] = 1.0
        rows.append(row)
        lo.append(need)
        hi.append(need)

        rw = np.zeros(n)
        rw[iu[(z, r)]] = 100.0
        rw[iw[r]] = -float(need)
        rows.append(rw)
        lo.append(-np.inf)
        hi.append(0.0)

    if prev_x:
        for k, i in idf.items():
            pv = prev_x[k]
            r1 = np.zeros(n)
            r1[i] = 1.0
            r1[ix[k]] = -1.0
            rows.append(r1)
            lo.append(-pv)
            hi.append(np.inf)

            r2 = np.zeros(n)
            r2[i] = 1.0
            r2[ix[k]] = 1.0
            rows.append(r2)
            lo.append(pv)
            hi.append(np.inf)

    res_opt = milp(
        c=c,
        integrality=integ,
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(np.vstack(rows), lo, hi),
        options={"time_limit": 5.0},
    )
    if not res_opt.success or res_opt.x is None:
        return None, None, "infeasible"

    sol = res_opt.x
    out_x = {k: int(round(sol[i])) for k, i in ix.items() if int(round(sol[i])) > 0}
    out_w = {r: round(float(sol[iw[r]]), 1) for r in w_keys}
    return out_x, out_w, "scipy_milp_optimal" if res_opt.status == 0 else "scipy_milp_feasible"


def summarize(x, demand, sev, val, routes):
    sent = {}
    for (d, z, r), q in x.items():
        sent[(z, r)] = sent.get((z, r), 0) + q

    unmet = {}
    by_zone = {}
    weighted_u = 0.0
    total_dem = 0
    total_sent = 0
    worst = {r: 0.0 for r in val}
    travel_cost = 0

    for (d, z, r), q in x.items():
        travel_cost += q * routes[(d, z)]["t"]

    for z in demand:
        z_need = 0
        z_short = 0
        zr = {}
        for r, need in demand[z].items():
            got = sent.get((z, r), 0)
            u = max(0, need - got)
            pct = round(100.0 * u / need, 1) if need > 0 else 0.0
            unmet[f"{z}:{r}"] = {"need": need, "sent": got, "unmet": u, "pct": pct}
            zr[r] = {"need": need, "sent": got, "unmet": u, "pct": pct}
            weighted_u += sev.get(z, 5) * val.get(r, 1) * u
            total_dem += need
            total_sent += got
            z_need += need
            z_short += u
            if need > 0 and pct > worst.get(r, 0.0):
                worst[r] = pct
        by_zone[z] = {
            "severity": sev.get(z, 5),
            "pct_short": round(100.0 * z_short / z_need, 1) if z_need > 0 else 0.0,
            "resources": zr,
        }

    return {
        "unmet": unmet,
        "by_zone": by_zone,
        "worst": worst,
        "worst_overall": max(worst.values()) if worst else 0.0,
        "weighted_unmet": round(weighted_u, 1),
        "fill_rate": round(100.0 * total_sent / total_dem, 1) if total_dem > 0 else 100.0,
        "travel_cost": travel_cost,
    }


def diff_plans(prev_ship, cur_ship):
    a = {(s["depot"], s["zone"], s["resource"]): s["qty"] for s in (prev_ship or [])}
    b = {(s["depot"], s["zone"], s["resource"]): s["qty"] for s in (cur_ship or [])}
    added, removed, changed = [], [], []
    for k in sorted(set(a) | set(b)):
        p, q = a.get(k, 0), b.get(k, 0)
        if p == 0 and q > 0:
            added.append({"depot": k[0], "zone": k[1], "resource": k[2], "from": 0, "to": q})
        elif p > 0 and q == 0:
            removed.append({"depot": k[0], "zone": k[1], "resource": k[2], "from": p, "to": 0})
        elif p != q:
            changed.append({"depot": k[0], "zone": k[1], "resource": k[2], "from": p, "to": q})
    return {"added": added, "removed": removed, "changed": changed, "total": len(added) + len(removed) + len(changed)}


def make_plan(depots, zones, roads, blocked, demand, sev, val, lam=50, prev=None):
    t0 = time.perf_counter()
    deps = sorted(depots.keys())
    zns = sorted(zones.keys())
    res = sorted(val.keys())
    stock = {d: depots[d]["stock"] for d in deps}
    routes = route_matrix(deps, zns, roads, blocked)
    prev_x = None
    if prev and prev.get("shipments"):
        prev_x = {(s["depot"], s["zone"], s["resource"]): s["qty"] for s in prev["shipments"]}

    x, worst, solver = None, None, ""
    if HAS_OR:
        x, worst, solver = solve_or(deps, zns, res, stock, demand, sev, val, routes, lam, prev_x)
    if x is None and HAS_SCIPY:
        x, worst, solver = solve_milp(deps, zns, res, stock, demand, sev, val, routes, lam, prev_x)
    if x is None:
        x, worst, solver = solve_fair_py(deps, zns, res, stock, demand, sev, val, routes, lam)
    if x is None:
        x = greedy_alloc(deps, zns, res, stock, demand, sev, val, routes)
        solver = "greedy_fallback"

    ships = []
    for (d, z, r), q in sorted(x.items()):
        rt = routes[(d, z)]
        ships.append({
            "depot": d,
            "zone": z,
            "resource": r,
            "qty": q,
            "eta_min": rt["t"],
            "path": rt["path"],
            "edges": rt["edges"],
        })

    stats = summarize(x, demand, sev, val, routes)
    ms = round((time.perf_counter() - t0) * 1000, 1)
    return {
        "shipments": ships,
        "stats": stats,
        "solver": solver,
        "solve_ms": ms,
        "fairness": lam,
        "blocked": sorted(blocked),
        "diff": diff_plans(prev.get("shipments") if prev else None, ships),
    }

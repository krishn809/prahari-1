import argparse
import json
import random
import statistics
import time
from pathlib import Path
from services.strategy.baselines import fcfs_alloc, greedy_alloc
from services.strategy.ration import make_plan, summarize
from services.strategy.router import route_matrix

DATA = Path(__file__).resolve().parent.parent / "data" / "india_coastal.json"


def load_city():
    return json.loads(DATA.read_text(encoding="utf-8"))


def run_bench(seeds=30, base=None):
    cfg = base or load_city()
    res = list(cfg["value"].keys())
    deps = sorted(cfg["depots"].keys())
    zns = sorted(cfg["zones"].keys())
    val = dict(cfg["value"])
    lam = cfg.get("fairness", 50)
    roads = cfg["roads"]
    all_edges = [e["id"] for e in roads]

    acc = {k: {"wu": [], "worst": [], "fill": [], "ms": []} for k in ("prahari", "greedy", "fcfs")}
    for s in range(seeds):
        rng = random.Random(s + 100)
        stock = {
            d: {r: max(5, int(q * rng.uniform(0.65, 1.15))) for r, q in cfg["depots"][d]["stock"].items()}
            for d in deps
        }
        demand = {
            z: {r: max(5, int(q * rng.uniform(0.8, 1.4))) for r, q in cfg["zones"][z]["demand"].items()}
            for z in zns
        }
        sev = {z: max(1, min(10, cfg["zones"][z]["severity"] + rng.randint(-2, 2))) for z in zns}
        blk = set(rng.sample(all_edges, k=rng.randint(0, 2)))
        routes = route_matrix(deps, zns, roads, blk)
        d_map = {d: {"stock": stock[d]} for d in deps}

        p = make_plan(d_map, cfg["zones"], roads, blk, demand, sev, val, lam=lam)
        acc["prahari"]["wu"].append(p["stats"]["weighted_unmet"])
        acc["prahari"]["worst"].append(p["stats"]["worst_overall"])
        acc["prahari"]["fill"].append(p["stats"]["fill_rate"])
        acc["prahari"]["ms"].append(p["solve_ms"])

        t0 = time.perf_counter()
        gx = greedy_alloc(deps, zns, res, stock, demand, sev, val, routes)
        gs = summarize(gx, demand, sev, val, routes)
        acc["greedy"]["wu"].append(gs["weighted_unmet"])
        acc["greedy"]["worst"].append(gs["worst_overall"])
        acc["greedy"]["fill"].append(gs["fill_rate"])
        acc["greedy"]["ms"].append(round((time.perf_counter() - t0) * 1000, 2))

        t0 = time.perf_counter()
        ord_z = list(zns)
        rng.shuffle(ord_z)
        fx = fcfs_alloc(deps, zns, res, stock, demand, sev, val, routes, order=ord_z)
        fs = summarize(fx, demand, sev, val, routes)
        acc["fcfs"]["wu"].append(fs["weighted_unmet"])
        acc["fcfs"]["worst"].append(fs["worst_overall"])
        acc["fcfs"]["fill"].append(fs["fill_rate"])
        acc["fcfs"]["ms"].append(round((time.perf_counter() - t0) * 1000, 2))

    out = {"seeds": seeds, "methods": {}}
    for k, v in acc.items():
        out["methods"][k] = {
            "weighted_unmet_mean": round(statistics.mean(v["wu"]), 1),
            "weighted_unmet_std": round(statistics.stdev(v["wu"]), 1) if seeds > 1 else 0.0,
            "worst_pct_mean": round(statistics.mean(v["worst"]), 1),
            "worst_pct_std": round(statistics.stdev(v["worst"]), 1) if seeds > 1 else 0.0,
            "fill_rate_mean": round(statistics.mean(v["fill"]), 1),
            "solve_ms_mean": round(statistics.mean(v["ms"]), 2),
        }
    g_wu = out["methods"]["greedy"]["weighted_unmet_mean"]
    p_wu = out["methods"]["prahari"]["weighted_unmet_mean"]
    out["vs_greedy_pct"] = round(100.0 * (g_wu - p_wu) / g_wu, 1) if g_wu else 0.0
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="india_coastal_ops")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--bench", type=int, default=30)
    args = ap.parse_args()
    cfg = load_city()
    if args.bench > 0:
        r = run_bench(args.bench, cfg)
        print(json.dumps(r, indent=2))
    else:
        rng = random.Random(args.seed)
        dem = {z: dict(cfg["zones"][z]["demand"]) for z in cfg["zones"]}
        sev = {z: cfg["zones"][z]["severity"] for z in cfg["zones"]}
        blk = list(cfg["blocked"])
        p = make_plan(cfg["depots"], cfg["zones"], cfg["roads"], blk, dem, sev, cfg["value"], cfg["fairness"])
        print(p["solver"], f"{p['solve_ms']}ms", "seed=", args.seed, "worst=", p["stats"]["worst"])
        for s in p["shipments"]:
            print(f"  {s['depot']}->{s['zone']} {s['resource']}: {s['qty']} ({s['eta_min']}m)")
        _ = rng.random()


if __name__ == "__main__":
    main()

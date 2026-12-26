def greedy_alloc(deps, zns, res, stock, demand, sev, val, routes):
    rem = {d: dict(stock[d]) for d in deps}
    x = {}
    order = sorted(zns, key=lambda z: (-sev.get(z, 5), z))
    for z in order:
        for r in sorted(res, key=lambda k: -val.get(k, 1)):
            need = demand[z].get(r, 0)
            cand = sorted([d for d in deps if (d, z) in routes], key=lambda d: routes[(d, z)]["t"])
            for d in cand:
                if need <= 0:
                    break
                take = min(need, rem[d].get(r, 0))
                if take > 0:
                    x[(d, z, r)] = take
                    rem[d][r] -= take
                    need -= take
    return x


def fcfs_alloc(deps, zns, res, stock, demand, sev, val, routes, order=None):
    rem = {d: dict(stock[d]) for d in deps}
    x = {}
    seq = order or list(zns)
    for z in seq:
        for r in res:
            need = demand[z].get(r, 0)
            for d in deps:
                if need <= 0:
                    break
                if (d, z) not in routes:
                    continue
                take = min(need, rem[d].get(r, 0))
                if take > 0:
                    x[(d, z, r)] = take
                    rem[d][r] -= take
                    need -= take
    return x

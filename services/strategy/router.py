import heapq


def build_adj(roads, blocked):
    b = set(blocked or [])
    g = {}
    for e in roads:
        if e["id"] in b:
            continue
        a, c, t = e["a"], e["b"], e["t"]
        g.setdefault(a, []).append((c, t, e["id"]))
        g.setdefault(c, []).append((a, t, e["id"]))
    return g


def shortest(adj, src, dst):
    if src == dst:
        return 0, [src], []
    pq = [(0, src, [src], [])]
    seen = {}
    while pq:
        d, u, path, eids = heapq.heappop(pq)
        if u in seen:
            continue
        seen[u] = d
        if u == dst:
            return d, path, eids
        for v, w, eid in adj.get(u, []):
            if v not in seen:
                heapq.heappush(pq, (d + w, v, path + [v], eids + [eid]))
    return None, [], []


def route_matrix(depots, zones, roads, blocked):
    adj = build_adj(roads, blocked)
    out = {}
    for d in depots:
        for z in zones:
            t, p, e = shortest(adj, d, z)
            if t is not None:
                out[(d, z)] = {"t": t, "path": p, "edges": e}
    return out

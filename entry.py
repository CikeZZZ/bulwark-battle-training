"""Railway network designer for the Moonshot challenge.

CLI: python entry.py city.json network.json
Uses only `people` and `peaks` from input. Deterministic.
"""
import json
import math
import sys
import networkx as nx
import numpy as np
from scipy.sparse.csgraph import minimum_spanning_tree
from scipy.spatial import cKDTree
from scipy.spatial.distance import cdist


def seg_intersection(p1, p2, p3, p4, eps=1e-6):
    """Return (x, y, t, u) if segments p1-p2 and p3-p4 strictly intersect, else None."""
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4
    dx1, dy1 = x2 - x1, y2 - y1
    dx2, dy2 = x4 - x3, y4 - y3
    denom = dx1 * dy2 - dy1 * dx2
    if abs(denom) < 1e-12:
        return None
    t = ((x3 - x1) * dy2 - (y3 - y1) * dx2) / denom
    u = ((x3 - x1) * dy1 - (y3 - y1) * dx1) / denom
    if eps < t < 1.0 - eps and eps < u < 1.0 - eps:
        return (x1 + t * dx1, y1 + t * dy1, t, u)
    return None


def sample_segment(p, q, step=0.15):
    d = math.dist(p, q)
    m = max(2, int(d / step) + 1)
    p = np.asarray(p, float)
    q = np.asarray(q, float)
    return p + (q - p) * np.linspace(0.0, 1.0, m)[:, None]


def mean_peak_detour(G, n_peaks, invD, tri):
    """Mean all-pairs detour among peak nodes 0..n_peaks-1."""
    dmat = np.empty((n_peaks, n_peaks), dtype=float)
    for i in range(n_peaks):
        d = nx.single_source_dijkstra_path_length(G, i, weight="km")
        for j in range(n_peaks):
            if j not in d:
                return float("inf")
            dmat[i, j] = d[j]
    return float((dmat[tri] * invD[tri]).mean())


def get_peak_dmat(G, n_peaks):
    dmat = np.empty((n_peaks, n_peaks), dtype=float)
    for i in range(n_peaks):
        d = nx.single_source_dijkstra_path_length(G, i, weight="km")
        for j in range(n_peaks):
            dmat[i, j] = d.get(j, float("inf"))
    return dmat


def peak_bridge_length(G, n_peaks):
    """Total length of bridges that separate at least two peaks."""
    bridges = list(nx.bridges(G))
    if not bridges:
        return 0.0
    H = G.copy()
    H.remove_edges_from(bridges)
    part = {u: idx for idx, c in enumerate(nx.connected_components(H)) for u in c}
    T = nx.Graph()
    T.add_nodes_from(set(part.values()))
    held = {i: 0 for i in T}
    for p in range(n_peaks):
        held[part[p]] += 1
    for u, v in bridges:
        T.add_edge(part[u], part[v], km=G[u][v]["km"])
    low = 0.0
    for c in nx.connected_components(T):
        root = next(iter(c))
        below = {}
        total = sum(held[i] for i in c)
        order = list(nx.dfs_postorder_nodes(T, root))
        par = {ch: pa for pa, ch in nx.dfs_edges(T, root)}
        for u in order:
            below[u] = below.get(u, 0) + held[u]
            if u in par:
                below[par[u]] = below.get(par[u], 0) + below[u]
                if 0 < below[u] < total:
                    low += T[u][par[u]]["km"]
    return low


def make_graph(nodes, edges):
    G = nx.Graph()
    for i, xy in enumerate(nodes):
        G.add_node(i, xy=(float(xy[0]), float(xy[1])))
    for u, v in edges:
        if u != v:
            d = math.dist(nodes[u], nodes[v])
            if d > 1e-6:
                G.add_edge(u, v, km=d)
    return G


def planarize_all(nodes, edges, max_iters=80):
    """Iteratively split intersecting segments."""
    edges = list(edges)
    for _ in range(max_iters):
        found = False
        m = len(edges)
        for a in range(m):
            u1, v1 = edges[a]
            p1, p2 = nodes[u1], nodes[v1]
            for b in range(a + 1, m):
                u2, v2 = edges[b]
                if u1 in (u2, v2) or v1 in (u2, v2):
                    continue
                res = seg_intersection(p1, p2, nodes[u2], nodes[v2])
                if res is not None:
                    ix, iy, t, s = res
                    nid = len(nodes)
                    nodes.append([float(ix), float(iy)])
                    edges[a] = (u1, nid)
                    edges[b] = (u2, nid)
                    edges.append((nid, v1))
                    edges.append((nid, v2))
                    found = True
                    break
            if found:
                break
        if not found:
            break
    return edges


def add_edge_planarize(nodes, edges, u, v):
    """Add edge (u, v) to edges list, splitting any crossed edges."""
    p1, p2 = nodes[u], nodes[v]
    hits = []
    for idx, (a, b) in enumerate(edges):
        if a in (u, v) or b in (u, v):
            continue
        res = seg_intersection(p1, p2, nodes[a], nodes[b])
        if res is not None:
            ix, iy, t, s = res
            hits.append((t, idx, ix, iy))
    if not hits:
        edges.append((u, v))
        return
    hits.sort()
    to_remove = set()
    new_edges = []
    prev = u
    for t, idx, ix, iy in hits:
        a, b = edges[idx]
        to_remove.add(idx)
        nid = len(nodes)
        nodes.append([float(ix), float(iy)])
        new_edges.append((a, nid))
        new_edges.append((nid, b))
        new_edges.append((prev, nid))
        prev = nid
    new_edges.append((prev, v))
    edges[:] = [e for i, e in enumerate(edges) if i not in to_remove] + new_edges


def tsp_2opt(D):
    """Deterministic multi-start nearest-neighbor + 2-opt TSP tour."""
    n = len(D)
    best_tour = None
    best_len = float("inf")
    for start in range(n):
        unvis = set(range(n))
        unvis.remove(start)
        tour = [start]
        cur = start
        while unvis:
            nxt = min(unvis, key=lambda j: (D[cur, j], j))
            tour.append(nxt)
            unvis.remove(nxt)
            cur = nxt
        improved = True
        while improved:
            improved = False
            for i in range(n):
                a, b = tour[i], tour[(i + 1) % n]
                for j in range(i + 2, n):
                    if i == 0 and j == n - 1:
                        continue
                    c, d = tour[j], tour[(j + 1) % n]
                    if D[a, c] + D[b, d] + 1e-9 < D[a, b] + D[c, d]:
                        tour[i + 1 : j + 1] = reversed(tour[i + 1 : j + 1])
                        improved = True
        L = sum(D[tour[i], tour[(i + 1) % n]] for i in range(n))
        if L < best_len:
            best_len = L
            best_tour = tour
    return best_tour


def compute_coverage(nodes, edges, coords, pops):
    """Return boolean mask of covered people cells and total covered pop (exact check.py step=0.05)."""
    pts = [sample_segment(nodes[u], nodes[v], step=0.05) for u, v in edges]
    tree_track = cKDTree(np.vstack(pts))
    cov = tree_track.query(coords)[0] <= 1.0
    return cov, float(pops[cov].sum())


def smooth_steiner_nodes(G, nodes, n_peaks, invD, tri, detour_target):
    """Move non-peak degree >= 2 nodes toward their Weiszfeld geometric median to shorten track."""
    for _ in range(5):
        moved = False
        for u in list(G.nodes()):
            if u < n_peaks:
                continue
            nbs = list(G.neighbors(u))
            if len(nbs) < 2:
                continue
            old_xy = nodes[u]
            nb_xy = np.array([nodes[v] for v in nbs], dtype=float)
            cur = np.array(old_xy, dtype=float)
            for _ in range(10):
                diff = nb_xy - cur
                dists = np.hypot(diff[:, 0], diff[:, 1])
                if np.any(dists < 1e-5):
                    break
                w = 1.0 / dists
                cur = (nb_xy * w[:, None]).sum(axis=0) / w.sum()
            cur = np.clip(cur, -30.0, 30.0)
            old_len = sum(G[u][v]["km"] for v in nbs)
            new_len = sum(math.dist(cur, nodes[v]) for v in nbs)
            if new_len + 0.01 < old_len:
                nodes[u] = [float(cur[0]), float(cur[1])]
                for v in nbs:
                    G[u][v]["km"] = math.dist(nodes[u], nodes[v])
                det = mean_peak_detour(G, n_peaks, invD, tri)
                if det <= detour_target:
                    G.nodes[u]["xy"] = (float(cur[0]), float(cur[1]))
                    moved = True
                else:
                    nodes[u] = old_xy
                    for v in nbs:
                        G[u][v]["km"] = math.dist(nodes[u], nodes[v])
        if not moved:
            break
    return G, nodes


def edge_swap_local_search(G, nodes, n_peaks, invD, tri, detour_target):
    """Try replacing long core edges with shorter edges (peak-to-peak or node-to-edge-foot)."""
    improved = True
    rounds = 0
    while improved and rounds < 3:
        improved = False
        rounds += 1
        cand_edges = sorted(G.edges(data=True), key=lambda e: -e[2]["km"])
        for u, v, data in cand_edges:
            if not G.has_edge(u, v):
                continue
            L = data["km"]
            if L < 4.0:
                break
            G.remove_edge(u, v)
            if not nx.is_connected(G):
                G.add_edge(u, v, km=L)
                continue
            # Find bridges created by removing (u, v)
            bridges = list(nx.bridges(G))
            if not bridges:
                # No bridge: maybe detour violated; already pruned if det <= target
                G.add_edge(u, v, km=L)
                continue
            # Find the two sides of the peak bridge-tree
            H = G.copy()
            H.remove_edges_from(bridges)
            comps = list(nx.connected_components(H))
            part = {x: idx for idx, c in enumerate(comps) for x in c}
            # Try connecting u (or v) to the closest foot on any existing edge (a, b) in another component
            best_new = None
            best_len = L - 0.15
            cur_edges = list(G.edges())
            for endpoint in (u, v):
                ep_xy = np.asarray(nodes[endpoint], float)
                ep_comp = part[endpoint]
                for a, b in cur_edges:
                    if part[a] == ep_comp and part[b] == ep_comp:
                        continue
                    pa = np.asarray(nodes[a], float)
                    pb = np.asarray(nodes[b], float)
                    ab = pb - pa
                    ab2 = float(ab[0] * ab[0] + ab[1] * ab[1])
                    if ab2 < 1e-12:
                        continue
                    t = max(0.0, min(1.0, float(np.dot(ep_xy - pa, ab) / ab2)))
                    foot = pa + t * ab
                    d = float(np.hypot(ep_xy[0] - foot[0], ep_xy[1] - foot[1]))
                    if d < best_len:
                        best_len = d
                        best_new = (endpoint, a, b, t, foot, d)
            if best_new is not None:
                endpoint, a, b, t, foot, d = best_new
                # Tentatively apply
                if t < 1e-3:
                    G.add_edge(endpoint, a, km=math.dist(nodes[endpoint], nodes[a]))
                    ok = peak_bridge_length(G, n_peaks) <= 1e-9 and mean_peak_detour(G, n_peaks, invD, tri) <= detour_target
                    if ok:
                        improved = True
                    else:
                        G.remove_edge(endpoint, a)
                        G.add_edge(u, v, km=L)
                elif t > 1.0 - 1e-3:
                    G.add_edge(endpoint, b, km=math.dist(nodes[endpoint], nodes[b]))
                    ok = peak_bridge_length(G, n_peaks) <= 1e-9 and mean_peak_detour(G, n_peaks, invD, tri) <= detour_target
                    if ok:
                        improved = True
                    else:
                        G.remove_edge(endpoint, b)
                        G.add_edge(u, v, km=L)
                else:
                    nid = len(nodes)
                    G.add_node(nid, xy=(float(foot[0]), float(foot[1])))
                    old_ab = G[a][b]["km"]
                    G.remove_edge(a, b)
                    G.add_edge(a, nid, km=math.dist(nodes[a], foot))
                    G.add_edge(nid, b, km=math.dist(foot, nodes[b]))
                    G.add_edge(endpoint, nid, km=d)
                    ok = peak_bridge_length(G, n_peaks) <= 1e-9 and mean_peak_detour(G, n_peaks, invD, tri) <= detour_target
                    if ok:
                        nodes.append([float(foot[0]), float(foot[1])])
                        improved = True
                    else:
                        G.remove_node(nid)
                        G.add_edge(a, b, km=old_ab)
                        G.add_edge(u, v, km=L)
            else:
                G.add_edge(u, v, km=L)
    return G, nodes


def finalize_core(nodes, edges, n_peaks, D, invD, tri, pairs, detour_target, coords, pops, pop_tree):
    """Given a 2-edge-connected initial peak graph, planarize, reduce detour, prune, swap, and smooth."""
    edges = planarize_all(nodes, edges)
    G = make_graph(nodes, edges)
    dmat = get_peak_dmat(G, n_peaks)
    cur_det = float((dmat[tri] * invD[tri]).mean())

    cov, _ = compute_coverage(nodes, edges, coords, pops)
    total_pop = float(pops.sum())

    # Add detour-reducing chords greedily
    while cur_det > detour_target:
        best_score = 0.0
        best_e = None
        cands = []
        for d, u, v in pairs:
            if dmat[u, v] <= d * 1.12:
                continue
            cand = np.minimum(
                dmat,
                np.minimum(
                    dmat[:, u : u + 1] + d + dmat[v : v + 1, :],
                    dmat[:, v : v + 1] + d + dmat[u : u + 1, :],
                ),
            )
            impr = float(((dmat - cand)[tri] * invD[tri]).sum())
            if impr > 0:
                cands.append((impr / d, impr, d, u, v))
        if not cands:
            break
        cands.sort(reverse=True)
        for ratio, impr, d, u, v in cands[:12]:
            seg_pts = sample_segment(nodes[u], nodes[v], step=0.4)
            hits = set()
            for hl in pop_tree.query_ball_point(seg_pts, r=1.0):
                hits.update(hl)
            pop_gain = sum(pops[j] for j in hits if not cov[j]) / total_pop
            sc = ratio * (1.0 + 18.0 * pop_gain / max(d, 0.5))
            if sc > best_score:
                best_score = sc
                best_e = (d, u, v, hits)
        if best_e is None:
            break
        d, u, v, hits = best_e
        add_edge_planarize(nodes, edges, u, v)
        for j in hits:
            cov[j] = True
        G = make_graph(nodes, edges)
        dmat = get_peak_dmat(G, n_peaks)
        cur_det = float((dmat[tri] * invD[tri]).mean())

    # Prune redundant edges: longest first
    cand_edges = sorted(G.edges(data=True), key=lambda e: -e[2]["km"])
    for u, v, data in cand_edges:
        G.remove_edge(u, v)
        if not nx.is_connected(G) or peak_bridge_length(G, n_peaks) > 1e-9:
            G.add_edge(u, v, km=data["km"])
            continue
        det = mean_peak_detour(G, n_peaks, invD, tri)
        if det <= detour_target:
            cur_det = det
        else:
            G.add_edge(u, v, km=data["km"])

    # Local edge-swap to replace long edges with shorter edge-foot connections
    G, nodes = edge_swap_local_search(G, nodes, n_peaks, invD, tri, detour_target)
    # Smooth non-peak Steiner/intersection nodes
    G, nodes = smooth_steiner_nodes(G, nodes, n_peaks, invD, tri, detour_target)

    edges = [(int(u), int(v)) for u, v in G.edges()]
    return G, nodes, edges, cur_det


def build_peak_core(peaks, people, detour_target=1.375):
    """Build two candidate 2-edge-connected low-detour cores (MST-based and TSP-based) and pick best."""
    P = np.asarray(peaks, dtype=float)
    n = len(P)
    D = cdist(P, P)
    invD = np.zeros_like(D)
    np.divide(1.0, D, out=invD, where=D > 0)
    tri = np.triu(np.ones((n, n), dtype=bool), 1)
    pairs = [(float(D[i, j]), i, j) for i in range(n) for j in range(i + 1, n)]
    pairs.sort()

    X = np.asarray(people, dtype=float)
    coords = X[:, :2]
    pops = X[:, 2]
    total_pop = float(pops.sum())
    pop_tree = cKDTree(coords)

    # Candidate 1: MST + greedy bridge elimination
    mst = minimum_spanning_tree(D).tocoo()
    nodes1 = [list(P[i]) for i in range(n)]
    edges1 = [(int(u), int(v)) for u, v in zip(mst.row, mst.col)]
    G1 = make_graph(nodes1, edges1)
    while True:
        bridges = list(nx.bridges(G1))
        if not bridges:
            break
        H = G1.copy()
        H.remove_edges_from(bridges)
        comps = list(nx.connected_components(H))
        part = {u: idx for idx, c in enumerate(comps) for u in c}
        T = nx.Graph()
        for idx in range(len(comps)):
            T.add_node(idx)
        for u, v in bridges:
            T.add_edge(part[u], part[v], km=G1[u][v]["km"])
        bdist = dict(nx.all_pairs_dijkstra_path_length(T, weight="km"))
        best_sc = -1.0
        best_e = None
        for d, u, v in pairs:
            if G1.has_edge(u, v) or part[u] == part[v]:
                continue
            sc = bdist[part[u]][part[v]] / d
            if sc > best_sc:
                best_sc = sc
                best_e = (d, u, v)
        if best_e is None:
            break
        d, u, v = best_e
        G1.add_edge(u, v, km=d)
        edges1.append((u, v))

    G1, nodes1, edges1, _ = finalize_core(
        nodes1, edges1, n, D, invD, tri, pairs, detour_target, coords, pops, pop_tree
    )

    # Candidate 2: 2-opt TSP tour
    tour = tsp_2opt(D)
    nodes2 = [list(P[i]) for i in range(n)]
    edges2 = [(tour[i], tour[(i + 1) % n]) for i in range(n)]
    G2, nodes2, edges2, _ = finalize_core(
        nodes2, edges2, n, D, invD, tri, pairs, detour_target, coords, pops, pop_tree
    )

    len1 = sum(d["km"] for _, _, d in G1.edges(data=True))
    _, pop1 = compute_coverage(nodes1, edges1, coords, pops)
    len2 = sum(d["km"] for _, _, d in G2.edges(data=True))
    _, pop2 = compute_coverage(nodes2, edges2, coords, pops)

    eff1 = len1 - 300.0 * (pop1 / total_pop)
    eff2 = len2 - 300.0 * (pop2 / total_pop)
    if eff1 <= eff2:
        return G1, nodes1, edges1, D, invD, tri
    return G2, nodes2, edges2, D, invD, tri


def bend_edges_for_population(G, nodes, edges, n_peaks, D, invD, tri, people, detour_target=1.375, target_share=0.755):
    """Bend long core edges slightly through nearby high-pop uncovered cells when cheaper than spurs."""
    X = np.asarray(people, dtype=float)
    coords = X[:, :2]
    pops = X[:, 2]
    total_pop = float(pops.sum())
    pop_tree = cKDTree(coords)

    cov, cur_pop = compute_coverage(nodes, edges, coords, pops)
    if cur_pop / total_pop >= target_share:
        return G, nodes, edges, cov, cur_pop

    for _pass in range(2):
        cur_edges = sorted(list(G.edges()), key=lambda e: -G[e[0]][e[1]]["km"])
        any_bent = False
        for u, v in cur_edges:
            if cur_pop / total_pop >= target_share:
                break
            if not G.has_edge(u, v):
                continue
            L = G[u][v]["km"]
            if L < 2.2:
                continue
            p = np.asarray(nodes[u], float)
            q = np.asarray(nodes[v], float)
            mid = 0.5 * (p + q)
            rad = min(0.5 * L + 1.5, 6.5)
            cand_ids = pop_tree.query_ball_point(mid, r=rad)

            old_pts = sample_segment(p, q, step=0.2)
            old_hits = set()
            for hl in pop_tree.query_ball_point(old_pts, r=1.0):
                old_hits.update(hl)

            best_ratio = 0.0
            best_bend = None
            for ci in cand_ids:
                if cov[ci]:
                    continue
                w = coords[ci]
                d1 = math.dist(p, w)
                d2 = math.dist(w, q)
                delta = (d1 + d2) - L
                if delta < 0.04 or delta > 2.2 or delta > 0.28 * L:
                    continue
                pts1 = sample_segment(p, w, step=0.25)
                pts2 = sample_segment(w, q, step=0.25)
                hits = set()
                for hl in pop_tree.query_ball_point(np.vstack([pts1, pts2]), r=1.0):
                    hits.update(hl)
                gained = sum(pops[j] for j in hits if not cov[j])
                lost = sum(pops[j] for j in old_hits if j not in hits)
                net_gain = gained - lost
                if net_gain <= 0:
                    continue
                ratio = (net_gain / total_pop) / delta
                if ratio > best_ratio:
                    best_ratio = ratio
                    best_bend = (ci, d1, d2)

            if best_bend is not None and best_ratio > 0.0012:
                ci, d1, d2 = best_bend
                nid = len(nodes)
                w = coords[ci]
                G.remove_edge(u, v)
                G.add_node(nid, xy=(float(w[0]), float(w[1])))
                G.add_edge(u, nid, km=d1)
                G.add_edge(nid, v, km=d2)
                det = mean_peak_detour(G, n_peaks, invD, tri)
                if det <= detour_target:
                    nodes.append([float(w[0]), float(w[1])])
                    cur_e = [(int(a), int(b)) for a, b in G.edges()]
                    cov, cur_pop = compute_coverage(nodes, cur_e, coords, pops)
                    any_bent = True
                else:
                    G.remove_node(nid)
                    G.add_edge(u, v, km=L)
        if not any_bent:
            break

    edges = [(int(u), int(v)) for u, v in G.edges()]
    cov, cur_pop = compute_coverage(nodes, edges, coords, pops)
    return G, nodes, edges, cov, cur_pop


def closest_points_on_segments(pts, seg_a, seg_b):
    """For each point in pts (M, 2), find closest point on any segment (seg_a[k], seg_b[k]) (E, 2)."""
    M = len(pts)
    ab = seg_b - seg_a
    ab_len2 = np.sum(ab * ab, axis=1)
    ab_len2_safe = np.where(ab_len2 > 1e-12, ab_len2, 1.0)

    min_d2 = np.full(M, np.inf, dtype=float)
    best_e = np.zeros(M, dtype=int)
    best_t = np.zeros(M, dtype=float)

    chunk = 512
    for start in range(0, M, chunk):
        end = min(start + chunk, M)
        P = pts[start:end]
        ap_x = P[:, 0:1] - seg_a[None, :, 0]
        ap_y = P[:, 1:2] - seg_a[None, :, 1]
        t = (ap_x * ab[None, :, 0] + ap_y * ab[None, :, 1]) / ab_len2_safe[None, :]
        np.clip(t, 0.0, 1.0, out=t)
        fx = seg_a[None, :, 0] + t * ab[None, :, 0]
        fy = seg_a[None, :, 1] + t * ab[None, :, 1]
        dx = P[:, 0:1] - fx
        dy = P[:, 1:2] - fy
        d2 = dx * dx + dy * dy
        idx = np.argmin(d2, axis=1)
        rows = np.arange(end - start)
        min_d2[start:end] = d2[rows, idx]
        best_e[start:end] = idx
        best_t[start:end] = t[rows, idx]

    foot_xy = seg_a[best_e] + best_t[:, None] * ab[best_e]
    return np.sqrt(min_d2), best_e, best_t, foot_xy


def add_population_coverage(G, nodes, people, cov, cur_pop, target_share=0.755, max_spurs=650):
    """Greedily add exact-foot spurs (with tip-shortening & centroid targeting) to reach target_share."""
    X = np.asarray(people, dtype=float)
    coords = X[:, :2]
    pops = X[:, 2]
    total_pop = float(pops.sum())
    target_pop = target_share * total_pop

    if cur_pop >= target_pop:
        return G, nodes

    pop_tree = cKDTree(coords)
    neighbors_1km = pop_tree.query_ball_point(coords, r=1.05)

    edge_list = [(int(u), int(v)) for u, v in G.edges()]
    node_xy = np.asarray(nodes, dtype=float)

    seg_a = node_xy[[u for u, v in edge_list]]
    seg_b = node_xy[[v for u, v in edge_list]]
    dist_to_net, best_e, best_t, foot_xy = closest_points_on_segments(coords, seg_a, seg_b)

    for _ in range(max_spurs):
        if cur_pop >= target_pop:
            break
        uncov_idx = np.where(~cov)[0]
        if len(uncov_idx) == 0:
            break

        local_pop = np.zeros(len(uncov_idx), dtype=float)
        for pos, ci in enumerate(uncov_idx):
            s = 0.0
            for j in neighbors_1km[ci]:
                if not cov[j]:
                    s += pops[j]
            local_pop[pos] = s

        d_uncov = dist_to_net[uncov_idx]
        eff_d = np.maximum(d_uncov - 0.96, 0.08)
        sc1 = local_pop / eff_d
        sc2 = local_pop / np.maximum(np.sqrt(d_uncov), 0.25)
        sc3 = pops[uncov_idx] / eff_d
        cand_pos = (
            set(np.argsort(-sc1)[:25].tolist())
            | set(np.argsort(-sc2)[:15].tolist())
            | set(np.argsort(-sc3)[:15].tolist())
        )

        rem_pop = target_pop - cur_pop
        best_ratio = -1.0
        best_cand = None
        best_new_cov = None

        for pos in cand_pos:
            ci = int(uncov_idx[pos])
            full_len = float(d_uncov[pos])
            if full_len < 1e-4:
                continue
            p = foot_xy[ci]
            q_full = coords[ci]
            vec = q_full - p

            # Build candidate endpoints: full cell, shortened by 0.96 km, shortened by 0.5 km, and local centroid
            endpoints = [q_full]
            if full_len > 1.02:
                endpoints.append(p + ((full_len - 0.96) / full_len) * vec)
            if full_len > 0.60:
                endpoints.append(p + ((full_len - 0.50) / full_len) * vec)

            # Weighted centroid of uncovered cells in 1.05 km neighborhood of ci
            nb_uncov = [j for j in neighbors_1km[ci] if not cov[j]]
            if len(nb_uncov) >= 2:
                w_nb = pops[nb_uncov]
                w_sum = float(w_nb.sum())
                if w_sum > 0:
                    cent = (coords[nb_uncov] * w_nb[:, None]).sum(axis=0) / w_sum
                    endpoints.append(cent)
                    c_vec = cent - p
                    c_len = float(np.hypot(c_vec[0], c_vec[1]))
                    if c_len > 1.02:
                        endpoints.append(p + ((c_len - 0.95) / c_len) * c_vec)

            for q in endpoints:
                seg_len = float(math.dist(p, q))
                if seg_len < 0.03:
                    continue
                seg_pts = sample_segment(p, q, step=0.15)
                hits = set()
                for hl in pop_tree.query_ball_point(seg_pts, r=0.995):
                    hits.update(hl)
                new_cov = [j for j in hits if not cov[j]]
                if not new_cov:
                    continue
                gain = sum(pops[j] for j in new_cov)
                eff_gain = min(gain, rem_pop * 1.02)
                ratio = eff_gain / seg_len
                if ratio > best_ratio:
                    best_ratio = ratio
                    best_cand = (ci, int(best_e[ci]), float(best_t[ci]), p, q)
                    best_new_cov = new_cov

        if best_cand is None or best_ratio <= 0:
            break

        ci, eidx, t_val, p_foot, q_target = best_cand
        q_target = np.clip(q_target, -30.0, 30.0)
        u, v = edge_list[eidx]
        if t_val < 1e-3:
            attach_id = u
        elif t_val > 1.0 - 1e-3:
            attach_id = v
        else:
            attach_id = len(nodes)
            nodes.append([float(p_foot[0]), float(p_foot[1])])
            G.add_node(attach_id, xy=(float(p_foot[0]), float(p_foot[1])))
            if G.has_edge(u, v):
                G.remove_edge(u, v)
            G.add_edge(u, attach_id, km=math.dist(nodes[u], nodes[attach_id]))
            G.add_edge(attach_id, v, km=math.dist(nodes[attach_id], nodes[v]))
            edge_list[eidx] = (u, attach_id)
            edge_list.append((attach_id, v))
            affected = np.where(best_e == eidx)[0]
            if len(affected) > 0:
                sub_t = best_t[affected]
                on_first = sub_t <= t_val
                best_t[affected[on_first]] = sub_t[on_first] / t_val
                best_e[affected[~on_first]] = len(edge_list) - 1
                best_t[affected[~on_first]] = (sub_t[~on_first] - t_val) / (1.0 - t_val)

        new_id = len(nodes)
        nodes.append([float(q_target[0]), float(q_target[1])])
        G.add_node(new_id, xy=(float(q_target[0]), float(q_target[1])))
        G.add_edge(attach_id, new_id, km=math.dist(nodes[attach_id], nodes[new_id]))
        new_edge_idx = len(edge_list)
        edge_list.append((attach_id, new_id))

        for j in best_new_cov:
            cov[j] = True
            cur_pop += pops[j]

        rem_uncov = np.where(~cov)[0]
        if len(rem_uncov) > 0:
            a_pt = np.asarray(nodes[attach_id], dtype=float)
            b_pt = np.asarray(nodes[new_id], dtype=float)
            ab = b_pt - a_pt
            ab2 = float(ab[0] * ab[0] + ab[1] * ab[1])
            if ab2 > 1e-12:
                P_rem = coords[rem_uncov]
                ap = P_rem - a_pt
                t_new = np.clip((ap[:, 0] * ab[0] + ap[:, 1] * ab[1]) / ab2, 0.0, 1.0)
                f_new = a_pt + t_new[:, None] * ab
                d_new = np.hypot(P_rem[:, 0] - f_new[:, 0], P_rem[:, 1] - f_new[:, 1])
                better = d_new < dist_to_net[rem_uncov]
                upd = rem_uncov[better]
                dist_to_net[upd] = d_new[better]
                best_e[upd] = new_edge_idx
                best_t[upd] = t_new[better]
                foot_xy[upd] = f_new[better]

    return G, nodes


def solve(city):
    peaks = city["peaks"]
    people = city["people"]
    n_peaks = len(peaks)

    detour_target = 1.30
    target_share = 0.79

    G, nodes, edges, D, invD, tri = build_peak_core(peaks, people, detour_target=detour_target)
    G, nodes, edges, cov, cur_pop = bend_edges_for_population(
        G, nodes, edges, n_peaks, D, invD, tri, people,
        detour_target=detour_target, target_share=target_share
    )
    G, nodes = add_population_coverage(
        G, nodes, people, cov, cur_pop, target_share=target_share, max_spurs=650
    )

    links = [[int(u), int(v)] for u, v in G.edges()]
    return {
        "nodes": [[round(float(x), 5), round(float(y), 5)] for x, y in nodes],
        "links": links,
        "peaks": list(range(n_peaks)),
    }


if __name__ == "__main__":
    city = json.load(open(sys.argv[1]))
    net = solve(city)
    json.dump(net, open(sys.argv[2], "w"))

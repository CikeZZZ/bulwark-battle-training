"""Railway network designer for the Moonshot challenge.

CLI: python entry_try.py city.json network.json
Uses only `people` and `peaks` from input. Deterministic.
"""
import json
import math
import sys
import networkx as nx
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra, minimum_spanning_tree
from scipy.spatial import Delaunay, cKDTree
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


def get_peak_dmat(G, n_peaks):
    """Fast C-level all-peaks shortest path distance matrix using scipy dijkstra."""
    node_list = list(G.nodes())
    if len(node_list) == 0:
        return np.full((n_peaks, n_peaks), np.inf)
    max_id = max(node_list) + 1
    if max_id == len(node_list):
        rows, cols, data = [], [], []
        for u, v, d in G.edges(data=True):
            w = d["km"]
            rows.append(u)
            cols.append(v)
            data.append(w)
            rows.append(v)
            cols.append(u)
            data.append(w)
        mat = csr_matrix((data, (rows, cols)), shape=(max_id, max_id))
        dm = dijkstra(mat, directed=False, indices=np.arange(n_peaks))
        return dm[:, :n_peaks]
    else:
        idx_map = {u: i for i, u in enumerate(node_list)}
        m = len(node_list)
        rows, cols, data = [], [], []
        for u, v, d in G.edges(data=True):
            iu, iv = idx_map[u], idx_map[v]
            w = d["km"]
            rows.append(iu)
            cols.append(iv)
            data.append(w)
            rows.append(iv)
            cols.append(iu)
            data.append(w)
        mat = csr_matrix((data, (rows, cols)), shape=(m, m))
        peak_idx = np.array([idx_map[p] for p in range(n_peaks)], dtype=int)
        dm = dijkstra(mat, directed=False, indices=peak_idx)
        return dm[:, peak_idx]


def mean_peak_detour(G, n_peaks, invD, tri):
    """Mean all-pairs detour among peak nodes 0..n_peaks-1."""
    dmat = get_peak_dmat(G, n_peaks)
    if np.isinf(dmat).any():
        return float("inf")
    return float((dmat[tri] * invD[tri]).mean())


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


def planarize_all(nodes, edges, max_iters=120):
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


def fermat_point(p0, p1, p2):
    """Weiszfeld geometric median of 3 points (Fermat-Torricelli point)."""
    pts = np.array([p0, p1, p2], dtype=float)
    cur = pts.mean(axis=0)
    for _ in range(15):
        diff = pts - cur
        dists = np.hypot(diff[:, 0], diff[:, 1])
        if np.any(dists < 1e-5):
            return pts[int(np.argmin(dists))]
        w = 1.0 / dists
        cur = (pts * w[:, None]).sum(axis=0) / w.sum()
    return cur


def add_steiner_y_junctions(G, nodes, n_peaks, invD, tri, detour_target):
    """Merge acute-angle pairs of edges at degree>=3 nodes into Y-junctions to save track."""
    for _ in range(2):
        changed = False
        for p in list(G.nodes()):
            if not G.has_node(p) or G.degree(p) < 3:
                continue
            nbs = list(G.neighbors(p))
            p_xy = np.asarray(nodes[p], float)
            best_pair = None
            best_save = 0.15
            for i in range(len(nbs)):
                a = nbs[i]
                va = np.asarray(nodes[a], float) - p_xy
                la = float(np.hypot(va[0], va[1]))
                if la < 0.8:
                    continue
                for j in range(i + 1, len(nbs)):
                    b = nbs[j]
                    vb = np.asarray(nodes[b], float) - p_xy
                    lb = float(np.hypot(vb[0], vb[1]))
                    if lb < 0.8:
                        continue
                    cos_ang = float((va[0] * vb[0] + va[1] * vb[1]) / (la * lb))
                    if cos_ang < 0.0:  # angle > 90 deg, Fermat savings small
                        continue
                    fp = fermat_point(p_xy, nodes[a], nodes[b])
                    fp = np.clip(fp, -30.0, 30.0)
                    dp = math.dist(p_xy, fp)
                    da = math.dist(nodes[a], fp)
                    db = math.dist(nodes[b], fp)
                    if dp < 0.2 or da < 0.2 or db < 0.2:
                        continue
                    save = (la + lb) - (dp + da + db)
                    if save > best_save:
                        best_save = save
                        best_pair = (a, b, fp, dp, da, db, la, lb)
            if best_pair is not None:
                a, b, fp, dp, da, db, la, lb = best_pair
                nid = len(nodes)
                G.remove_edge(p, a)
                G.remove_edge(p, b)
                G.add_node(nid, xy=(float(fp[0]), float(fp[1])))
                G.add_edge(p, nid, km=dp)
                G.add_edge(nid, a, km=da)
                G.add_edge(nid, b, km=db)
                if peak_bridge_length(G, n_peaks) <= 1e-9 and mean_peak_detour(G, n_peaks, invD, tri) <= detour_target:
                    nodes.append([float(fp[0]), float(fp[1])])
                    changed = True
                else:
                    G.remove_node(nid)
                    G.add_edge(p, a, km=la)
                    G.add_edge(p, b, km=lb)
        if not changed:
            break
    return G, nodes


def smooth_steiner_nodes(G, nodes, n_peaks, invD, tri, detour_target):
    """Move non-peak degree >= 2 nodes toward their Weiszfeld geometric median to shorten track."""
    for _ in range(8):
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
            for _ in range(12):
                diff = nb_xy - cur
                dists = np.hypot(diff[:, 0], diff[:, 1])
                if np.any(dists < 1e-5):
                    break
                w = 1.0 / dists
                cur = (nb_xy * w[:, None]).sum(axis=0) / w.sum()
            cur = np.clip(cur, -30.0, 30.0)
            old_len = sum(G[u][v]["km"] for v in nbs)
            new_len = sum(math.dist(cur, nodes[v]) for v in nbs)
            if new_len + 0.005 < old_len:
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
    """Replace long core edges with shorter bridge-fixing or detour-fixing edges (node-to-edge or node-to-node)."""
    improved = True
    rounds = 0
    while improved and rounds < 4:
        improved = False
        rounds += 1
        cand_edges = sorted(G.edges(data=True), key=lambda e: -e[2]["km"])
        for u, v, data in cand_edges:
            if not G.has_edge(u, v):
                continue
            L = data["km"]
            if L < 1.8:
                break
            G.remove_edge(u, v)
            if not nx.is_connected(G):
                G.add_edge(u, v, km=L)
                continue

            bridges = list(nx.bridges(G))
            if bridges:
                # Find peak-separating bridges and their two extreme sides
                H = G.copy()
                H.remove_edges_from(bridges)
                comps = list(nx.connected_components(H))
                part = {x: idx for idx, c in enumerate(comps) for x in c}
                # Identify which components contain peaks
                T = nx.Graph()
                T.add_nodes_from(range(len(comps)))
                held = {i: 0 for i in range(len(comps))}
                for p in range(n_peaks):
                    held[part[p]] += 1
                for a, b in bridges:
                    T.add_edge(part[a], part[b])
                # Find components on opposite ends of the peak-bridge path
                # Simply test all nodes in part[u] (and part[v]) against edges in other components
                side_u = comps[part[u]]
                side_v = comps[part[v]]
                cur_edges = list(G.edges())

                # Collect candidate (endpoint, a, b, t, foot, d)
                cands = []
                # Check all nodes in side_u against edges in side_v (and vice versa), plus u, v against all other edges
                for src_set, dst_comp in ((side_u, part[v]), (side_v, part[u])):
                    for ep in src_set:
                        ep_xy = np.asarray(nodes[ep], float)
                        for a, b in cur_edges:
                            if part[a] != dst_comp and part[b] != dst_comp:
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
                            if d < L - 0.12:
                                cands.append((d, ep, a, b, t, foot))

                cands.sort(key=lambda x: x[0])
                applied = False
                for d, endpoint, a, b, t, foot in cands[:8]:
                    if t < 1e-3:
                        if G.has_edge(endpoint, a) or endpoint == a:
                            continue
                        G.add_edge(endpoint, a, km=math.dist(nodes[endpoint], nodes[a]))
                        ok = peak_bridge_length(G, n_peaks) <= 1e-9 and mean_peak_detour(G, n_peaks, invD, tri) <= detour_target
                        if ok:
                            improved = True
                            applied = True
                            break
                        G.remove_edge(endpoint, a)
                    elif t > 1.0 - 1e-3:
                        if G.has_edge(endpoint, b) or endpoint == b:
                            continue
                        G.add_edge(endpoint, b, km=math.dist(nodes[endpoint], nodes[b]))
                        ok = peak_bridge_length(G, n_peaks) <= 1e-9 and mean_peak_detour(G, n_peaks, invD, tri) <= detour_target
                        if ok:
                            improved = True
                            applied = True
                            break
                        G.remove_edge(endpoint, b)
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
                            applied = True
                            break
                        G.remove_node(nid)
                        G.add_edge(a, b, km=old_ab)
                if not applied:
                    G.add_edge(u, v, km=L)
            else:
                # No bridges! Removing (u, v) kept 2-edge-connectivity.
                # Check if detour is already ok (free prune!) or can be fixed by a much shorter chord!
                dmat = get_peak_dmat(G, n_peaks)
                cur_det = float((dmat[tri] * invD[tri]).mean())
                if cur_det <= detour_target:
                    improved = True
                    continue
                # Find shortest peak-to-peak chord < L - 0.25 that restores detour <= detour_target
                applied = False
                best_chord = None
                best_c_len = L - 0.25
                # Fast vectorized check over pairs with straight dist < best_c_len
                # Only check pairs where dmat[i,j] > straight_dist * 1.15
                P_arr = np.asarray(nodes[:n_peaks], float)
                D_sub = cdist(P_arr, P_arr)
                ii, jj = np.where(tri & (D_sub < best_c_len) & (dmat > D_sub * 1.15))
                if len(ii) > 0:
                    order = np.argsort(D_sub[ii, jj])
                    for idx in order[:40]:
                        a, b = int(ii[idx]), int(jj[idx])
                        cd = float(D_sub[a, b])
                        if cd >= best_c_len or G.has_edge(a, b):
                            continue
                        cand = np.minimum(
                            dmat,
                            np.minimum(
                                dmat[:, a : a + 1] + cd + dmat[b : b + 1, :],
                                dmat[:, b : b + 1] + cd + dmat[a : a + 1, :],
                            ),
                        )
                        if float((cand[tri] * invD[tri]).mean()) <= detour_target:
                            best_c_len = cd
                            best_chord = (a, b, cd)
                            break
                if best_chord is not None:
                    a, b, cd = best_chord
                    G.add_edge(a, b, km=cd)
                    improved = True
                    applied = True
                if not applied:
                    G.add_edge(u, v, km=L)
    return G, nodes


def smart_prune_core(G, nodes, n_peaks, invD, tri, detour_target, coords, pops, pop_tree, pop_weight=0.0):
    """Iteratively prune non-bridge edges with smallest (detour_inc / (km - pop_weight * unique_pop))."""
    cur_det = mean_peak_detour(G, n_peaks, invD, tri)
    while True:
        bridges = set(nx.bridges(G))
        best = None
        best_score = float("inf")
        for u, v, data in list(G.edges(data=True)):
            if (u, v) in bridges or (v, u) in bridges:
                continue
            km = data["km"]
            G.remove_edge(u, v)
            if nx.is_connected(G) and peak_bridge_length(G, n_peaks) <= 1e-9:
                det = mean_peak_detour(G, n_peaks, invD, tri)
                if det <= detour_target:
                    det_inc = max(det - cur_det, 1e-7)
                    sc = det_inc / max(km, 0.1)
                    if sc < best_score:
                        best_score = sc
                        best = (u, v, det)
            G.add_edge(u, v, km=km)
        if best is None:
            break
        u, v, det = best
        G.remove_edge(u, v)
        cur_det = det
    return G, cur_det


def finalize_core(nodes, edges, n_peaks, D, invD, tri, pairs, detour_target, coords, pops, pop_tree):
    """Given a 2-edge-connected initial peak graph, planarize, reduce detour, smart-prune, swap, Steiner, smooth."""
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
            if dmat[u, v] <= d * 1.10:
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
        for ratio, impr, d, u, v in cands[:14]:
            seg_pts = sample_segment(nodes[u], nodes[v], step=0.4)
            hits = set()
            for hl in pop_tree.query_ball_point(seg_pts, r=1.0):
                hits.update(hl)
            pop_gain = sum(pops[j] for j in hits if not cov[j]) / total_pop
            sc = ratio * (1.0 + 22.0 * pop_gain / max(d, 0.5))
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

    # Smart prune by marginal detour per km
    G, cur_det = smart_prune_core(G, nodes, n_peaks, invD, tri, detour_target, coords, pops, pop_tree)

    # Local edge-swap (both bridge-fixing and detour-fixing)
    G, nodes = edge_swap_local_search(G, nodes, n_peaks, invD, tri, detour_target)

    # Planarize any new crossings introduced by detour-fixing chords
    edges_tmp = [(int(u), int(v)) for u, v in G.edges()]
    edges_tmp = planarize_all(nodes, edges_tmp)
    G = make_graph(nodes, edges_tmp)

    # Re-prune after planarizing crossings (intersections create shortcuts!)
    G, cur_det = smart_prune_core(G, nodes, n_peaks, invD, tri, detour_target, coords, pops, pop_tree)

    # Steiner Y-junctions + Weiszfeld smoothing
    G, nodes = add_steiner_y_junctions(G, nodes, n_peaks, invD, tri, detour_target)
    G, nodes = smooth_steiner_nodes(G, nodes, n_peaks, invD, tri, detour_target)

    # Drop any isolated non-peak nodes created during edits
    isolates = [u for u in list(G.nodes()) if u >= n_peaks and G.degree(u) == 0]
    G.remove_nodes_from(isolates)

    edges = [(int(u), int(v)) for u, v in G.edges()]
    return G, nodes, edges, cur_det


def build_peak_core(peaks, people, detour_target=1.29):
    """Build 3 candidate 2-edge-connected low-detour cores (MST, TSP, Delaunay) and pick best."""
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

    candidates = []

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
    candidates.append((G1, nodes1, edges1))

    # Candidate 2: 2-opt TSP tour
    tour = tsp_2opt(D)
    nodes2 = [list(P[i]) for i in range(n)]
    edges2 = [(tour[i], tour[(i + 1) % n]) for i in range(n)]
    G2, nodes2, edges2, _ = finalize_core(
        nodes2, edges2, n, D, invD, tri, pairs, detour_target, coords, pops, pop_tree
    )
    candidates.append((G2, nodes2, edges2))

    # Candidate 3: Delaunay triangulation -> smart reverse delete
    if n >= 4:
        dl = Delaunay(P)
        dl_edges = set()
        for s in dl.simplices:
            for a, b in ((s[0], s[1]), (s[1], s[2]), (s[2], s[0])):
                if a > b:
                    a, b = b, a
                dl_edges.add((int(a), int(b)))
        nodes3 = [list(P[i]) for i in range(n)]
        edges3 = list(dl_edges)
        G3, nodes3, edges3, _ = finalize_core(
            nodes3, edges3, n, D, invD, tri, pairs, detour_target, coords, pops, pop_tree
        )
        candidates.append((G3, nodes3, edges3))

    best_eff = float("inf")
    best_cand = candidates[0]
    for Gc, nc, ec in candidates:
        L = sum(d["km"] for _, _, d in Gc.edges(data=True))
        _, pop_c = compute_coverage(nc, ec, coords, pops)
        eff = L - 400.0 * (pop_c / total_pop)
        if eff < best_eff:
            best_eff = eff
            best_cand = (Gc, nc, ec)

    Gc, nc, ec = best_cand
    return Gc, nc, ec, D, invD, tri


def bend_edges_for_population(G, nodes, edges, n_peaks, D, invD, tri, people, detour_target=1.312, target_share=0.785):
    """Bend core edges laterally toward nearby uncovered dense clusters (quadratic length cost!)."""
    X = np.asarray(people, dtype=float)
    coords = X[:, :2]
    pops = X[:, 2]
    total_pop = float(pops.sum())
    pop_tree = cKDTree(coords)
    neighbors_1km = pop_tree.query_ball_point(coords, r=1.05)

    cov, cur_pop = compute_coverage(nodes, edges, coords, pops)
    if cur_pop / total_pop >= target_share:
        return G, nodes, edges, cov, cur_pop

    for _pass in range(3):
        cur_edges = sorted(list(G.edges()), key=lambda e: -G[e[0]][e[1]]["km"])
        any_bent = False
        for u, v in cur_edges:
            if cur_pop / total_pop >= target_share:
                break
            if not G.has_edge(u, v):
                continue
            L = G[u][v]["km"]
            if L < 1.8:
                continue
            p = np.asarray(nodes[u], float)
            q = np.asarray(nodes[v], float)
            mid = 0.5 * (p + q)
            rad = min(0.5 * L + 2.2, 7.5)
            cand_ids = [ci for ci in pop_tree.query_ball_point(mid, r=rad) if not cov[ci]]
            if not cand_ids:
                continue

            # Rank candidate cells by local uncovered pop
            ab = q - p
            ab2 = float(ab[0] * ab[0] + ab[1] * ab[1])
            scored = []
            for ci in cand_ids:
                w = coords[ci]
                t = max(0.05, min(0.95, float(np.dot(w - p, ab) / ab2)))
                foot = p + t * ab
                h = float(np.hypot(w[0] - foot[0], w[1] - foot[1]))
                if h <= 0.98 or h > 3.2:
                    continue
                lpop = sum(pops[j] for j in neighbors_1km[ci] if not cov[j])
                # Approximate lateral bend cost ~ h_eff^2 / (L/2)
                h_eff = max(h - 0.90, 0.15)
                est_delta = (h_eff * h_eff) / max(0.5 * L, 0.8)
                scored.append((lpop / est_delta, ci, foot, h))
            if not scored:
                continue
            scored.sort(reverse=True)

            old_pts = sample_segment(p, q, step=0.2)
            old_hits = set()
            for hl in pop_tree.query_ball_point(old_pts, r=1.0):
                old_hits.update(hl)

            best_ratio = 0.0
            best_bend = None
            for _, ci, foot, h in scored[:18]:
                w = coords[ci]
                vec = w - foot
                # Try pulled-back bend points (saves huge km via quadratic cost!) and centroid
                targets = []
                if h > 1.0:
                    targets.append(foot + ((h - 0.92) / h) * vec)
                if h > 0.6:
                    targets.append(foot + ((h - 0.50) / h) * vec)
                targets.append(w)
                nb_u = [j for j in neighbors_1km[ci] if not cov[j]]
                if len(nb_u) >= 2:
                    w_nb = pops[nb_u]
                    cent = (coords[nb_u] * w_nb[:, None]).sum(axis=0) / float(w_nb.sum())
                    targets.append(cent)
                    c_vec = cent - foot
                    c_h = float(np.hypot(c_vec[0], c_vec[1]))
                    if c_h > 1.0:
                        targets.append(foot + ((c_h - 0.90) / c_h) * c_vec)

                for pt in targets:
                    pt = np.clip(pt, -30.0, 30.0)
                    d1 = math.dist(p, pt)
                    d2 = math.dist(pt, q)
                    delta = (d1 + d2) - L
                    if delta < 0.015 or delta > 2.8 or delta > 0.35 * L:
                        continue
                    pts1 = sample_segment(p, pt, step=0.2)
                    pts2 = sample_segment(pt, q, step=0.2)
                    hits = set()
                    for hl in pop_tree.query_ball_point(np.vstack([pts1, pts2]), r=0.995):
                        hits.update(hl)
                    gained = sum(pops[j] for j in hits if not cov[j])
                    lost = sum(pops[j] for j in old_hits if j not in hits)
                    net_gain = gained - lost
                    if net_gain <= 0:
                        continue
                    ratio = (net_gain / total_pop) / delta
                    if ratio > best_ratio:
                        best_ratio = ratio
                        best_bend = (pt, d1, d2)

            if best_bend is not None and best_ratio > 0.0010:
                pt, d1, d2 = best_bend
                nid = len(nodes)
                G.remove_edge(u, v)
                G.add_node(nid, xy=(float(pt[0]), float(pt[1])))
                G.add_edge(u, nid, km=d1)
                G.add_edge(nid, v, km=d2)
                det = mean_peak_detour(G, n_peaks, invD, tri)
                if det <= detour_target:
                    nodes.append([float(pt[0]), float(pt[1])])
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


def closest_point_single(pt, seg_a, seg_b):
    """Closest point on any segment to a single 2D point pt."""
    ab = seg_b - seg_a
    ab2 = ab[:, 0] * ab[:, 0] + ab[:, 1] * ab[:, 1]
    ab2_safe = np.where(ab2 > 1e-12, ab2, 1.0)
    ap = pt - seg_a
    t = np.clip((ap[:, 0] * ab[:, 0] + ap[:, 1] * ab[:, 1]) / ab2_safe, 0.0, 1.0)
    f = seg_a + t[:, None] * ab
    d2 = (pt[0] - f[:, 0]) ** 2 + (pt[1] - f[:, 1]) ** 2
    idx = int(np.argmin(d2))
    return float(math.sqrt(d2[idx])), idx, float(t[idx]), f[idx]


def add_population_coverage(G, nodes, people, cov, cur_pop, target_share=0.785, overshoot=0.008, max_spurs=700):
    """Greedily add exact-foot spurs with cluster centroids & tip-shortening, slightly overshooting for pruning."""
    X = np.asarray(people, dtype=float)
    coords = X[:, :2]
    pops = X[:, 2]
    total_pop = float(pops.sum())
    build_target_pop = min(0.999, target_share + overshoot) * total_pop

    if cur_pop >= target_share * total_pop:
        return G, nodes

    pop_tree = cKDTree(coords)
    neighbors_1km = pop_tree.query_ball_point(coords, r=1.05)

    edge_list = [(int(u), int(v)) for u, v in G.edges()]
    seg_a_list = [nodes[u] for u, v in edge_list]
    seg_b_list = [nodes[v] for u, v in edge_list]
    seg_a = np.asarray(seg_a_list, dtype=float)
    seg_b = np.asarray(seg_b_list, dtype=float)
    dist_to_net, best_e, best_t, foot_xy = closest_points_on_segments(coords, seg_a, seg_b)

    for _ in range(max_spurs):
        if cur_pop >= build_target_pop:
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
        eff_d = np.maximum(d_uncov - 0.96, 0.06)
        sc1 = local_pop / eff_d
        sc2 = local_pop / np.maximum(np.sqrt(d_uncov), 0.25)
        sc3 = pops[uncov_idx] / eff_d
        cand_pos = (
            set(np.argsort(-sc1)[:28].tolist())
            | set(np.argsort(-sc2)[:16].tolist())
            | set(np.argsort(-sc3)[:16].tolist())
        )

        rem_pop = build_target_pop - cur_pop
        best_ratio = -1.0
        best_cand = None
        best_new_cov = None

        for pos in cand_pos:
            ci = int(uncov_idx[pos])
            full_len = float(d_uncov[pos])
            if full_len < 1e-4:
                continue
            p_base = foot_xy[ci]
            q_full = coords[ci]
            vec = q_full - p_base

            # Candidate (p, q, eidx, t_val)
            cand_segs = [(p_base, q_full, int(best_e[ci]), float(best_t[ci]))]
            for pull in (0.97, 0.85, 0.50):
                if full_len > pull + 0.04:
                    q_s = p_base + ((full_len - pull) / full_len) * vec
                    cand_segs.append((p_base, q_s, int(best_e[ci]), float(best_t[ci])))

            nb_uncov = [j for j in neighbors_1km[ci] if not cov[j]]
            if len(nb_uncov) >= 2:
                w_nb = pops[nb_uncov]
                w_sum = float(w_nb.sum())
                if w_sum > 0:
                    cent = (coords[nb_uncov] * w_nb[:, None]).sum(axis=0) / w_sum
                    c_d, c_e, c_t, c_foot = closest_point_single(cent, seg_a, seg_b)
                    cand_segs.append((c_foot, cent, c_e, c_t))
                    if c_d > 1.01:
                        c_vec = cent - c_foot
                        cand_segs.append((c_foot, c_foot + ((c_d - 0.96) / c_d) * c_vec, c_e, c_t))

            for p, q, eidx, t_val in cand_segs:
                seg_len = float(math.dist(p, q))
                if seg_len < 0.02:
                    continue
                seg_pts = sample_segment(p, q, step=0.12)
                hits = set()
                for hl in pop_tree.query_ball_point(seg_pts, r=0.996):
                    hits.update(hl)
                new_cov = [j for j in hits if not cov[j]]
                if not new_cov:
                    continue
                gain = sum(pops[j] for j in new_cov)
                eff_gain = min(gain, rem_pop * 1.05)
                ratio = eff_gain / seg_len
                if ratio > best_ratio:
                    best_ratio = ratio
                    best_cand = (eidx, t_val, p, q)
                    best_new_cov = new_cov

        if best_cand is None or best_ratio <= 0:
            break

        eidx, t_val, p_foot, q_target = best_cand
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
            seg_a_list[eidx] = nodes[u]
            seg_b_list[eidx] = nodes[attach_id]
            seg_a_list.append(nodes[attach_id])
            seg_b_list.append(nodes[v])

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
        seg_a_list.append(nodes[attach_id])
        seg_b_list.append(nodes[new_id])
        seg_a = np.asarray(seg_a_list, dtype=float)
        seg_b = np.asarray(seg_b_list, dtype=float)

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


def trim_and_prune_spurs(G, nodes, n_peaks, people, target_share=0.783):
    """Exact zero-loss tip trimming + greedy margin-based pruning of leaf spurs."""
    X = np.asarray(people, dtype=float)
    coords = X[:, :2]
    pops = X[:, 2]
    total_pop = float(pops.sum())
    target_pop = target_share * total_pop
    pop_tree = cKDTree(coords)

    # Map each edge to the set of people cells it covers (exact step=0.05, r=0.999)
    edge_cov = {}
    cover_count = np.zeros(len(coords), dtype=np.int32)
    for u, v in G.edges():
        key = (u, v) if u < v else (v, u)
        pts = sample_segment(nodes[u], nodes[v], step=0.05)
        hits = set()
        for hl in pop_tree.query_ball_point(pts, r=0.999):
            hits.update(hl)
        edge_cov[key] = hits
        for j in hits:
            cover_count[j] += 1

    cur_pop = float(pops[cover_count > 0].sum())

    def min_t_for_cell(p, q, c, r=0.997):
        """Smallest t in [0, 1] such that dist(p + t*(q-p), c) <= r."""
        ab = q - p
        a2 = float(ab[0] * ab[0] + ab[1] * ab[1])
        if a2 < 1e-12:
            return 0.0
        pc = p - c
        b = 2.0 * float(pc[0] * ab[0] + pc[1] * ab[1])
        c_val = float(pc[0] * pc[0] + pc[1] * pc[1]) - r * r
        disc = b * b - 4.0 * a2 * c_val
        if disc < 0.0:
            # Closest point on segment
            return max(0.0, min(1.0, -b / (2.0 * a2)))
        t_low = (-b - math.sqrt(disc)) / (2.0 * a2)
        return max(0.0, min(1.0, t_low))

    # Pass 1: Exact zero-loss tip trimming and redundant leaf deletion
    for _ in range(6):
        changed = False
        leaves = [v for v in list(G.nodes()) if v >= n_peaks and G.degree(v) == 1]
        for v in leaves:
            if not G.has_node(v) or G.degree(v) != 1:
                continue
            u = next(iter(G.neighbors(v)))
            key = (u, v) if u < v else (v, u)
            hits = edge_cov[key]
            uniq = [j for j in hits if cover_count[j] == 1]
            if not uniq:
                for j in hits:
                    cover_count[j] -= 1
                del edge_cov[key]
                G.remove_node(v)
                changed = True
                continue
            p = np.asarray(nodes[u], float)
            q = np.asarray(nodes[v], float)
            L = math.dist(p, q)
            t_req = max(min_t_for_cell(p, q, coords[j]) for j in uniq)
            if t_req < 1e-4:
                # All unique cells are already within r of u! Delete leaf!
                # Check if they are truly covered by another edge at u (or if u is isolated - no, u has deg >= 1)
                if G.degree(u) >= 2:
                    for j in hits:
                        cover_count[j] -= 1
                    del edge_cov[key]
                    G.remove_node(v)
                    cur_pop = float(pops[cover_count > 0].sum())
                    changed = True
                    continue
            if (1.0 - t_req) * L > 0.03:
                new_q = p + t_req * (q - p)
                nodes[v] = [float(new_q[0]), float(new_q[1])]
                G.nodes[v]["xy"] = (float(new_q[0]), float(new_q[1]))
                G[u][v]["km"] = math.dist(nodes[u], nodes[v])
                # Update coverage for this edge
                for j in hits:
                    cover_count[j] -= 1
                pts = sample_segment(nodes[u], nodes[v], step=0.05)
                new_hits = set()
                for hl in pop_tree.query_ball_point(pts, r=0.999):
                    new_hits.update(hl)
                edge_cov[key] = new_hits
                for j in new_hits:
                    cover_count[j] += 1
                cur_pop = float(pops[cover_count > 0].sum())
                changed = True
        if not changed:
            break

    # Pass 2: Greedy margin-based leaf deletion & partial trimming down to target_pop
    while cur_pop > target_pop:
        leaves = [v for v in G.nodes() if v >= n_peaks and G.degree(v) == 1]
        if not leaves:
            break
        best_action = None
        best_cost = float("inf")  # pop_lost / km_saved
        slack = cur_pop - target_pop

        for v in leaves:
            u = next(iter(G.neighbors(v)))
            key = (u, v) if u < v else (v, u)
            hits = edge_cov[key]
            uniq = [j for j in hits if cover_count[j] == 1]
            L = G[u][v]["km"]
            if L < 1e-4:
                best_action = ("del", v, u, key, 0.0)
                best_cost = -1.0
                break
            pop_lost = float(pops[uniq].sum()) if uniq else 0.0
            if pop_lost <= slack:
                cost = pop_lost / L
                if cost < best_cost:
                    best_cost = cost
                    best_action = ("del", v, u, key, pop_lost)
            elif uniq and L > 0.15:
                # Try trimming the tip to drop only the farthest unique cell(s)
                p = np.asarray(nodes[u], float)
                q = np.asarray(nodes[v], float)
                ts = sorted(((min_t_for_cell(p, q, coords[j]), j) for j in uniq), reverse=True)
                dropped_pop = 0.0
                for idx_t in range(min(len(ts) - 1, 5)):
                    dropped_pop += float(pops[ts[idx_t][1]])
                    if dropped_pop > slack:
                        break
                    t_next = ts[idx_t + 1][0]
                    km_saved = (1.0 - t_next) * L
                    if km_saved > 0.05:
                        cost = dropped_pop / km_saved
                        if cost < best_cost:
                            best_cost = cost
                            best_action = ("trim", v, u, key, t_next)

        if best_action is None:
            break
        kind = best_action[0]
        if kind == "del":
            _, v, u, key, _ = best_action
            for j in edge_cov[key]:
                cover_count[j] -= 1
            del edge_cov[key]
            G.remove_node(v)
            cur_pop = float(pops[cover_count > 0].sum())
        else:
            _, v, u, key, t_next = best_action
            p = np.asarray(nodes[u], float)
            q = np.asarray(nodes[v], float)
            new_q = p + t_next * (q - p)
            nodes[v] = [float(new_q[0]), float(new_q[1])]
            G.nodes[v]["xy"] = (float(new_q[0]), float(new_q[1]))
            G[u][v]["km"] = math.dist(nodes[u], nodes[v])
            for j in edge_cov[key]:
                cover_count[j] -= 1
            pts = sample_segment(nodes[u], nodes[v], step=0.05)
            new_hits = set()
            for hl in pop_tree.query_ball_point(pts, r=0.999):
                new_hits.update(hl)
            edge_cov[key] = new_hits
            for j in new_hits:
                cover_count[j] += 1
            cur_pop = float(pops[cover_count > 0].sum())

    return G, nodes


def compact_graph(G, nodes, n_peaks):
    """Re-index nodes tightly so there are no unused/isolated nodes, keeping peaks at 0..n_peaks-1."""
    used = set(range(n_peaks))
    for u, v in G.edges():
        used.add(u)
        used.add(v)
    ordered = list(range(n_peaks)) + sorted(u for u in used if u >= n_peaks)
    remap = {old: new for new, old in enumerate(ordered)}
    new_nodes = [nodes[old] for old in ordered]
    new_links = [[remap[u], remap[v]] for u, v in G.edges()]
    return new_nodes, new_links


def solve(city):
    peaks = city["peaks"]
    people = city["people"]
    n_peaks = len(peaks)

    detour_core_target = 1.292
    detour_bend_target = 1.312
    target_share = 0.783

    G, nodes, edges, D, invD, tri = build_peak_core(peaks, people, detour_target=detour_core_target)
    G, nodes, edges, cov, cur_pop = bend_edges_for_population(
        G, nodes, edges, n_peaks, D, invD, tri, people,
        detour_target=detour_bend_target, target_share=target_share
    )
    G, nodes = add_population_coverage(
        G, nodes, people, cov, cur_pop, target_share=target_share, overshoot=0.010, max_spurs=700
    )
    G, nodes = trim_and_prune_spurs(G, nodes, n_peaks, people, target_share=target_share)

    out_nodes, out_links = compact_graph(G, nodes, n_peaks)
    return {
        "nodes": [[round(float(x), 5), round(float(y), 5)] for x, y in out_nodes],
        "links": out_links,
        "peaks": list(range(n_peaks)),
    }


if __name__ == "__main__":
    city = json.load(open(sys.argv[1]))
    net = solve(city)
    json.dump(net, open(sys.argv[2], "w"))

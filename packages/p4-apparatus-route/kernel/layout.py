"""Layout: from CIM to geometry (points).

Only two grammars are needed for the whole competition:
  * ``lanes``      - ranked graph inside compartment bands (P1/P3/P4/P5)
  * ``sequence``   - ordered steps left to right (also P4)
Both are deterministic: same CIM + same profile => same coordinates, which is
what makes the rebuild/diff checks in selfcheck meaningful.
"""
from __future__ import annotations

from .textfit import TextEngine
from .util import log

ARROW = {"activates": "arrow", "inhibits": "bar", "degrades": "bar", "binds": "dot",
         "modifies": "open", "translocates": "arrow", "secretes": "arrow",
         "interacts": "none", "contains": "none", "precedes": "arrow", "flows_to": "arrow", "references": "open",
         "unknown": "open", "signal": "open"}
DASH = {"unknown": [3, 2], "translocates": [4, 2], "signal": [4, 2]}
FEEDBACK_SIDE = {"up": -1, "down": 1}


# ------------------------------------------------------------------- ranks
def assign_ranks(entities: list[dict], relations: list[dict]) -> dict:
    """Longest-path ranking on a DAG built by keeping the most 'forward' edges.

    Cycles are normal in mechanism figures (HIF -> VHL -> HIF).  Which edge to drop
    matters: dropping the edge that runs against the order in which the material
    introduces the entities keeps the narrative flow (PHD2 -> HIF -> VHL) and turns
    the genuine feedback into a loop.  Entities may carry ``doc_order``; when they
    do not, document order falls back to list order.
    """
    ids = [e["id"] for e in entities]
    allowed = set(ids)
    doc = {e["id"]: float(e.get("doc_order", i)) for i, e in enumerate(entities)}
    cand = []
    for r in relations:
        s, d = r.get("src"), r.get("dst")
        if s not in allowed or d not in allowed or s == d:
            continue
        forward = 1 if doc.get(d, 0) > doc.get(s, 0) else 0
        reverse = 1 if doc.get(d, 0) < doc.get(s, 0) else 0
        cand.append((forward, -abs(doc.get(d, 0) - doc.get(s, 0)), s, d))
    cand.sort(reverse=True)
    dag: list[tuple[str, str]] = []
    adj: dict[str, set] = {i: set() for i in ids}

    def reaches(a: str, b: str) -> bool:
        stack, seen = [a], set()
        while stack:
            n = stack.pop()
            if n == b:
                return True
            if n in seen:
                continue
            seen.add(n)
            stack.extend(adj.get(n, ()))
        return False

    for _f, _d, s, d in cand:
        if d in adj[s]:
            continue
        if reaches(d, s):  # would close a cycle -> route as feedback instead
            continue
        adj[s].add(d)
        dag.append((s, d))

    indeg = {i: 0 for i in ids}
    for _u, v in dag:
        indeg[v] += 1
    queue = [i for i in ids if indeg[i] == 0]
    rank = {i: 0 for i in ids}
    while queue:
        n = queue.pop(0)
        for u, v in dag:
            if u != n:
                continue
            rank[v] = max(rank[v], rank[n] + 1)
            indeg[v] -= 1
            if indeg[v] == 0:
                queue.append(v)
    return rank


def _is_back_edge(r: dict, rank: dict, nodes: dict) -> bool:
    return rank.get(r.get("dst"), 0) <= rank.get(r.get("src"), 0)


# --------------------------------------------------------------- node sizing
def size_nodes(entities: list[dict], engine: TextEngine, size_pt: float,
               max_w: float, pad: tuple[float, float], leading: float = 1.25,
               min_pt: float = 5.0) -> dict:
    nodes = {}
    for e in entities:
        plan = engine.fit(e["label"], size_pt, max(1.0, max_w - 2 * pad[0]), max_w, min_pt=min_pt, leading=leading)
        w = min(max_w, max(plan["width"] + 2 * pad[0], pad[0] * 4 + 12))
        h = max(plan["height"] + 2 * pad[1], size_pt + 2 * pad[1] + 2)
        nodes[e["id"]] = {"id": "n_%s" % e["id"], "cim": e["id"], "label": e["label"],
                          "kind": e.get("kind"), "w": round(w, 2), "h": round(h, 2),
                          "lines": plan["lines"], "size": plan["size"],
                          "overflow": plan["overflow"], "x": 0.0, "y": 0.0,
                          "zone": e.get("zone") or "main"}
    return nodes


# ------------------------------------------------------------ panel layout
def layout_lanes(entities: list[dict], relations: list[dict], rect: tuple,
                 engine: TextEngine, profile: dict, cim: dict,
                 size_scale: float = 1.0, rank_override: dict | None = None) -> dict:
    """Ranked columns inside compartment bands, placed in a fixed rect.

    `rank_override` lets the caller rank the whole model once and then lay out
    sub-panels on the same column grid, so a node keeps its horizontal position
    across panels instead of jumping columns.
    """
    lay = profile["layout"]
    typ = profile["type"]
    x0, y0, x1, y1 = rect
    band_left = x0
    if lay.get("zone_gutter"):
        x0 += max((engine.width(z["label"], typ["zone_label"]) for z in cim["zones"]),
                  default=0) + 5
    gap_x = float(lay.get("gap_x", 10)) * size_scale
    gap_y = float(lay.get("gap_y", 7)) * size_scale
    pad = (float(lay.get("node_pad_x", 5)), float(lay.get("node_pad_y", 3)))
    full_rank = rank_override or assign_ranks(entities, relations)
    rank = {e["id"]: full_rank.get(e["id"], 0) for e in entities}

    nodes = size_nodes(entities, engine, max(float(typ["min_pt"]), float(typ["entity"]) * size_scale),
                       max_w=float(lay.get("max_node_pt", 96)),
                       pad=pad, leading=float(typ.get("leading", 1.25)),
                       min_pt=float(typ["min_pt"]))
    by_rank: dict[int, list[str]] = {}
    for e in entities:
        by_rank.setdefault(rank[e["id"]], []).append(e["id"])

    # Order siblings by the positions of their neighbors in adjacent ranks.
    # This keeps independent pairs on the same row and reduces fan-in crossings.
    neighbors = {i: [] for i in nodes}
    for edge in relations:
        a, b = edge.get("src"), edge.get("dst")
        if a in nodes and b in nodes and a != b:
            neighbors[a].append(b)
            neighbors[b].append(a)
    positions = {i: j for ids in by_rank.values() for j, i in enumerate(ids)}
    for forward in (True, False):
        for col in sorted(by_rank, reverse=not forward):
            def row_order(i):
                adjacent = [positions[j] for j in neighbors[i]
                            if (rank[j] < col if forward else rank[j] > col)]
                return sum(adjacent) / len(adjacent) if adjacent else positions[i]
            by_rank[col].sort(key=row_order)
            positions.update({i: j for j, i in enumerate(by_rank[col])})

    zone_order = [z["id"] for z in cim.get("zones", [])] or ["main"]
    if lay.get("zones", "auto") == "off":
        for i in nodes:
            nodes[i]["zone"] = "main"
        zones_present = ["main"]
    else:
        zones_present = [z for z in zone_order if any(nodes[i]["zone"] == z for i in nodes)]
        for z in dict.fromkeys(n["zone"] for n in nodes.values()):
            if z not in zones_present:
                zones_present.append(z)

    avail_w, avail_h = x1 - x0, y1 - y0
    single_band = zones_present == ["main"] and lay.get("zones", "auto") == "off"
    has_back = any(_is_back_edge(r, rank, nodes) for r in relations)
    band_pad = gap_y + (9 if has_back else 0)
    if single_band:
        band_pad = 2 * gap_y

    def row_heights(columns, zone):
        heights = []
        for ids in columns.values():
            members = [nodes[i] for i in ids if nodes[i]["zone"] == zone]
            for row, node in enumerate(members):
                if row == len(heights):
                    heights.append(node["h"])
                else:
                    heights[row] = max(heights[row], node["h"])
        return heights

    def measure(columns):
        widths = {c: max(nodes[i]["w"] for i in ids) for c, ids in columns.items()}
        heights = {}
        for z in zones_present:
            rows = row_heights(columns, z)
            heights[z] = sum(rows) + gap_y * max(0, len(rows) - 1) + band_pad
        width = sum(widths.values()) + gap_x * max(0, len(columns) - 1)
        height = sum(heights.values()) + gap_y * max(0, len(heights) - 1)
        return widths, heights, width, height

    col_w, band_h, total_w, total_h = measure(by_rank)
    # Keep related nodes in their ranked columns if a smaller row gap alone
    # makes room. The boxes and their measured text retain their full sizes.
    if total_w <= avail_w and total_h > avail_h and gap_y > 4:
        gaps = sum(len(row_heights(by_rank, z)) for z in zones_present)
        gaps += max(0, len(zones_present) - 1) + int(single_band)
        gap_y = max(4.0, gap_y - (total_h - avail_h) / max(1, gaps))
        band_pad = 2 * gap_y if single_band else gap_y + (9 if has_back else 0)
        col_w, band_h, total_w, total_h = measure(by_rank)
    if total_w > avail_w + 0.01 or total_h > avail_h + 0.01:
        # The entity order puts discovered pairs together. Keep that order
        # when folding ranks into shorter rows.
        ordered = list(nodes)
        best = None
        for count in range(1, len(nodes) + 1):
            columns = {}
            for z in zones_present:
                members = [i for i in ordered if nodes[i]["zone"] == z]
                for j, i in enumerate(members):
                    columns.setdefault(j % count, []).append(i)
            widths, heights, width, height = measure(columns)
            excess = max(0, width - avail_w) + max(0, height - avail_h)
            score = (excess, abs(count - len(set(rank.values()))), height)
            if best is None or score < best[0]:
                best = score, columns, widths, heights, width, height
        if best:
            _, by_rank, col_w, band_h, total_w, total_h = best

    ranks = sorted(by_rank)
    if len(ranks) > 1 and total_w < avail_w:
        gap_x += (avail_w - total_w) / (len(ranks) - 1)
    col_x, cursor = {}, x0
    for r in ranks:
        col_x[r] = cursor
        cursor += col_w[r] + gap_x
    usable_w = cursor - gap_x
    y_band = y0
    bands = []
    for z in zones_present:
        h = band_h[z]
        bands.append({"id": "band_%s" % z, "zone": z,
                      "label": "" if single_band else _zone_label(cim, z),
                      "x": round(band_left - 2, 2), "y": round(y_band, 2),
                      "w": round(usable_w + 4 - band_left, 2),
                      "h": round(h, 2)})
        rows = row_heights(by_rank, z)
        # A shared row center keeps a pair aligned even if one label wraps.
        for r in ranks:
            ids = [i for i in by_rank[r] if nodes[i]["zone"] == z]
            if not ids:
                continue
            top = y_band + band_pad / 2
            for row, i in enumerate(ids):
                nodes[i]["x"] = round(col_x[r] + (col_w[r] - nodes[i]["w"]) / 2, 2)
                nodes[i]["y"] = round(top + (rows[row] - nodes[i]["h"]) / 2, 2)
                top += rows[row] + gap_y
        # keep every node inside its own band (clamp, then report if it had to move)
        for r in ranks:
            for i in [x for x in by_rank[r] if nodes[x]["zone"] == z]:
                lo, hi = y_band + 2, y_band + h - nodes[i]["h"] - 2
                if hi < lo:
                    continue
                if not (lo <= nodes[i]["y"] <= hi):
                    nodes[i]["y"] = round(min(max(nodes[i]["y"], lo), hi), 2)
                    nodes[i]["clamped"] = True
        y_band += h + gap_y

    for i in nodes:
        nodes[i]["box"] = [nodes[i]["x"], nodes[i]["y"],
                           nodes[i]["x"] + nodes[i]["w"], nodes[i]["y"] + nodes[i]["h"]]

    edges = route_all(relations, nodes, rank, profile, bounds=(x0, y0, x1, y1))
    return {"nodes": list(nodes.values()), "edges": edges, "bands": bands,
            "rank": rank, "area": [x0, y0, x1, y1],
            "needed_height": round(total_h, 2),
            "overflow": {"width": max(0.0, total_w - avail_w),
                         "height": max(0.0, total_h - avail_h),
                         "shrink": round(size_scale, 3)}}


def layout_grid(entities: list[dict], relations: list[dict], rect: tuple,
                engine: TextEngine, profile: dict, cim: dict,
                size_scale: float = 1.0, rank_override: dict | None = None) -> dict:
    """Deliberately naive grammar used by the BASE arm of the A/B run.

    Fixed-size boxes in rows of four, no text measurement, no rank, no avoidance -
    it reproduces the typical "agent drops labelled rectangles on a grid" output so
    the comparison is about the pipeline, not about which renderer was used.
    """
    x0, y0, x1, _y1 = rect
    bw, bh, gap = 64.0, 20.0, 5.0
    per_row = max(1, int((x1 - x0 + gap) // (bw + gap)))
    nodes = {}
    for i, e in enumerate(entities):
        r, c = divmod(i, per_row)
        nodes[e["id"]] = {
            "id": "n_%s" % e["id"], "cim": e["id"], "label": e["label"],
            "kind": e.get("kind"), "w": bw, "h": bh,
            "lines": [e["label"][:34]], "size": float(profile["type"]["entity"]),
            "overflow": bool(e["label"]) and engine.width(e["label"][:34],
                                                           float(profile["type"]["entity"])) > bw - 6,
            "x": round(x0 + c * (bw + gap), 2), "y": round(y0 + r * (bh + gap), 2),
            "zone": e.get("zone") or "main",
        }
        nodes[e["id"]]["box"] = [nodes[e["id"]]["x"], nodes[e["id"]]["y"],
                                 nodes[e["id"]]["x"] + bw, nodes[e["id"]]["y"] + bh]
    rank = {e["id"]: i for i, e in enumerate(entities)}
    edges = route_all(relations, nodes, rank, profile)
    width_needed = per_row * (bw + gap)
    height_needed = ((len(entities) + per_row - 1) // per_row) * (bh + gap)
    return {"nodes": list(nodes.values()), "edges": edges, "bands": [], "rank": rank,
            "area": [x0, y0, x1, y0 + height_needed],
            "needed_height": round(height_needed, 2),
            "overflow": {"width": max(0.0, width_needed - (x1 - x0)),
                         "height": max(0.0, height_needed - (_y1 - y0)), "shrink": 1.0}}


def _zone_label(cim: dict, zone: str) -> str:
    for z in cim.get("zones", []):
        if z["id"] == zone:
            return z.get("label", zone)
    return zone.replace("_", " ").title()


# ------------------------------------------------------------------ routing
def route_all(relations: list[dict], nodes: dict, rank: dict, profile: dict,
              bounds: tuple | None = None) -> list[dict]:
    lay = profile["layout"]
    edges, idx = [], 0
    pair_count: dict = {}
    target_count: dict = {}
    for r in relations:
        s, d = r.get("src"), r.get("dst")
        if s not in nodes or d not in nodes or s == d:
            continue
        idx += 1
        sn, dn = nodes[s], nodes[d]
        head = ARROW.get(r.get("type"), "arrow")
        if r.get("direction") == "undetermined":
            head = "none"
        dash = DASH.get(r.get("type"))
        if r.get("confidence") == "verified":
            dash = None
        elif r.get("confidence") == "inferred":
            head, dash = "open", [3, 2]
        pair = (s, d)
        lane = pair_count.get(pair, 0)
        pair_count[pair] = lane + 1
        tcount = target_count.get(d, 0)
        target_count[d] = tcount + 1
        lateral = lane * 5.0
        entry_shift = (tcount - 0.5) * 2.6 if tcount else 0.0
        if _is_back_edge(r, rank, nodes):
            if r.get("type") == "unknown" and bounds:
                base = bounds[3] - 6.0 - lateral
            else:
                base = max(sn["y"] + sn["h"], dn["y"] + dn["h"]) + float(
                    lay.get("feedback_offset", 9)) + lateral
                if bounds:
                    base = min(base, bounds[3] - 5.0 - lateral)
            pts = _route_feedback(sn, dn, 0.0, base_override=base)
            label_pos = _mid(pts)
        elif (abs((sn["y"] + sn["h"] / 2) - (dn["y"] + dn["h"] / 2)) < 1
              and dn["x"] >= sn["x"] + sn["w"]):
            y = sn["y"] + sn["h"] / 2 + entry_shift
            pts = [[sn["x"] + sn["w"], y], [dn["x"], y]]
            label_pos = _mid(pts)
        elif dn["x"] >= sn["x"] + sn["w"] - 1:  # left -> right
            sy = sn["y"] + sn["h"] / 2
            ey = dn["y"] + dn["h"] / 2 + entry_shift
            mx = (sn["x"] + sn["w"] + dn["x"]) / 2 + lateral
            pts = [[sn["x"] + sn["w"], sy], [mx, sy], [mx, ey], [dn["x"], ey]]
            label_pos = [mx, (sy + ey) / 2]
        else:  # same column, vertical
            sx = sn["x"] + sn["w"] / 2 + entry_shift
            ex = dn["x"] + dn["w"] / 2
            my = (sn["y"] + sn["h"] + dn["y"]) / 2
            if dn["y"] >= sn["y"]:
                pts = [[sx, sn["y"] + sn["h"]], [sx, my], [ex, my], [ex, dn["y"]]]
            else:
                pts = [[sx, sn["y"]], [sx, my], [ex, my], [ex, dn["y"] + dn["h"]]]
            label_pos = [(sx + ex) / 2, my]
        edges.append({"id": "e_%s" % r["id"], "cim": r["id"], "type": r.get("type"),
                      "pts": [[round(x, 2), round(y, 2)] for x, y in pts],
                      "head": head, "dash": dash,
                      "label": _edge_label(r),
                      "label_pos": [round(v, 2) for v in label_pos]})
    return edges


def _route_feedback(sn: dict, dn: dict, offset: float, base_override: float | None = None) -> list:
    """Back edge: drop below both nodes, run across, come back up into dst."""
    base = base_override if base_override is not None else \
        max(sn["y"] + sn["h"], dn["y"] + dn["h"]) + offset
    return [[sn["x"] + sn["w"] / 2, sn["y"] + sn["h"]],
            [sn["x"] + sn["w"] / 2, base],
            [dn["x"] + dn["w"] / 2, base],
            [dn["x"] + dn["w"] / 2, dn["y"] + dn["h"]]]


def _edge_label(r: dict) -> str:
    if r.get("confidence") == "inferred":
        return "?"
    if r.get("type") == "degrades" and r.get("verb", "").lower() in ("target", "targets"):
        return "for degradation"
    if r.get("condition"):
        return "under " + r["condition"]
    if r.get("type") == "unknown":
        return "?"
    return ""


def _mid(pts: list) -> list:
    if len(pts) < 2:
        return pts[0] if pts else [0, 0]
    a, b = pts[len(pts) // 2 - 1], pts[len(pts) // 2]
    return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]


# --------------------------------------------------------------- QA metrics
def geometry_qa(panel: dict, canvas: tuple, margins: float) -> dict:
    nodes = panel["nodes"]
    overlaps = []
    for i in range(len(nodes)):
        for j in range(i + 1, len(nodes)):
            a, b = nodes[i]["box"], nodes[j]["box"]
            ox = min(a[2], b[2]) - max(a[0], b[0])
            oy = min(a[3], b[3]) - max(a[1], b[1])
            if ox > 0.5 and oy > 0.5:
                overlaps.append({"a": nodes[i]["id"], "b": nodes[j]["id"],
                                 "area": round(ox * oy, 2)})
    offcanvas = [n["id"] for n in nodes
                 if n["box"][0] < -0.5 or n["box"][1] < -0.5
                 or n["box"][2] > canvas[0] + 0.5 or n["box"][3] > canvas[1] + 0.5]
    overflow = [n["id"] for n in nodes if n.get("overflow")]
    crossings = _count_crossings(panel["edges"])
    min_pt = min([n["size"] for n in nodes] or [0])
    outside = []
    for band in panel.get("bands", []):
        for n in nodes:
            if n.get("zone") != band["zone"]:
                continue
            b = n["box"]
            if b[1] < band["y"] - 1.0 or b[3] > band["y"] + band["h"] + 1.0:
                outside.append(n["id"])
    return {"overlaps": overlaps, "offcanvas": offcanvas, "text_overflow": overflow,
            "edge_crossings": crossings, "min_font_pt": round(min_pt, 2),
            "outside_band": outside, "clamped": [n["id"] for n in nodes if n.get("clamped")],
            "node_count": len(nodes), "edge_count": len(panel["edges"])}


def _segments(edge: dict):
    pts = edge["pts"]
    for i in range(len(pts) - 1):
        yield (pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])


def _count_crossings(edges: list[dict]) -> int:
    segs = []
    for e in edges:
        for s in _segments(e):
            segs.append((e["id"], s))
    count = 0
    for i in range(len(segs)):
        for j in range(i + 1, len(segs)):
            if segs[i][0] == segs[j][0]:
                continue
            if _intersect(segs[i][1], segs[j][1]):
                count += 1
    return count


def _intersect(a, b) -> bool:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    a_h = abs(ay1 - ay2) < 0.5
    b_h = abs(by1 - by2) < 0.5
    if a_h and b_h:
        return False
    if not a_h and not b_h:
        return False
    if a_h:
        hy, hx1, hx2 = ay1, min(ax1, ax2), max(ax1, ax2)
        vx, vy1, vy2 = bx1, min(by1, by2), max(by1, by2)
    else:
        hy, hx1, hx2 = by1, min(bx1, bx2), max(bx1, bx2)
        vx, vy1, vy2 = ax1, min(ay1, ay2), max(ay1, ay2)
    return hx1 + 0.5 < vx < hx2 - 0.5 and vy1 + 0.5 < hy < vy2 - 0.5

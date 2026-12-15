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
def _family_rows(columns, families):
    """Reserve a rectangular block for direct siblings, including empty cells.

    A sequence can span several ranks. Compressing each column independently
    then slides unrelated children into the first family's outline.
    """
    col = {key: rank for rank, ids in columns.items() for key in ids}
    rows = {}
    occupied = set()
    # Process parents from left to right, then top to bottom within a rank.
    for parent in [key for rank in sorted(columns) for key in columns[rank]]:
        if parent not in families:
            continue
        ids = families[parent]
        if any(key in rows for key in ids):
            return {}  # shared children require an explicit geometry check
        slots = {r: [key for key in items if key in ids] for r, items in columns.items()}
        depth = max(map(len, slots.values()))
        left, right = min(col[key] for key in ids), max(col[key] for key in ids)
        start = 0
        while any((r, y) in occupied for r in range(left, right+1) for y in range(start, start+depth)):
            start += 1
        for r in range(left, right+1):
            occupied.update((r, y) for y in range(start, start+depth))
            rows.update({key: start+j for j, key in enumerate(slots.get(r, []))})
    for key, rank in col.items():
        if key not in rows:
            y = 0
            while (rank, y) in occupied:
                y += 1
            occupied.add((rank, y))
            rows[key] = y
    # In a pure parent column, align each parent with a middle child. Avoid
    # shifting a column shared with unrelated groups or spanning other ranks.
    for rank in sorted(columns, reverse=True):
        keys = columns[rank]
        if not all(k in families for k in keys):
            continue
        if any(set(keys) != ids and min(col[k] for k in ids) <= rank <= max(col[k] for k in ids)
               for ids in families.values()):
            continue
        target = {key: sorted(rows[k] for k in families[key])[len(families[key])//2] for key in keys}
        if len(set(target.values())) == len(keys):
            rows.update(target)
    return rows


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
    visible_zones = {e.get("zone", "unspecified") for e in entities}
    plain_band = profile.get("id") == "p3" and visible_zones == {"unspecified"} and all(
        z.get("label") in ("Unspecified","未注明","unspecified") for z in cim["zones"] if z["id"]=="unspecified")
    if lay.get("zone_gutter") and not plain_band:
        x0 += max((engine.width(z["label"], typ["zone_label"]) for z in cim["zones"] if z["id"] in visible_zones),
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
    if profile.get("id") in ("p1","p3"):
        for n in cim.get("numerics",[]):
            node = nodes.get(n.get("entity"))
            label = n.get("display_text") if profile.get("id") == "p1" else None
            if profile.get("id") == "p3" and n.get("unit") in ("fold","mL") and n.get("value"):
                label = str(n["value"])+("-fold" if n["unit"]=="fold" else " mL")
                if n.get("condition"):
                    label += " ("+n["condition"]+")"
            if node and label:
                pt = float(typ["note"])
                height = engine.line_height(pt,1.25)
                node.setdefault("measurements",[]).append(dict(id=n["id"],s=label,size=pt,height=height))
                node["w"] = max(node["w"],engine.width(label,pt)+2*pad[0])
                node["h"] += height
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

    families = {}
    if profile.get("id") == "p1":
        for rel in relations:
            if rel.get("type") == "contains" and rel["src"] in nodes and rel["dst"] in nodes:
                families.setdefault(rel["src"], set()).add(rel["dst"])
    if families:
        band_pad = max(band_pad,16)

    def row_map(columns):
        return _family_rows(columns, families) if families and len(zones_present) == 1 else {}

    def row_heights(columns, zone):
        heights = []
        reserved = row_map(columns)
        for ids in columns.values():
            members = [nodes[i] for i in ids if nodes[i]["zone"] == zone]
            for row, node in enumerate(members):
                row = reserved.get(node["cim"], row)
                while row >= len(heights):
                    heights.append(0)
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

    # Portrait diagrams can keep a simple path in reading order without folding.
    stack = False
    if plain_band and avail_h > avail_w and len(nodes)>2 and len(relations)==len(nodes)-1:
        successors = {r["src"]:r["dst"] for r in relations}
        starts = set(nodes)-set(successors.values())
        path = []
        current = next(iter(starts)) if len(starts)==1 else None
        while current in nodes and current not in path:
            path.append(current)
            current = successors.get(current)
        if len(path)==len(nodes) and current is None:
            widths, heights, width, height = measure({0:path})
            if width <= avail_w and height <= avail_h:
                stack = True
                by_rank = {0:path}
                rank = {node:i for i,node in enumerate(path)}
                col_w, band_h, total_w, total_h = widths, heights, width, height
    base_height = total_h
    if plain_band and len(zones_present)==1 and avail_h > total_h:
        gaps = len(row_heights(by_rank, zones_present[0])) - 1
        if gaps > 0:
            gap_y += min((avail_h-total_h)*.45/gaps, max(0,32-gap_y))
            col_w, band_h, total_w, total_h = measure(by_rank)
    # Reuse spare height after folding dense ranks, keeping arrowheads away
    # from the horizontal tracks that cross between compartment bands.
    if profile.get("id") == "p1" and zones_present and total_h < avail_h:
        # Leave room above the nodes for zone names, return tracks and bar tips.
        band_pad += min((avail_h-total_h)/len(zones_present), max(0, 50-band_pad))
        col_w, band_h, total_w, total_h = measure(by_rank)
        gaps = sum(max(0, len(row_heights(by_rank, z))-1) for z in zones_present) + len(zones_present)-1
        if gaps:
            gap_y += min(max(0, avail_h-total_h)/gaps, 18)
            col_w, band_h, total_w, total_h = measure(by_rank)
    if profile.get("id") == "p3" and len(zones_present) > 1 and total_h < avail_h:
        band_pad += min((avail_h-total_h)/len(zones_present), max(0,34-band_pad))
        col_w, band_h, total_w, total_h = measure(by_rank)
    ranks = sorted(by_rank)
    gutter = (avail_w-total_w)/2 if stack else 0
    if profile.get("id") == "p3" and len(relations) >= len(entities):
        gutter = min(26, max(0, (avail_w-total_w)/2))
    if profile.get("id")=="p3" and len(ranks)==2 and total_w<avail_w and len(entities)<=6:
        # Keep the columns centred without shrinking the allotted output or the bands.
        gutter=max(gutter,min(0.285*avail_w,max(0,(avail_w-total_w-75)/2)))
    if len(ranks) > 1 and total_w < avail_w:
        gap_x += (avail_w - total_w - 2*gutter) / (len(ranks) - 1)
    col_x, cursor = {}, x0 + gutter
    for r in ranks:
        col_x[r] = cursor
        cursor += col_w[r] + gap_x
    usable_w = cursor - gap_x + gutter
    # Keep the graph balanced between the title and the reserved legend.
    # Band labels, node centers and routed endpoints share the same origin.
    y_band = y0
    if profile.get("id") in ("p1","p3"):
        y_band += max(0, avail_h-total_h)/2
    bands = []
    reserved = row_map(by_rank)
    for z in zones_present:
        h = band_h[z]
        bands.append({"id": "band_%s" % z, "zone": z,
                      "label": "" if single_band or plain_band else _zone_label(cim, z),
                      "x": round(band_left - 2, 2), "y": round(y_band, 2),
                      "w": round(usable_w + 4 - band_left, 2),
                      "h": round(h, 2)})
        rows = row_heights(by_rank, z)
        # A shared row center keeps a pair aligned even if one label wraps.
        for r in ranks:
            ids = [i for i in by_rank[r] if nodes[i]["zone"] == z]
            if not ids:
                continue
            for row, i in enumerate(ids):
                row = reserved.get(i, row)
                top = y_band + band_pad / 2 + sum(rows[:row]) + gap_y * row
                nodes[i]["x"] = round(col_x[r] + (col_w[r] - nodes[i]["w"]) / 2, 2)
                nodes[i]["y"] = round(top + (rows[row] - nodes[i]["h"]) / 2, 2)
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

    if plain_band and lay.get("compact") and len(bands)==1:
        # Find a path by adjacency, independently of the input sentence order.
        n = len(nodes)
        nxt = {r["src"]:r["dst"] for r in relations}
        start = set(nodes)-set(nxt.values())
        u = next(iter(start)) if len(start)==1 else None
        path = []
        while u in nodes and u not in path:
            path.append(u)
            u = nxt.get(u)
        width = max(nd["w"] for nd in nodes.values())
        height = max(nd["h"] for nd in nodes.values())
        candidates = []
        if len(relations)==n-1 and len(path)==n and u is None:
            for cols in range(n,0,-1):
                grid = {}
                for i,node in enumerate(path):
                    row,col = divmod(i,cols)
                    grid[node] = (cols-1-col if row%2 else col,row)
                candidates.append((cols,1+(n-1)//cols,grid))
        elif len(relations)==n-1 and 4<=n<=9 and max(map(len,neighbors.values()))==n-1 and len({tuple(sorted((r["src"],r["dst"]))) for r in relations})==n-1:
            center = max(neighbors,key=lambda k:len(neighbors[k]))
            others = [k for k in nodes if k!=center]
            slots = [(0,0),(2,0),(1,1),(0,1),(2,1)]
            if len(others)<=5:
                candidates.append((3,2,{center:(1,0),**dict(zip(others,slots))}))
            slots = [(0,1),(2,1),(1,0),(1,2),(0,0),(2,2),(2,0),(0,2)]
            candidates.append((3,3,{center:(1,1),**dict(zip(others,slots))}))
        for cols,rows,grid in candidates:
            if (set(grid)!=set(nodes) or cols*width+max(0,cols-1)*15+4>avail_w or
                    rows*height+max(0,rows-1)*12+6>avail_h):
                continue
            for key,(col,row) in grid.items():
                nd=nodes[key]
                x=x0+(avail_w-width-4)*(col/(cols-1) if cols>1 else .5)+2+(width-nd["w"])/2
                y=y0+(avail_h-height-6)*(row/(rows-1) if rows>1 else .5)+3+(height-nd["h"])/2
                nd.update(x=round(x,2),y=round(y,2))
                nd["box"]=[nd["x"],nd["y"],nd["x"]+nd["w"],nd["y"]+nd["h"]]
                nd.pop("clamped",None)
            total_w = width*cols+15*(cols-1)+4
            total_h = height*rows+12*(rows-1)+6
            break
        bands[0].update(x=x0-2,y=y0-1,w=avail_w+4,h=avail_h+2)
    edges = route_all(relations, nodes, rank, profile, bounds=(x0, y0, x1, y1))
    if profile.get("id") == "p1":
        # Prefer tracks within the diagram instead of detours to the page edge.
        limit = min(y1, y0 + (avail_h+total_h)/2)
        _separate_routes(edges, relations, nodes, (x0, max(y0,limit-total_h), x1, limit), schematic=True)
    if profile.get("id") == "p3":
        _separate_routes(edges, relations, nodes, (x0, y0, x1, y1))
    outlines = []
    for parent, ids in families.items():
        boxes = [nodes[key]["box"] for key in ids]
        bounds = [min(b[0] for b in boxes)-3, min(b[1] for b in boxes)-3,
                  max(b[2] for b in boxes)+3, max(b[3] for b in boxes)+3]
        outlines.append({"parent": parent, "members": sorted(ids), "box": bounds})
    if outlines and len(bands)==1:
        band=bands[0]
        left=max(x0-6,min([band["x"]]+[o["box"][0]-3 for o in outlines]))
        right=min(x1+6,max([band["x"]+band["w"]]+[o["box"][2]+3 for o in outlines]))
        band.update(x=round(left,2),w=round(right-left,2))
    return {"nodes": list(nodes.values()), "edges": edges, "bands": bands, "outlines": outlines,
            "rank": rank, "area": [x0, y0, x1, y1],
            "needed_height": round(base_height if profile.get("id") == "p1" else total_h, 2),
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
        if r.get("confidence") == "verified" and r.get("type")!="translocates":
            dash = None
        elif r.get("confidence") == "inferred":
            head, dash = ("none" if r.get("direction")=="undetermined" else "open"), [3, 2]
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
        if profile.get("id")=="p1" and r.get("type")=="contains" and sn["x"]<dn["x"]:
            # Avoid overlaying a sequence arrow or cutting through an intermediate child.
            between = [n for n in nodes.values() if sn["x"]<n["x"]<dn["x"]]
            if between:
                top = min(n["y"] for n in [sn,dn,*between])-6
                sx = sn["x"]+sn["w"]/2
                ex = dn["x"]+dn["w"]/2
                if bounds is None or top>=bounds[1]:
                    pts = [[sx,sn["y"]],[sx,top],[ex,top],[ex,dn["y"]]]
        edges.append({"id": "e_%s" % r["id"], "cim": r["id"], "type": r.get("type"),
                      "pts": [[round(x, 2), round(y, 2)] for x, y in pts],
                      "head": head, "dash": dash,
                      "label": _edge_label(r),
                      "label_pos": [round(v, 2) for v in label_pos]})
    return edges


def _through_box(seg, box, margin=0):
    x, y, u, v = seg
    a, b, c, d = box
    return (min(x, u) < c + margin and max(x, u) > a - margin
            and min(y, v) < d + margin and max(y, v) > b - margin)


def _near_parallel(p, q):
    for axis in (0, 1):
        if p[axis] == p[axis+2] and q[axis] == q[axis+2] and abs(p[axis]-q[axis]) < 3:
            a, b = sorted(p[1-axis::2])
            c, d = sorted(q[1-axis::2])
            return min(b, d) - max(a, c) > 1
    return False


def _bend_collision(s,t):
    # Two different bends sharing a coordinate look like one straight crossing.
    return any((x-u)**2 + (y-v)**2 < 16 for x,y in (s[:2],s[2:]) for u,v in (t[:2],t[2:]))


def _separate_routes(edges, relations, nodes, bounds, schematic=False):
    """Choose orthogonal candidates with free ports and clear node interiors."""
    links = {r["id"]: r for r in relations}
    occupied, ports = [], []
    left, top, right, bottom = bounds

    def ends(edge):
        link = links[edge["cim"]]
        return nodes[link["src"]]["box"], nodes[link["dst"]]["box"]

    def candidates(box, paired):
        x, y, u, v = box
        cx, cy = (x+u)/2, (y+v)/2
        if schematic:
            cx, cy = round(cx, 2), round(cy, 2)
        # A pair of parallel links needs two clear ports even on a short box.
        offsets = (-3.7, 3.7, 0, -8, 8) if paired and v-y >= 14.5 else (0, -8, 8)
        for delta in offsets:
            for a, b, dx, dy in ((x, cy+delta, -1, 0), (u, cy+delta, 1, 0),
                                 (cx+delta, y, 0, -1), (cx+delta, v, 0, 1)):
                if abs(delta) == 8 and (dx and v-y < 22 or dy and u-x < 22):
                    continue
                if not (left <= a+6*dx <= right and top <= b+6*dy <= bottom):
                    continue
                penalty = 10 if paired and not delta else abs(delta)
                yield (a, b), (dx, dy), sum((a-i)**2+(b-j)**2 < 49 for i,j in ports)*50000 + penalty

    def paths(a, b, p, q):
        x, y = a
        u, v = b
        if x == u or y == v:
            yield [a, b]
        if p[0] != 0 and q[1] != 0:
            yield [a, (u, y), b]
        elif p[1] != 0 and q[0] != 0:
            yield [a, (x, v), b]
        elif p[0] and v != y:
            for k in ((x+u)/2, (x+u)/2-10, (x+u)/2+10, x+9*p[0], u+9*q[0], left+3, right-3, left+10, right-10):
                if left <= k <= right:
                    yield [a, (k,y), (k,v), b]
        elif p[1] and u != x:
            turns=() if schematic else (y+15*p[1],v+15*q[1],y+20*p[1],v+20*q[1])
            for k in ((y+v)/2, y+9*p[1], v+9*q[1], top+3, bottom-3, top+10, bottom-10,*turns):
                if top <= k <= bottom:
                    yield [a, (x,k), (u,k), b]

        if p[0] and q[0]:
            m, n = x+10*p[0], u+10*q[0]
            if left <= m <= right and left <= n <= right and m != n:
                for k in (top+3,bottom-3,(y+v)/2):
                    if abs(k-y)>5 and abs(k-v)>5:
                        yield [a,(m,y),(m,k),(n,k),(n,v),b]

        if p[0] and q[1]:
            for m in (left+4,right-4):
                for n in (top+4,bottom-4):
                    yield [a,(m,y),(m,n),(u,n),b]
        if p[1] and q[0]:
            for m in (left+4,right-4):
                for n in (top+4,bottom-4):
                    yield [a,(x,n),(m,n),(m,v),b]

    def aligned(a, b, d):
        return (b[0]-a[0])*d[0]+(b[1]-a[1])*d[1] >= 5.5

    def route(edge):

        source, target = ends(edge)
        paired = any(other is not edge and ends(other) in (
            (source, target), (target, source)) for other in edges)
        best, choice = float("inf"), edge["pts"]
        for a, p, cost in candidates(source, paired):
            for b, q, penalty in candidates(target, paired):
                if cost + penalty >= best:
                    continue
                for path in paths(a,b,p,q):
                    if not aligned(a,path[1],p) or not aligned(b,path[-2],q):
                        continue
                    segs = [s+t for s,t in zip(path,path[1:])]
                    score = cost + penalty + 13*len(segs)
                    if not schematic and edge.get("head")=="bar":
                        approach=sum(abs(a-b) for a,b in zip(path[-2],path[-1]))
                        score+=max(0,14-approach)*12
                    score += sum(abs(x-u)+abs(y-v) for x,y,u,v in segs)
                    if score >= best or any(_through_box(s,n["box"],-0.01) for n in nodes.values() for s in segs):
                        continue
                    score += sum(14000 if _near_parallel(s,t) or _bend_collision(s,t) else 600 if _intersect(s,t) else 0
                                 for s in segs for t in occupied)
                    if score < best:
                        best, choice = score, path
        edge["pts"] = [[round(x,2),round(y,2)] for x,y in choice]
        edge["label_pos"] = _mid(edge["pts"])
        edge["routed"] = True
        occupied.extend(_segments(edge))
        ports.extend((edge["pts"][0], edge["pts"][-1]))

    def quality():
        qa = geometry_qa({"nodes":list(nodes.values()),"edges":edges}, (right,bottom), 0)
        return (len(qa["overlaps"]), qa["edge_crossings"],
                sum(abs(x-u)+abs(y-v)+13 for e in edges for x,y,u,v in _segments(e)))

    ordered = sorted(edges, key=lambda e: sum(abs(a-b) for a,b in zip(*ends(e))))
    for edge in ordered:
        route(edge)
    best = quality()
    if best[:2] != (0,0):
        saved = [e.copy() for e in edges]
        for order in (reversed(ordered), edges, reversed(edges)):
            occupied, ports = [], []
            for edge in order:
                route(edge)
            score = quality()
            if score < best:
                best, saved = score, [e.copy() for e in edges]
            if best[:2] == (0,0):
                break
        for edge, prior in zip(edges, saved):
            edge.update(prior)
    # Re-open the ports of each edge while all other tracks remain fixed.
    for edge in reversed(ordered):
        if best[:2] == (0,0):
            break
        occupied = [s for e in edges if e is not edge for s in _segments(e)]
        ports = [p for e in edges if e is not edge for p in (e["pts"][0], e["pts"][-1])]
        old = edge.copy()
        route(edge)
        score = quality()
        if score < best:
            best = score
        else:
            edge.update(old)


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
    for j, group in enumerate(panel.get("outlines", [])):
        for node in nodes:
            if node["cim"] not in group["members"] and _through_box(node["box"], group["box"]):
                overlaps.append({"a": group["parent"], "b": node["id"], "kind": "unrelated_group_member"})
        for other in panel["outlines"][:j]:
            if _through_box(group["box"], other["box"]):
                overlaps.append({"a": group["parent"], "b": other["parent"], "kind": "overlapping_groups"})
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
    hits = _crossing_points(panel["edges"])
    crossings = len(hits)
    ports, tracks = [], []
    for e in panel["edges"]:
        if not e.get("routed"):
            continue
        for n in nodes:
            if any(_through_box(s, n["box"], -0.05) for s in _segments(e)):
                overlaps.append({"a": e["id"], "b": n["id"], "kind": "edge_through_node"})
        for x,y in (e["pts"][0], e["pts"][-1]):
            for key,u,v in ports:
                if (x-u)**2 + (y-v)**2 < 49:
                    overlaps.append({"a": e["id"], "b": key, "kind": "crowded_ports"})
            ports.append((e["id"],x,y))
        for key,t in tracks:
            if any(_near_parallel(s,t) for s in _segments(e)):
                overlaps.append({"a": e["id"], "b": key, "kind": "overlapping_routes"})
            elif any(_bend_collision(s,t) for s in _segments(e)):
                overlaps.append({"a": e["id"], "b": key, "kind": "ambiguous_bends"})
        tracks.extend((e["id"],s) for s in _segments(e))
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
            "edge_crossings": crossings, "crossing_points":hits, "min_font_pt": round(min_pt, 2),
            "outside_band": outside, "clamped": [n["id"] for n in nodes if n.get("clamped")],
            "node_count": len(nodes), "edge_count": len(panel["edges"])}


def _segments(edge: dict):
    pts = edge["pts"]
    for i in range(len(pts) - 1):
        yield (pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])


def _crossing_points(edges):
    segments=[(e["id"],s) for e in edges for s in _segments(e)]
    results=[]
    for i,(first,s) in enumerate(segments):
        for second,t in segments[i+1:]:
            if first==second:
                continue
            point=_crossing_point(s,t)
            if point is not None:
                results.append(dict(edges=[first,second],point_pt=[round(k,4) for k in point]))
    return results


def _count_crossings(edges):
    return len(_crossing_points(edges))


def _crossing_point(a,b):
    """Interior intersection in page coordinates, excluding shared endpoints."""
    x,y,end_x,end_y=a
    u,v,last_u,last_v=b
    dx,dy=end_x-x,end_y-y
    du,dv=last_u-u,last_v-v
    det=dx*dv-dy*du
    if abs(det)<1e-10:
        return None
    t=((u-x)*dv-(v-y)*du)/det
    k=((u-x)*dy-(v-y)*dx)/det
    if not (0<t<1 and 0<k<1):
        return None
    if min(t,1-t)**2*(dx*dx+dy*dy)<=.25 or min(k,1-k)**2*(du*du+dv*dv)<=.25:
        return None
    return x+t*dx,y+t*dy


def _intersect(a,b):
    return _crossing_point(a,b) is not None

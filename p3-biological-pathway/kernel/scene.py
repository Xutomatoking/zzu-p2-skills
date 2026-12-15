"""Scene assembly: CIM + profile -> a flat, backend-agnostic item list.

Every item carries a stable ``id`` and, when it depicts something scientific,
a ``cim`` pointer.  The same list is serialised to SVG (vector source), PDF
(vector export), PNG (raster of the PDF) and PPTX (native shapes), so all four
share one geometry - no renderer is allowed to re-flow text.

Units: points, origin top-left, y down.
"""
from __future__ import annotations

import math
import re

from . import layout as lay
from .reliability import InputIssue
from .textfit import TextEngine
from .util import mm2pt

INK = "#1A1A1A"
EDGE = "#333333"
ZONE_FILL = "#F6F7F9"
ZONE_STROKE = "#D9DDE3"
MUTED = "#6B7280"


def tint(hex_color: str, amount: float = 0.12) -> str:
    hex_color = (hex_color or "#888888").lstrip("#")
    if len(hex_color) != 6:
        hex_color = "888888"
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (0, 2, 4))
    r = int(round(r + (255 - r) * (1 - amount)))
    g = int(round(g + (255 - g) * (1 - amount)))
    b = int(round(b + (255 - b) * (1 - amount)))
    return "#%02X%02X%02X" % (r, g, b)


def _text_item(item_id, x, y, s, size, fill=INK, anchor="start", weight="regular",
               family=None, cim=None, layer="text"):
    return {"t": "text", "id": item_id, "x": round(x, 2), "y": round(y, 2), "s": s,
            "size": round(size, 2), "fill": fill, "anchor": anchor, "weight": weight,
            "family": family, "cim": cim, "layer": layer}


def _rect_item(item_id, x, y, w, h, fill=None, stroke=None, sw=0.6, r=0.0,
               dash=None, cim=None, layer="shape"):
    return {"t": "rect", "id": item_id, "x": round(x, 2), "y": round(y, 2),
            "w": round(w, 2), "h": round(h, 2), "fill": fill, "stroke": stroke,
            "sw": round(sw, 2), "r": round(r, 2), "dash": dash, "cim": cim, "layer": layer}


def _poly_item(item_id, pts, fill=None, stroke=None, sw=0.6, closed=False,
               dash=None, cim=None, layer="shape"):
    return {"t": "poly", "id": item_id, "pts": [[round(x, 2), round(y, 2)] for x, y in pts],
            "fill": fill, "stroke": stroke, "sw": round(sw, 2), "closed": closed,
            "dash": dash, "cim": cim, "layer": layer}


def _line_item(item_id, x1, y1, x2, y2, stroke=EDGE, sw=0.6, dash=None, cim=None,
               layer="shape"):
    return {"t": "line", "id": item_id, "x1": round(x1, 2), "y1": round(y1, 2),
            "x2": round(x2, 2), "y2": round(y2, 2), "stroke": stroke, "sw": round(sw, 2),
            "dash": dash, "cim": cim, "layer": layer}


# --------------------------------------------------------------- panel split
def split_panels(cim: dict, materials: dict, constraints: dict, profile: dict) -> list[dict]:
    labels = constraints.get("panels") or profile["layout"].get("panels") or []
    entities = cim.get("entities", [])
    relations = cim.get("relations", [])
    if not labels or len(labels) < 2:
        return [{"id": "P0", "label": "", "entities": entities, "relations": relations}]

    texts = {}
    for label in labels:
        marker = "(%s)" % label
        found = ""
        for src in materials.get("sources", []):
            for blk in src.get("blocks", []):
                if marker in blk["text"]:
                    start = blk["text"].find(marker)
                    tail = blk["text"][start:]
                    nxt = re.search(r"\((?:%s)\)" % "|".join(
                        re.escape(x) for x in labels if x != label), tail)
                    found = tail[:nxt.start()] if nxt else tail
                    if len(found) > 60:
                        break
            if len(found) > 60:
                break
        texts[label] = found.lower()

    if not any(texts.values()):
        return [{"id": "P0", "label": "", "entities": entities, "relations": relations}]

    label_of = {e["id"]: e["label"] for e in entities}
    assigned = {label: [] for label in labels}
    for r in relations:
        scores = {}
        for label in labels:
            body = texts[label]
            if not body:
                scores[label] = 0
                continue
            score = 0
            for eid in (r.get("src"), r.get("dst")):
                name = (label_of.get(eid) or "").lower()
                if name and name in body:
                    score += 2
            quote = ((r.get("evidence") or {}).get("quote") or "").lower()
            for word in re.findall(r"[a-z]{6,}", quote):
                if word in body:
                    score += 0.2
            scores[label] = score
        best = max(scores.items(), key=lambda kv: (kv[1], -labels.index(kv[0])))
        target = best[0] if best[1] > 0 else labels[0]
        assigned[target].append(r)

    panels = []
    for label in labels:
        rels = assigned[label]
        eids = {r["src"] for r in rels} | {r["dst"] for r in rels}
        sub = [e for e in entities if e["id"] in eids]
        if not sub:
            continue
        panels.append({"id": "P%s" % label, "label": label, "entities": sub, "relations": rels})
    if not panels:
        return [{"id": "P0", "label": "", "entities": entities, "relations": relations}]
    return panels


def _optical_scene(cim, profile, engine, title, w, h):
    """Use a common axis and proportional spacing only when distances are known."""
    readings = {n["role"]: n for n in cim["numerics"]}
    factors = {"mm":1, "cm":10, "m":1000, "毫米":1, "厘米":10, "米":1000}
    def distance(k):
        n = readings.get(k)
        return float(n["value"])*factors[n["unit"]] if n else 0
    count = len(cim["relations"])
    lengths = [distance(str(i)) for i in range(count)]
    total = sum(lengths)
    scaled = bool(total and min(lengths)/total >= (.22 if count == 2 else .18))
    x = [w*(.15+.7*(sum(lengths[:i])/total if scaled else i/count)) for i in range(count+1)]
    y = h*.48
    accent, light = "#075D70", "#C76519"
    size = min(14, max(7, w*.028))
    fit = engine.fit(title, size*1.4, w*.88, h*.18, min_pt=7, max_lines=2)
    items = [_text_item(f"title_{i}", w*.06, h*.1+i*fit["size"]*1.2, s, fit["size"],
                        weight="bold") for i,s in enumerate(fit["lines"])]
    labels = ["Light source"] + [e.get("lens_form","Lens") for e in cim["entities"][1:-1]] + ["Screen"]
    if count > 2:
        labels[0] = "Source"
        for i,e in enumerate(cim["entities"]):
            text = labels[i]+" "+e["label"]
            clearance = min(x[i]-x[i-1] if i else 2*x[i], x[i+1]-x[i] if i<count else 2*(w-x[i]))
            size = max(8.5, min(size, size*(clearance-5)/max(1, engine.width(text,size,"bold"))))
    for i,e in enumerate(cim["entities"]):
        key = e["id"]
        center = x[i]
        items.append(_text_item("name_"+key, center, y-h*.2, labels[i]+" "+e["label"],
                                size, anchor="middle", weight="bold", cim=key, layer="labels"))
        if not i:
            items.append(dict(t="ellipse",id="lamp",cx=center,cy=y,rx=size,ry=size,fill="#FFDB94",
                              stroke=light,sw=1.3,cim=key,layer="components"))
        elif labels[i] in ("Concave","Convex"):
            rim = []
            for side in (-1,1):
                for j in range(33):
                    u = side*(j/16-1)
                    radius = (.18+.46*u*u if labels[i]=="Concave" else .64-.54*u*u)*size
                    rim.append([center+side*radius,y+u*h*.15])
            items.append(_poly_item("component_"+key,rim,fill="#D7EBF1",stroke=accent,sw=1.2,
                                    closed=True,cim=key,layer="components"))
        else:
            items.append(_rect_item("component_"+key, center-size*.35, y-h*.15, size*.7, h*.3,
                                     fill="#D7EBF1" if i<count else "#E6ECEC", stroke=accent,
                                     sw=1.2, r=size*.34 if i<count else 0, cim=key, layer="components"))
        focal_key = "focal" if i == 1 else f"focal_{i-1}"
        focal = readings.get(focal_key)
        if focal:
            items.append(_text_item(focal_key,center,y+h*.21,"f = "+focal["value"]+" "+focal["unit"],size,
                                    fill=accent,anchor="middle",cim=focal["id"],layer="labels"))
        start = y+h*(.225 if focal else .17)
        items.append(_line_item("guide_"+key, center,start,center,h*.79,
                                stroke=MUTED,dash=[2,2],cim=key,layer="dimensions"))
    for i,e in enumerate(cim["relations"]):
        l,r = x[i:i+2]
        extent = {"Source":1, "Light source":1, "Concave":.18, "Convex":.64}
        path = [[l+extent.get(labels[i],.35)*size,y], [r-size*extent.get(labels[i+1],.35),y]]
        items.extend(_edge_items(dict(id="e_"+e["id"],cim=e["id"],pts=path,head="arrow"),profile))
        if n := readings.get(str(i)):
            k = n["id"]
            items.append(_line_item("span_"+k,l,h*.77,r,h*.77,stroke=accent,cim=k,layer="dimensions"))
            items.append(_text_item("value_"+k,(l+r)/2,h*.74,n["value"]+" "+n["unit"],size,
                                    fill=accent,anchor="middle",cim=k,layer="dimensions"))
    note = "Light direction    /    Proportional spacing" if scaled else "Light direction    /    Schematic spacing"
    items.append(_text_item("key",w*.06,h*.92,note,size*.85,fill=MUTED,layer="legend"))
    boxes = []
    for it in items:
        if it["t"] == "text":
            width = engine.width(it["s"],it["size"],it["weight"])
            left = it["x"] - (width/2 if it["anchor"]=="middle" else 0)
            boxes.append(dict(id=it["id"],size=it["size"],box=[left,it["y"]-it["size"],left+width,it["y"]]))
    qa = lay.geometry_qa({"nodes":boxes,"edges":[],"bands":[]},(w,h),0)
    qa.update(node_count=count+1,edge_count=count)
    return dict(kind="figure",canvas=dict(w=w,h=h,dpi=profile["canvas"]["dpi"],bg="#FFFFFF"),units="pt",
                items=items,provenance={i["id"]:i["cim"] for i in items if i.get("cim")},
                panels=[dict(id="P0",label="",qa=qa,fits=not fit["overflow"] and h>=120 and w>=210,overflow={})],
                legend=[dict(kind=e["kind"],label=s,color=light if i==0 else accent)
                        for i,(e,s) in enumerate(zip(cim["entities"],labels))],
                meta=dict(profile="p1",title=title,proportional_spacing=scaled))


# ---------------------------------------------------------------- figure
def build_figure(cim: dict, profile: dict, engine: TextEngine, constraints: dict,
                 materials: dict, title: str) -> dict:
    primary = _figure_pass(cim,profile,engine,constraints,materials,title)
    if profile.get("id")!="p3" or profile["layout"].get("grammar")!="lanes":
        return primary
    def defects(scene):
        return sum(int(not p["fits"]) + sum(len(p["qa"][key]) for key in
                   ("overlaps","offcanvas","text_overflow","outside_band")) for p in scene["panels"])
    if (not defects(primary) or not 3<=len(cim["entities"])<=12
            or any(e.get("zone")!="unspecified" for e in cim["entities"])
            or cim.get("numerics") or constraints.get("panels")):
        return primary
    # Retry only a failed layout. Keep the requested physical size and font floor.
    floor = float(profile["type"]["min_pt"])
    compact = dict(profile, layout=dict(profile["layout"],compact=True,
                   node_pad_x=4,node_pad_y=2,gap_y=11,gap_x=16),
                   type=dict(profile["type"],note=max(floor,7),entity=max(floor,8.5),
                             title=max(floor,10)))
    alt = _figure_pass(cim,compact,engine,constraints,materials,title)
    if not defects(alt) and all(p["qa"]["edge_crossings"]==0 for p in alt["panels"]):
        alt["meta"]["compact_layout"]=True
        return alt
    # Recover space from default margins only after both full-size layouts fail.
    # Do not change the canvas, font floor, port spacing or validation thresholds.
    if (not any("margin" in str(k).casefold() or "边距" in str(k) for k in constraints)
            and profile["canvas"].get("margin_mm",5)>2):
        inset=dict(compact,canvas=dict(profile["canvas"],margin_mm=2.0))
        alt=_figure_pass(cim,inset,engine,constraints,materials,title)
        if not defects(alt) and all(p["qa"]["edge_crossings"]==0 for p in alt["panels"]):
            alt["meta"].update(compact_layout=True,margin_mm=2.0)
            return alt
    return primary


def _figure_pass(cim,profile,engine,constraints,materials,title):
    if profile["layout"].get("grammar") == "axes":
        from . import chart
        return chart.build(cim, profile, engine)
    cv = profile["canvas"]
    canvas_mm = constraints.get("canvas_mm") or [cv["w_mm"], cv["h_mm"]]
    if (not isinstance(canvas_mm, (list, tuple)) or len(canvas_mm) != 2
            or not all(isinstance(v, (float, int)) and math.isfinite(v) and v > 0 for v in canvas_mm)):
        raise InputIssue("constraint_conflict", "画布尺寸需要两个正数，单位为毫米。")
    if profile["layout"].get("grammar") == "sequence" and not any(constraints.get(k) for k in ("canvas_mm","canvas_px")):
        loops = sum(bool(r.get("feedback")) for r in cim["relations"])
        if loops:
            canvas_mm = [canvas_mm[0], max(canvas_mm[1], 58 + 16*loops)]
    w, h = map(mm2pt, canvas_mm)
    if profile.get("id") == "p1" and cim.get("meta", {}).get("producer") == "optical_path":
        return _optical_scene(cim, profile, engine, title, w, h)
    if profile["id"]=="p3" and cim.get("meta",{}).get("producer")=="extract_rules":
        cim = dict(cim, entities=[dict(e,label=e["label"]+" ("+", ".join(e["aliases"])+")")
                                  if e.get("alias_sources") else e for e in cim["entities"]])
    margin = mm2pt(cv.get("margin_mm", 5))
    vertical_margin = margin
    if "margin_mm" in constraints:
        # Frames and strokes protrude from the column alignment. Keep
        # their ink inside the requested margins including pixel rounding.
        margin += 1.0 + 72.0 / cv["dpi"]
    typ = profile["type"]
    zh = profile.get("id")=="p3" and profile.get("chinese_key")
    if zh:
        kinds={"entity":"节点","protein":"蛋白质","gene":"基因","complex":"复合物","molecule":"分子","factor":"因子","kinase":"激酶","phosphatase":"磷酸酶","receptor":"受体","transcription factor":"转录因子"}
        profile={**profile,"layout":{**profile["layout"],"kind_labels":{**kinds,**profile["layout"].get("kind_labels",{})}}}
        if cim.get("meta",{}).get("producer")=="extract_rules":
            zone_names={"Nucleus":"细胞核","Cytosol":"细胞质基质","Cytoplasm":"细胞质","Membrane":"细胞膜",
                        "Chloroplast":"叶绿体","Mitochondrion":"线粒体","Unspecified":"未注明","Extracellular":"细胞外"}
            cim={**cim,"zones":[{**z,"label":zone_names.get(z.get("label"),z.get("label",z["id"]))} for z in cim.get("zones",[])]}
    lay_cfg = profile["layout"]
    colors = {k: v for k, v in _kind_colors(cim, profile).items()}
    colors.update({e["kind"]:e["encoding_color"] for e in cim.get("entities",[]) if e.get("encoding_color")})

    items, provenance = [], {}
    if cim.get("meta", {}).get("missing_predecessors") and not cim["entities"]:
        items.append(_text_item("missing_acts", w / 2, h / 2,
                                "Question, method and result need source records.",
                                typ["note"], anchor="middle", layer="note"))

    # ---- title
    cursor_y = vertical_margin
    if lay_cfg.get("title", True) and title:
        # The PDF and SVG exporters may synthesize bold with a wider font.
        title_width = (w - 2 * margin) * (.82 if profile["id"] == "p3" else 1)
        plan = engine.fit(title, float(typ["title"]), title_width, 40,
                          min_pt=float(typ["min_pt"]), weight="bold", max_lines=2)
        for i, line in enumerate(plan["lines"]):
            y = cursor_y + engine.ascent(plan["size"]) + i * engine.line_height(plan["size"])
            items.append(_text_item("t_title_%d" % i, margin, y, line, plan["size"],
                                    fill=INK, weight="bold", layer="title"))
        cursor_y += plan["height"] + 4

    conditions = []
    if lay_cfg.get("grammar") == "three_act":
        from .sequence import abstract_note_supported, visible_abstract_quantities, comparison_issues
        reasons = {"conflicting_readings":"Conflicting readings", "comparison_tied": "Equal readings at the extreme",
                   "comparison_context_mismatch": "Comparison blocked by condition or time mismatch",
                   "comparison_wrong_arm": "Comparison blocked by wrong group",
                   "comparison_contradicts_readings": "Comparison conflicts with readings"}
        conflicts = {issue["item"]: reasons.get(issue["reason"], "Comparison needs review")
                     for issue in comparison_issues(cim, materials)}
        if conflicts:
            cim = {**cim, "entities": [dict(e, label=conflicts[e["id"]]) if e["id"] in conflicts
                                       else e for e in cim["entities"]]}
        verified = [n for n in cim.get("abstract_notes", []) if abstract_note_supported(n, cim, materials)]
        cim = {**cim, "abstract_notes": verified, "numerics": visible_abstract_quantities(cim, materials)}
        conditions = [n for n in verified if n["kind"] == "condition"]
    if conditions:
        size = max(6.0, float(typ["note"]))
        leading = engine.line_height(size)
        baseline = cursor_y + engine.ascent(size)
        items.append(_text_item("conditions_heading", margin, baseline, "Shared conditions", size,
                                fill=MUTED, weight="bold", layer="note"))
        x = margin + engine.width("Shared conditions", size, "bold") + 8
        for i, note in enumerate(conditions):
            # Each phrase has an independent provenance pointer; wrap whole
            # phrases to the next row before splitting an unusually long label.
            plan = engine.fit(note["label"], size, w - 2 * margin, h, min_pt=size)
            if x > margin and (len(plan["lines"]) > 1 or x + plan["width"] > w - margin):
                x, baseline = margin, baseline + leading
            for j, line in enumerate(plan["lines"]):
                if j:
                    x, baseline = margin, baseline + leading
                items.append(_text_item(f"condition_{i}_{j}", x, baseline, line, size,
                                        cim=note["id"], layer="note"))
            x += engine.width(plan["lines"][-1], size) + 8
        cursor_y = baseline + leading

    panels = split_panels(cim, materials, constraints, profile) if lay_cfg.get("auto_panels", True) \
        else [{"id": "P0", "label": "", "entities": cim["entities"], "relations": cim["relations"]}]
    if len(panels) == 1 and not panels[0]["label"]:
        panels[0]["label"] = (str(constraints.get("panel_label") or "") if profile.get("id")=="p3"
                               else lay_cfg.get("panel_label", ""))
    # nothing in the model may be silently dropped: entities without any relation
    # still get drawn (in the first panel) instead of disappearing from the figure
    drawn = {e["id"] for p in panels for e in p["entities"]}
    orphans = [e for e in cim["entities"] if e["id"] not in drawn]
    if orphans and panels:
        panels[0]["entities"] = list(panels[0]["entities"]) + orphans

    # ---- footer / legend reservations
    legend_kinds = []
    for p in panels:
        for e in p["entities"]:
            if e.get("kind") not in legend_kinds:
                legend_kinds.append(e.get("kind"))
    order = lay_cfg.get("kind_order", [])
    legend_kinds.sort(key=lambda k: (order.index(k) if k in order else 99, str(k)))
    legend_h = 16.0 if (lay_cfg.get("legend", True) and legend_kinds and not conditions) else 0.0
    if lay_cfg.get("grammar") == "three_act" and any(n["kind"]=="row_condition" for n in cim.get("abstract_notes", [])):
        legend_h = 0.0  # each card already names its act and condition
    tier_legend = any(r.get("confidence") in ("verified", "inferred") for r in cim["relations"])
    if tier_legend and legend_h:
        legend_h += 12
    foot_h = 11.0 if lay_cfg.get("footnote", True) else 0.0
    graph_key = []
    if profile["id"] == "p3" and legend_h and tier_legend:
        graph_key, legend_h = _graph_key(legend_kinds, colors, profile, cim["relations"],
                                         engine, margin, w, h-vertical_margin, zh)
        foot_h = 0.
    bottom_reserved = legend_h + foot_h + 2

    panels_area = (margin - 2, cursor_y + 2, w - margin + 2, h - vertical_margin - bottom_reserved)
    if profile.get("id") == "p1":
        panels_area = (*panels_area[:3], panels_area[3]-5)
    grammar = lay_cfg.get("grammar", "lanes")
    layout_fn = lay.layout_grid if grammar == "grid" else lay.layout_lanes
    if grammar in ("sequence", "three_act"):
        from .sequence import arrange
        layout_fn = arrange
    # one rank map for the whole model, so a node keeps its column across panels
    global_rank = lay.assign_ranks(cim["entities"], cim["relations"])
    def place(groups):
        gap = 6.0 if len(groups) > 1 else 0.0
        left, top, right, bottom = panels_area
        if grammar == "three_act" and not any(g.get("label") for g in groups):
            left -= 12  # no panel letter gutter on a single abstract
        if profile.get("id") == "p3" and not any(g.get("label") for g in groups):
            left -= 8
            right -= 4
        probe = (left + 12, top, right, top + 600)
        needs = []
        for group in groups:
            rep = layout_fn(group["entities"], group["relations"], probe, engine, profile, cim,
                            rank_override=global_rank)
            needs.append(max(22.0, float(rep.get("needed_height") or 44.0)))
        avail = bottom - top - gap * (len(groups) - 1)
        total = sum(needs)
        plans = []
        floor = min(1.0, typ["min_pt"] / typ["entity"])
        scales = [s for s in (1.0, 0.94, 0.88, 0.82, 0.76, 0.70) if s > floor] + [floor]
        for group, need in zip(groups, needs):
            height = avail if len(groups) == 1 else min(need, avail * need / total)
            if profile.get("id") == "p1":
                height = avail * need / total
            rect = (left + 12, top, right, top + height)
            for scale in scales:
                rep = layout_fn(group["entities"], group["relations"], rect, engine, profile, cim,
                                size_scale=scale, rank_override=global_rank)
                fits = (max(rep["overflow"].get(k, 0) for k in ("height", "width")) <= 0.01
                        and not any(nd["overflow"] for nd in rep["nodes"]))
                if fits:
                    break
            plans.append((group, top, rep, fits))
            top += height + gap
        return plans

    plans = place(panels)
    split_rule = None
    if grammar == "lanes" and len(panels) == 1 and not plans[0][3] and len(cim["entities"]) > 1:
        ordered = sorted(cim["entities"], key=lambda e: e.get("doc_order", 0))
        cut = (len(ordered) + 1) // 2
        halves = []
        for label, members in zip(("A", "B"), (ordered[:cut], ordered[cut:])):
            ids = {e["id"] for e in members}
            rels = [r for r in cim["relations"] if r["src"] in ids]
            ids.update(r["dst"] for r in rels)
            halves.append({"id": "P" + label, "label": label, "relations": rels,
                           "entities": [e for e in ordered if e["id"] in ids]})
        plans = place(halves)
        split_rule = "Halves in first-mention order. Each edge follows its source, repeating its target if needed."

    panel_reports = []
    all_nodes, all_edges = [], []
    for p, y, rep, fits in plans:
        if profile.get("id")=="p3" and rep["bands"]:
            # Align the panel identifier to its first band, including centered panels.
            y = rep["bands"][0]["y"]
        if p.get("label"):
            items.append(_text_item("panel_%s" % p["label"], panels_area[0] + 1,
                                    y + float(typ["panel"]), p["label"],
                                    float(typ["panel"]), fill=INK, weight="bold", layer="panel"))
        for band in rep["bands"]:
            items.append(_rect_item("bg_%s_%s" % (p["id"], band["zone"]),
                                    band["x"], band["y"], band["w"], band["h"],
                                    fill=ZONE_FILL, stroke=ZONE_STROKE,
                                    sw=float(profile["stroke"]["zone"]), r=2.0,
                                    dash=[2, 2], layer="zone"))
            if band.get("label"):
                label_x = band["x"] + 3
                if profile.get("id") == "p1":
                    width = engine.width(band["label"], float(typ["zone_label"]))
                    tracks = [seg for edge in rep["edges"] for seg in lay._segments(edge)]
                    for pos in range(0, int(band["w"]-width-6), 4):
                        left = band["x"]+3+pos
                        box = (left,band["y"],left+width,band["y"]+float(typ["zone_label"])+2)
                        if not any(lay._through_box(s,box,2) for s in tracks+[n["box"] for n in rep["nodes"]]):
                            label_x = left
                            band["label_x"] = left
                            break
                items.append(_text_item("zl_%s_%s" % (p["id"], band["zone"]),
                                        label_x, band["y"] + float(typ["zone_label"]) + 1,
                                        band["label"], float(typ["zone_label"]), fill=MUTED,
                                        layer="zone"))
        for outline in rep.get("outlines", []):
            parent = outline["parent"]
            x0, y0, x1, y1 = outline["box"]
            items.append(_rect_item("group_"+p["id"]+"_"+parent,x0,y0,x1-x0,y1-y0,
                                    fill=None,stroke="#809EAC",sw=.62,r=2,cim=parent,layer="zone"))
        if profile.get("id") == "p1":
            for edge in rep["edges"]:
                if edge.get("type") == "flows_to" and not edge.get("label"):
                    edge["label"] = "delivery"
            _schematic_edge_labels(rep, engine, float(typ["note"]))
        for ed in rep["edges"]:
            items.extend(_edge_items(ed, profile, rep["nodes"]))
            provenance[ed["id"]] = ed["cim"]
        if grammar == "three_act":
            methods = [n for n in rep["nodes"] if n["kind"] == "method" and "heading" not in n]
            if methods:
                first = min(methods,key=lambda n:n["y"])
                items.append(_text_item("method_heading", first["x"]+first["w"]/2, first["y"]-3,
                                        "B  Method", 6, fill=colors["method"], weight="bold",
                                        anchor="middle", layer="node_label"))
        for nd in rep["nodes"]:
            color = colors.get(nd["kind"], "#888888")
            items.append(_rect_item(nd["id"], nd["box"][0], nd["box"][1],
                                    nd["w"], nd["h"], fill=tint(color, 0.16),
                                    stroke=color, sw=float(profile["stroke"]["box"]),
                                    r=2.5, cim=nd["cim"], layer="node"))
            provenance[nd["id"]] = nd["cim"]
            lines = nd["lines"]
            lh = engine.line_height(nd["size"], float(typ.get("leading", 1.25)))
            block_h = lh * len(lines)
            top = nd["box"][1] + (nd["h"] - block_h) / 2
            if "heading" in nd:
                items.append(_text_item(nd["id"] + "_heading", nd["x"] + nd["w"] / 2,
                                        nd["y"] + 12, nd["heading"], typ["note"], fill=color,
                                        weight="bold", anchor="middle", cim=nd["cim"],
                                        layer="node_label"))
                top += 7
            top -= sum(s["height"] for s in nd.get("measurements", [])) / 2
            device = profile.get("id")=="p4" and "heading" in nd
            strong = device and all(engine.width(t,nd["size"])*1.16 < nd["w"]-10 for t in lines)
            for i, line in enumerate(lines):
                base = top + engine.ascent(nd["size"]) * 0.98 + i * lh
                items.append(_text_item("%s_t%d" % (nd["id"], i),
                                        nd["box"][0] + nd["w"] / 2 + nd.get("label_offset", 0), base, line, nd["size"],
                                        fill=INK, anchor="middle", weight="bold" if strong else "regular", family="cjk",
                                        cim=nd["cim"], layer="node_label"))
            measurement_y = top + block_h
            for i, measure in enumerate(nd.get("measurements", [])):
                measurement_y += measure["height"]
                detail_color = ("#42596A" if device and
                                measure["s"].startswith(("Phase ","ID ","R")) else INK)
                items.append(_text_item(f"{nd['id']}_q{i}", nd["x"] + nd["w"] / 2 + measure.get("x_offset",0),
                                        base if measure.get("beside_label") else measurement_y - 1,
                                        measure["s"], measure["size"],
                                        fill=detail_color, anchor="middle", cim=measure["id"], layer="node_label"))
        panel_reports.append({"id": p["id"], "label": p.get("label"),
                              "qa": lay.geometry_qa(rep, (w, h), margin),
                              "nodes": rep["nodes"], "edges": rep["edges"],
                              "overflow": rep["overflow"]})
        panel_reports[-1]["fits"] = fits
        all_nodes.extend(rep["nodes"])
        all_edges.extend(rep["edges"])


    # ---- legend (horizontal, bottom)
    if graph_key:
        items.extend(graph_key)
    elif legend_h:
        items.extend(_legend_items(legend_kinds, colors, profile, margin,
                                   h - margin - foot_h - legend_h + 2, w - 2 * margin, engine))
        if tier_legend:
            y = h - margin - foot_h - 3
            size = float(typ["note"])
            verified_key="原文有据" if zh else "In source"
            items.extend([_line_item("lg_solid", margin, y-2, margin+13, y-2, layer="legend"),
                          _text_item("lg_verified", margin+16, y, verified_key, size, layer="legend")])
            x = margin + 24 + engine.width(verified_key, size)
            if any(r.get("confidence") == "inferred" for r in cim["relations"]):
                inferred_label = ("Undetermined relationship" if profile["id"] in ("p1","p3") else
                                  "Inferred from co-occurrence (unconfirmed)")
                if zh: inferred_label = "关系未定 ?"
                items.extend([_line_item("lg_dash", x, y-2, x+13, y-2, dash=[3, 2], layer="legend"),
                              _text_item("lg_inferred", x+16, y, inferred_label,
                                         size, layer="legend")])
    if foot_h:
        foot = lay_cfg.get("caption") or _footnote(cim, profile, materials)
        if profile["id"] == "p3":
            types = {r["type"] for r in cim["relations"]}
            keys = [("activates","Arrow = activation"), ("inhibits","T-bar = inhibition"),
                    ("degrades","T-bar = degradation"), ("binds","Dot = binding"),
                    ("modifies","Open arrow = modification"), ("translocates","Dashed arrow = transport"),
                    ("secretes","Arrow = secretion"), ("interacts","Line = interaction"), ("unknown","Dashed ? = undetermined")]
            drawn={kind for kind,_ in keys if any(o.get("id")=="lg_"+kind+"_key" for o in items)}
            if any(o.get("id")=="lg_inferred" for o in items):
                drawn.add("unknown")
            if zh:
                keys=[("activates","箭头表示激活"),("inhibits","横杠表示抑制"),("degrades","横杠表示降解"),
                      ("binds","圆点表示结合"),("modifies","空心箭头表示修饰"),("translocates","虚线箭头表示转运"),
                      ("secretes","箭头表示分泌"),("interacts","直线表示相互作用"),("unknown","虚线问号表示未定")]
            types=types-drawn
            foot = "     ".join(text for kind,text in keys if kind in types)
            if engine.width(foot,typ["note"]) > w-2*margin:
                foot = "   ".join(text.replace(" = ", " ") for kind,text in keys if kind in types)
        if grammar=="sequence":
            used={edge["type"] for edge in cim["relations"]}
            foot="     ".join(s for k,s in [("flows_to","Solid arrow = material flow"),("signal","Dashed open arrow = signal")] if k in used)
        if tier_legend and not lay_cfg.get("caption"):
            foot = "Solid = verified. Dashed ? = inferred from co-occurrence without an assertion in the source."
        if profile["id"] == "p1" and not lay_cfg.get("caption"):
            types = {r["type"] for r in cim["relations"]}
            unknown_key = "Dashed ? = undetermined"
            if any(r.get("direction") == "hypothesis" for r in cim["relations"]):
                unknown_key = "Dashed open arrow + ? = hypothetical direction (unverified)"
                if any(r.get("direction") == "undetermined" for r in cim["relations"]):
                    unknown_key += "     Dashed line + ? = direction unknown"
            keys = [("contains","Outlined group = contained modules"), ("precedes","Arrow = sequence"),
                    ("flows_to","Delivery = transfer"),
                    ("activates","Arrow = activation"), ("inhibits","T-bar = inhibition"),
                    ("degrades","T-bar = degradation"), ("binds","Dot = binding"),
                    ("modifies","Open arrow = modification"), ("translocates","Dashed arrow = transport"),
                    ("unknown",unknown_key)]
            foot = "     ".join(label for kind, label in keys if kind in types) or "Solid = verified."
        note_size = float(typ["note"])
        if profile["id"] == "p3":
            note_size *= min(1,(w-2*margin)/max(1, engine.width(foot,note_size)))
        if foot or profile["id"]!="p3":
            items.append(_text_item("footnote", margin, h - margin - 1.5, foot,
                                    note_size, fill=MUTED, layer="footnote"))

    scene = {
        "kind": "figure",
        "canvas": {"w": round(w, 2), "h": round(h, 2), "dpi": int(cv.get("dpi", 600)),
                   "bg": cv.get("bg", "#FFFFFF")},
        "units": "pt",
        "items": items,
        "provenance": {**provenance, **{i["id"]: i["cim"] for i in items if i.get("cim")}},
        "panels": [{"id": p["id"], "label": p["label"], "qa": p["qa"],
                    "overflow": p["overflow"], "fits": p["fits"]} for p in panel_reports],
        "legend": [{"kind": k, "color": colors.get(k),
                    "label": lay_cfg.get("kind_labels", {}).get(k, k.replace("_", " "))}
                   for k in legend_kinds],
        "meta": {"profile": profile.get("id"), "title": title,
                 "font_stack": engine.fontset.get("cjk_family"),
                 "sizes": typ, "colors": colors},
    }
    if split_rule:
        scene["meta"]["split_rule"] = split_rule
    if profile.get("id") == "p1":
        scene["meta"]["required_readings"] = {
            n["id"]: n["display_text"] for n in cim.get("numerics", []) if n.get("display_text")}
    if lay_cfg.get("fit_canvas"):
        scene = crop_scene(scene, pad=float(lay_cfg.get("crop_pad", 6)))
    return scene


def crop_scene(scene: dict, pad: float = 6.0) -> dict:
    """Trim the canvas to the drawn content (used by embedded strips, where an
    empty half-canvas would scale the figure down to nothing)."""
    xs, ys = [], []
    for item in scene["items"]:
        if item["t"] in ("rect", "text"):
            x, y = item["x"], item["y"]
            xs += [x, x + (item.get("w") or 0)]
            ys += [y - (item.get("size") or 0), y + (item.get("h") or item.get("size") or 0)]
        elif item["t"] == "line":
            xs += [item["x1"], item["x2"]]
            ys += [item["y1"], item["y2"]]
        elif item["t"] == "poly":
            xs += [p[0] for p in item["pts"]]
            ys += [p[1] for p in item["pts"]]
        elif item["t"] == "ellipse":
            xs += [item["cx"] - item["rx"], item["cx"] + item["rx"]]
            ys += [item["cy"] - item["ry"], item["cy"] + item["ry"]]
    if not xs:
        return scene
    minx, miny, maxx, maxy = min(xs), min(ys), max(xs), max(ys)
    dx, dy = -minx + pad, -miny + pad
    for item in scene["items"]:
        if item["t"] in ("rect", "text"):
            item["x"] = round(item["x"] + dx, 2)
            item["y"] = round(item["y"] + dy, 2)
        elif item["t"] == "line":
            item["x1"] = round(item["x1"] + dx, 2)
            item["x2"] = round(item["x2"] + dx, 2)
            item["y1"] = round(item["y1"] + dy, 2)
            item["y2"] = round(item["y2"] + dy, 2)
        elif item["t"] == "poly":
            item["pts"] = [[round(x + dx, 2), round(y + dy, 2)] for x, y in item["pts"]]
        elif item["t"] == "ellipse":
            item["cx"] = round(item["cx"] + dx, 2)
            item["cy"] = round(item["cy"] + dy, 2)
    scene["canvas"] = {"w": round(maxx - minx + 2 * pad, 2),
                       "h": round(maxy - miny + 2 * pad, 2),
                       "dpi": scene["canvas"]["dpi"], "bg": scene["canvas"]["bg"]}
    return scene


def _kind_colors(cim: dict, profile: dict) -> dict:
    palette = profile.get("palette") or ["#4C78A8"]
    kinds = []
    for e in cim.get("entities", []):
        if e.get("kind") not in kinds:
            kinds.append(e.get("kind"))
    order = profile.get("layout", {}).get("kind_order", [])
    kinds.sort(key=lambda k: (order.index(k) if k in order else 99, str(k)))
    return {k: palette[i % len(palette)] for i, k in enumerate(kinds)}


def _graph_key(kinds, colors, profile, relations, engine, margin, w, bottom, zh):
    """Measure the key before placing panels. Use the same glyphs as the drawing."""
    width = w - 2 * margin
    size = float(profile["type"]["note"])
    leading = max(14., size + 6)
    sample = 14 if w <= 170 else 16 if w <= 240 else 19
    gap = 6 if w <= 170 else 10
    if w <= 170:
        size = max(float(profile["type"]["min_pt"]),size-.5)
    labels = profile["layout"].get("kind_labels", {})
    blocks = [(k, labels.get(k, str(k).replace("_", " ")), "box") for k in kinds]
    lines = []
    used = {r["type"] for r in relations if r.get("confidence") == "verified"}
    if used:
        lines.append(("verified", "原文有据" if zh else "In source", "solid"))
    if any(r.get("confidence") == "inferred" for r in relations):
        lines.append(("inferred", "关系未定 ?" if zh else "Undetermined relationship", "dash"))
    for key, cn, en in (("activates","激活","Activation"),("inhibits","抑制","Inhibition"),
                        ("binds","结合","Binding"),("modifies","修饰","Modification"),
                        ("interacts","相互作用","Interaction"),("degrades","降解","Degradation"),
                        ("translocates","转运","Transport"),("secretes","分泌","Secretion")):
        if key in used:
            lines.append((key, cn if zh else en, lay.ARROW[key]))
    rows = []
    if profile["layout"].get("compact"):
        # Mix swatches and arrows by actual glyph width in short banners.
        sample, gap, leading = 14, 7, 13
        size = float(profile["type"]["note"])
        cells, x = [], margin
        for key,label,shape in blocks+lines:
            inset = 10 if shape=="box" else sample+4
            plan = engine.fit(label,size,max(1,width-inset-2),100,min_pt=size)
            need = inset + plan["width"]*1.03 + 1
            if cells and x+need>margin+width:
                rows.append((cells,max(len(c[1]) for c in cells)))
                cells, x = [], margin
            cells.append((key,plan["lines"],shape,x,inset))
            x += need+gap
        if cells:
            rows.append((cells,max(len(c[1]) for c in cells)))
    for entries in (() if rows else (blocks,lines)):
        if not entries:
            continue
        inset = 10 if entries is blocks else sample + 4
        # Pick the densest grid whose measured column widths fit, including CJK.
        widths = [inset + engine.width(label, size) * 1.02 + .5 for _, label, _ in entries]
        for cols in range(len(entries),0,-1):
            colwidth = [max(widths[j::cols]) for j in range(cols)]
            if sum(colwidth) + gap*(cols-1) <= width:
                break
        for i in range(0,len(entries),cols):
            cells = []
            for j,(key,label,shape) in enumerate(entries[i:i+cols]):
                x = margin + sum(colwidth[:j]) + gap*j
                plan = engine.fit(label, size, max(1,width-inset-1), 100, min_pt=size)
                cells.append((key, plan["lines"], shape, x, inset))
            rows.append((cells, max(len(c[1]) for c in cells)))
    height = sum(n*leading for _,n in rows) + 3
    y = bottom - height + leading - 3
    items = []
    for cells,n in rows:
        for key, text, shape, x, inset in cells:
            if shape == "box":
                color = colors.get(key, "#888888")
                items.append(_rect_item("lg_"+key,x,y-6,6,6,fill=tint(color,.16),stroke=color,
                                        sw=float(profile["stroke"]["hair"]),r=1.2,layer="legend"))
                name = "lgl_"+key
            elif shape in ("solid","dash"):
                items.append(_line_item("lg_"+shape,x,y-2.5,x+sample,y-2.5,
                             sw=float(profile["stroke"]["flow"]),dash=[3,2] if shape=="dash" else None,layer="legend"))
                name = "lg_"+key
            else:
                glyph = _edge_items(dict(id="lg_"+key,cim=None,head=shape,dash=lay.DASH.get(key),
                                    pts=[[x,y-2.5],[x+sample,y-2.5]]),profile)
                for item in glyph:
                    item["layer"]="legend"
                    item["id"]+="_sample"
                items.extend(glyph)
                name="lg_"+key+"_key"
            for j,line in enumerate(text):
                items.append(_text_item(name if not j else name+"_"+str(j),x+inset,y+j*leading,
                                        line,size,layer="legend"))
        y += n*leading
    return items, height


def _legend_items(kinds: list, colors: dict, profile: dict, x: float, y: float,
                  width: float, engine: TextEngine) -> list:
    size = float(profile["type"]["note"])
    items, cursor = [], x
    sw = 6.0
    for kind in kinds:
        label = profile.get("layout", {}).get("kind_labels", {}).get(kind, str(kind).replace("_", " "))
        need = sw + 3 + engine.width(label, size) + 12
        if cursor + need > x + width and cursor > x:
            cursor = x
            y += size + 4
        color = colors.get(kind, "#888888")
        items.append(_rect_item("lg_%s" % kind, cursor, y - sw + 1, sw, sw,
                                fill=tint(color, 0.16), stroke=color,
                                sw=float(profile["stroke"]["hair"]), r=1.2, layer="legend"))
        items.append(_text_item("lgl_%s" % kind, cursor + sw + 3, y, label, size,
                                fill=INK, layer="legend"))
        cursor += need
    return items


def _footnote(cim: dict, profile: dict, materials: dict) -> str:
    n_rel = len(cim.get("relations", []))
    n_ent = len(cim.get("entities", []))
    src = ", ".join(s["path"] for s in materials.get("sources", [])[:2]) or "no source"
    return ("Arrows: activation.  T-bar: inhibition / degradation.  Dashed: link not determined "
            "in source.  %d entities, %d relations; every element is anchored to %s."
            % (n_ent, n_rel, src))


# ------------------------------------------------------------------- edges
def _schematic_edge_labels(rep, engine, size):
    """Prefer the longest clear horizontal segment, then try beside vertical segments."""
    occupied = [node["box"] for node in rep["nodes"]]
    for band in rep["bands"]:
        if band.get("label"):
            x = band.get("label_x",band["x"]+3)
            occupied.append((x, band["y"], x+engine.width(band["label"],size), band["y"]+size+3))
    tracks = [seg for edge in rep["edges"] for seg in lay._segments(edge)]
    left, top, right, bottom = rep["area"]
    for edge in rep["edges"]:
        if not edge.get("label"):
            continue
        half = engine.width(edge["label"], size)/2
        segments = sorted(lay._segments(edge), key=lambda s: (s[1]!=s[3], -abs(s[0]-s[2])-abs(s[1]-s[3])))
        for x,y,u,v in segments:
            for side in (-1,1):
                for fraction in (.5,.33,.67,.25,.75):
                    cx = x+(u-x)*fraction + (side*(half+3) if x==u else 0)
                    cy = y+(v-y)*fraction + (side*(size/2+3) if y==v else 0)
                    box = (cx-half-1,cy-size/2-1,cx+half+1,cy+size/2+1)
                    if (box[0] < left or box[1] < top or box[2] > right or box[3] > bottom
                            or any(lay._through_box(s,box,1) for s in tracks)
                            or any(lay._through_box(b,box,1) for b in occupied)):
                        continue
                    edge["label_baseline"] = [cx,cy+size*.35]
                    occupied.append(box)
                    break
                if "label_baseline" in edge:
                    break
            if "label_baseline" in edge:
                break


def _edge_items(ed: dict, profile: dict, nodes=()) -> list:
    sw = float(profile["stroke"]["flow"])
    pts = ed["pts"]
    out = []
    # shrink the last segment so the head sits on the target border
    head = ed["head"]
    tip = pts[-1]
    prev = pts[-2]
    dx, dy = tip[0] - prev[0], tip[1] - prev[1]
    length = (dx * dx + dy * dy) ** 0.5 or 1.0
    ux, uy = dx / length, dy / length
    bar_gap = profile["layout"].get("bar_gap", 2.5 if profile.get("id")=="p1" else 0) if head == "bar" else 0
    if head == "dot" and profile.get("id") in ("p1","p3"):
        # The shaft ends at the centre of a fully visible dot.
        bar_gap = 2.9 if profile.get("id")=="p3" else 2
    if profile.get("id")=="p3" and bar_gap:
        bar_gap = min(max(5.6 if head=="bar" else 4.5,bar_gap),length*.48)
    if bar_gap:
        tip = [tip[0] - ux * bar_gap, tip[1] - uy * bar_gap]
    size = 6.1 if profile.get("id")=="p3" and head=="arrow" and length>=12 else 4.6
    base = [tip[0] - ux * size, tip[1] - uy * size]
    draw_pts = [list(p) for p in pts[:-1]] + [tip if bar_gap or head in ("open","none") else base]
    out.append(_poly_item(ed["id"], draw_pts, stroke=EDGE, sw=sw, closed=False,
                          dash=ed.get("dash"), cim=ed["cim"], layer="edge"))
    if head == "arrow":
        half = size * 0.42
        out.append(_poly_item(ed["id"] + "_head",
                              [tip, [base[0] - uy * half, base[1] + ux * half],
                               [base[0] + uy * half, base[1] - ux * half]],
                              fill=EDGE, stroke=None, sw=0, closed=True,
                              cim=ed["cim"], layer="edge_head"))
    elif head == "bar":
        half = 5.25 if profile.get("id")=="p3" and length>=7 else 3.4
        out.append(_line_item(ed["id"] + "_bar", tip[0] - uy * half, tip[1] + ux * half,
                              tip[0] + uy * half, tip[1] - ux * half, stroke=EDGE,
                              sw=sw + (0.65 if profile.get("id")=="p3" else 0.35), cim=ed["cim"], layer="edge_head"))
    elif head == "dot":
        radius = 2.15 if profile.get("id")=="p3" else 1.5
        out.append({"t": "ellipse", "id": ed["id"] + "_dot", "cx": round(tip[0], 2),
                    "cy": round(tip[1], 2), "rx": radius, "ry": radius, "fill": EDGE,
                    "stroke": None, "sw": 0, "cim": ed["cim"], "layer": "edge_head"})
    elif head == "open":
        half = size * 0.5
        out.append(_line_item(ed["id"] + "_o1", tip[0], tip[1],
                              base[0] - uy * half, base[1] + ux * half,
                              stroke=EDGE, sw=sw, cim=ed["cim"], layer="edge_head"))
        out.append(_line_item(ed["id"] + "_o2", tip[0], tip[1],
                              base[0] + uy * half, base[1] - ux * half,
                              stroke=EDGE, sw=sw, cim=ed["cim"], layer="edge_head"))
    if ed.get("wire"):
        key,x,y=ed["wire"]
        w = 6 + 5*len(key)
        out.append(_rect_item(ed["id"]+"_badge",x-w/2,y-5.5,w,11,
                              fill="#FFFFFF",stroke=EDGE,sw=.65,r=3,cim=key,layer="edge_label"))
        out.append(_text_item(ed["id"]+"_wire",x,y+2.7,key,8,fill=EDGE,weight="bold",
                              anchor="middle",cim=key,layer="edge_label"))
    if ed.get("label"):
        offset = profile["layout"].get("edge_label_offset", 3)
        x, y = ed["label_pos"]
        if ed["label"].startswith("under condition "):
            horizontal = [(a,b) for a,b in zip(pts,pts[1:]) if a[1]==b[1]]
            if horizontal:
                a,b = max(horizontal, key=lambda ab: abs(ab[0][0]-ab[1][0]))
                x,y = (a[0]+b[0])/2, a[1]
                offset = max(offset, 4)
                size_pt = float(profile["type"]["note"])
                half_width = len(ed["label"])*size_pt*0.30
                for fraction in (.5,.33,.67,.25,.75):
                    center = a[0]+(b[0]-a[0])*fraction
                    if min(abs(center-end[0]) for end in (a,b)) < half_width+3:
                        continue
                    if not any(n["x"]-half_width-3 < center < n["x"]+n["w"]+half_width+3
                               and n["y"]-4 < y-offset < n["y"]+n["h"]+size_pt+3 for n in nodes):
                        x = center
                        break
        if head == "open" and ed["label"] == "?":
            inset = min(9, length / 2)
            x, y = tip[0] - ux * inset + abs(uy) * 4, tip[1] - uy * inset
        if "label_baseline" in ed:
            x, baseline = ed["label_baseline"]
            y = baseline + offset
        out.append(_text_item(ed["id"] + "_lbl", x, y - offset,
                              ed["label"], max(10,float(profile["type"]["note"])) if ed["label"]=="?" else float(profile["type"]["note"]),
                              weight="bold" if ed["label"]=="?" else "regular", fill="#953D07" if ed["label"]=="?" else "#B45309",
                              anchor="middle", cim=ed["cim"] if offset else None, layer="edge_label"))
    return out


def pending_items(w, h, engine, zh, heading, quote, locator, total):
    if w < 260 or h < 135:
        return []
    clean = lambda v: " ".join(str(v or "").split())

    def fit(txt, mw, sz, wt="regular"):
        if engine.width(txt, sz, wt) <= mw:
            return txt
        lo, hi = 0, len(txt)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if engine.width(txt[:mid].rstrip() + "...", sz, wt) <= mw:
                lo = mid
            else:
                hi = mid - 1
        return (txt[:lo].rstrip() + "...") if lo else "..."

    def wrap(txt, mw, sz, limit):
        lines, rest = [], txt
        while rest and len(lines) < limit:
            if len(lines) == limit - 1 or engine.width(rest, sz, "regular") <= mw:
                lines.append(fit(rest, mw, sz))
                break
            lo, hi = 1, len(rest)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if engine.width(rest[:mid], sz, "regular") <= mw:
                    lo = mid
                else:
                    hi = mid - 1
            cut = rest.rfind(" ", 1, lo + 1)
            lo = cut if cut > lo // 2 else lo
            lines.append(rest[:lo].rstrip())
            rest = rest[lo:].lstrip()
        return lines

    compact = h < 175 or w < 340
    pad = 10.0 if compact else 14.0
    x0, y0, cw, ch = pad, pad, w - 2 * pad, h - 2 * pad
    ix, iw = x0 + 12.0, cw - 22.0
    ts, ss = (10.5, 7.8) if compact else (12.5, 8.8)
    hs, qs = (8.5, 8.0) if compact else (9.8, 9.0)
    lh, n = qs * 1.42, max(0, int(total or 0))
    title = "暂无已确认连线" if zh else "No confirmed links yet"
    warn = "以下为待核原文，非已确认事实" if zh else "Unverified source text below, not confirmed facts"
    badge_t = fit(f"待核 {n} 组" if zh else f"{n} pending", iw * 0.42 - 12.0, ss, "bold")
    head_s, quote_s, loc_s = clean(heading), clean(quote), clean(locator)
    head = (f"首条：{head_s}" if head_s else "首条待核") if zh else (f"First: {head_s}" if head_s else "First pending")
    body = quote_s or ("无原文摘录" if zh else "No excerpt text")
    loc = f"位置：{loc_s or '未标注'}" if zh else f"Locator: {loc_s or 'none'}"
    more_t = fit("完整信息见 result.json" if zh else "Full details in result.json", iw * 0.48, ss)
    ty = y0 + (15.0 if compact else 20.0)
    wy = ty + (13.0 if compact else 16.0)
    fy = y0 + ch - (8.0 if compact else 11.0)
    fdiv = fy - ss - (5.0 if compact else 7.0)
    bx_y = wy + (6.0 if compact else 9.0)
    bx_h = fdiv - bx_y - (5.0 if compact else 8.0)
    bw = engine.width(badge_t, ss, "bold") + 12.0
    bx, by, bh = ix + iw - bw, ty - ss - 1.5, ss + 6.0
    rw = engine.width(more_t, ss, "regular")
    hy, qy = bx_y + (13.0 if compact else 16.0), bx_y + (26.0 if compact else 32.0)
    q_lines = wrap(body, iw - 15.0, qs, max(1, int((bx_y + bx_h - qy - 4.0) // lh) + 1))
    return [
        _rect_item("pv_frame", x0 - 0.75, y0 - 0.75, cw + 1.5, ch + 1.5, fill="#D5DCE3", layer="shape"),
        _rect_item("pv_bg", x0, y0, cw, ch, fill="#F8FAFC", layer="shape"),
        _rect_item("pv_accent", x0, y0, 3.5, ch, fill="#B45309", layer="shape"),
        _rect_item("pv_badge_bg", bx, by, bw, bh, fill="#FEF3C7", layer="shape"),
        _rect_item("pv_box", ix, bx_y, iw, bx_h, fill="#FFFBF5", layer="shape"),
        _rect_item("pv_box_bar", ix, bx_y, 2.5, bx_h, fill="#D97706", layer="shape"),
        _rect_item("pv_div", ix, fdiv, iw, 0.75, fill="#E2E8F0", layer="shape"),
        _text_item("pv_title", ix, ty, fit(title, iw - bw - 8.0, ts, "bold"), ts, fill="#1E293B", weight="bold", layer="title"),
        _text_item("pv_badge", bx + 6.0, ty - 0.5, badge_t, ss, fill="#92400E", weight="bold", layer="text"),
        _text_item("pv_warn", ix, wy, fit(warn, iw, ss, "bold"), ss, fill="#9A3412", weight="bold", layer="text"),
        _text_item("pv_head", ix + 9.0, hy, fit(head, iw - 15.0, hs, "bold"), hs, fill="#1F2937", weight="bold", layer="text"),
        *[_text_item(f"pv_q{i}", ix + 9.0, qy + i * lh, ln, qs, fill="#334155", weight="regular", layer="text") for i, ln in enumerate(q_lines)],
        _text_item("pv_loc", ix, fy, fit(loc, iw - rw - 10.0, ss), ss, fill="#475569", weight="regular", layer="text"),
        _text_item("pv_more", ix + iw - rw, fy, more_t, ss, fill="#475569", weight="regular", layer="text"),
    ]

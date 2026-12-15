"""Grouped fold-change chart. A CIM entity is one observation, not one series."""
import math

from . import cim, layout
from .records import records
from .reliability import InputIssue
from .scene import _line_item, _rect_item, _text_item
from .util import mm2pt

UNITS = {"mean": "fold", "sd": "SD (fold)", "n": "n", "p": "P"}


def extract(materials, profile):
    model = cim.empty()
    seen = set()
    for i, (row, anchor) in enumerate(records(materials, profile["columns"], "observations"), 1):
        key = row["group"], row["series"]
        if not all(key) or key in seen:
            raise InputIssue("constraint_conflict", "观测记录的分组与系列组合必须非空且唯一。")
        seen.add(key)
        eid = f"E{i}"
        for field, unit in UNITS.items():
            if field == "p" and not row[field]:
                continue
            try:
                value = float(row[field])
            except ValueError as exc:
                raise InputIssue("constraint_conflict", f"观测字段 {field} 需要数值。") from exc
            if (not math.isfinite(value) or value < 0 or (field == "p" and value > 1)
                    or (field == "n" and (value < 1 or not value.is_integer()))):
                raise InputIssue("constraint_conflict", f"观测字段 {field} 超出允许范围。")
            model["numerics"].append({"id": f"N{i}_{field}", "value": row[field],
                                     "unit": unit, "entity": eid, "source": anchor})
        model["entities"].append({"id": eid, "label": " / ".join(key), "kind": row["series"],
                                  "zone": "main", "group": row["group"], "source": anchor})
    if not seen:
        raise InputIssue("missing_input:observations", "绘制图表需要至少一条观测记录。")
    return model


def _axis_scale(items):
    ticks = []
    for name, item in items.items():
        if name.startswith("tick_"):
            grid = items.get("grid_" + name[5:])
            if grid is None:
                return None
            ticks.append((float(item["s"]), grid["y1"]))
    if len(ticks) < 2:
        return None
    low, bottom = min(ticks)
    high, top = max(ticks)
    if high == low or top >= bottom:
        return None
    slope = (top - bottom) / (high - low)
    return bottom - low * slope, slope


def _geometry_matches(items, mark, row, scale):
    if not scale or not mark or not row:
        return False
    zero, slope = scale
    mean, sd = float(row["mean"]), float(row["sd"])
    eid = mark["cim"]
    upper, lower = zero + (mean + sd) * slope, zero + (mean - sd) * slope
    error = items.get("sd_" + eid, {})
    hi, lo = items.get("hi_" + eid, {}), items.get("lo_" + eid, {})
    checks = [(mark["y"], zero + mean * slope), (mark["y"] + mark["h"], zero),
              (error.get("y1"), upper), (error.get("y2"), lower),
              (hi.get("y1"), upper), (hi.get("y2"), upper),
              (lo.get("y1"), lower), (lo.get("y2"), lower)]
    # Scene coordinates are rounded to hundredths of a point.
    return all(actual is not None and abs(actual - expected) <= 0.025
               for actual, expected in checks)


def data_binding(scene, materials, profile):
    observations = {anchor["locator"]: (row, anchor) for row, anchor in
                    records(materials, profile["columns"], "observations")}
    items = {item["id"]: item for item in scene["items"]}
    scale = _axis_scale(items)
    categories = list(dict.fromkeys(row["series"] for row, _ in observations.values()))
    legend = {items[f"legend_{i}"]["s"]: items[f"key_{i}"]["fill"]
              for i in range(len(scene["legend"]))}
    bindings = []
    for mapping in scene["data_mapping"]:
        source = mapping.get("source") or {}
        row, anchor = observations.get(source.get("locator"), ({}, {}))
        values = {unit: row[field] for field, unit in UNITS.items() if row.get(field)}
        mark = items.get(mapping["mark"], {})
        geometry_ok = _geometry_matches(items, mark, row, scale)
        bound = bool(geometry_ok and source.get("quote") == anchor["quote"] and
                     (mapping["group"], mapping["series"]) == (row["group"], row["series"])
                     and values == mapping["values"] and mark.get("fill") == legend.get(row["series"]))
        bindings.append(dict(mapping, bound=bound, geometry_matches_source=geometry_ok))
    locators = [(m["source"] or {}).get("locator") for m in bindings]
    ok = (all(m["bound"] for m in bindings) and len(locators) == len(observations)
          and set(locators) == observations.keys() and set(categories) == legend.keys())
    return {"marks": bindings, "categories": categories, "legend": legend, "ok": ok}


def build(model, profile, engine):
    entities = model["entities"]
    groups = list(dict.fromkeys(e["group"] for e in entities))
    series = list(dict.fromkeys(e["kind"] for e in entities))
    values = {e["id"]: {} for e in entities}
    for number in model["numerics"]:
        values[number["entity"]][number["unit"]] = number["value"]
    cv, cfg = profile["canvas"], profile["layout"]
    w, h = mm2pt(cv["w_mm"]), mm2pt(cv["h_mm"])
    left, right, top, bottom = 21, w - 6, 36, h - 33
    size = profile["type"]["note"]
    items, boxes, marks = [], [], []
    palette = profile["palette"]
    colors = {s: palette[i % len(palette)] for i, s in enumerate(series)}

    def label(key, x, y, string, pt=size, anchor="start", **kwargs):
        items.append(_text_item(key, x, y, string, pt, anchor=anchor, **kwargs))
        width = engine.width(string, pt)
        x -= {"start": 0, "middle": width / 2, "end": width}[anchor]
        boxes.append({"id": key, "size": pt, "box": [x, y - pt, x + width, y + 1]})

    lows = [float(v["fold"]) - float(v["SD (fold)"]) for v in values.values()]
    highs = [float(v["fold"]) + float(v["SD (fold)"]) for v in values.values()]
    span = max(highs) - min(0, min(lows)) or 1
    power = 10 ** math.floor(math.log10(span / 4))
    tick = next(k * power for k in (1, 2, 5, 10) if k * power >= span / 4)
    first = math.floor(min(0, min(lows)) / tick)
    last = max(first + 1, math.ceil(max(highs) / tick))

    def y(value):
        return bottom - (bottom - top) * (value / tick - first) / (last - first)

    panel=cfg.get("panel_label","")
    if panel:
        label("panel_A", 5, 12, panel, pt=8)
    label("axis_title", left, 12, cfg["axis_label"] + " ± " + cfg["error_label"], pt=8)
    for i in range(first, last + 1):
        yy = y(i * tick)
        items.append(_line_item(f"grid_{i}", left, yy, right, yy,
                                stroke="#4B5960" if i == 0 else "#DCE2E4", layer="zone"))
        label(f"tick_{i}", left - 3, yy + 2, f"{i * tick:g}", anchor="end")

    group_width = (right - left) / len(groups)
    slot = group_width * 0.82 / len(series)
    for i, group in enumerate(groups):
        center = left + group_width * (i + 0.5)
        label(f"group_{i}", center, bottom + 11, group, pt=7, anchor="middle")
    for e in entities:
        eid, group, s = e["id"], e["group"], e["kind"]
        data = values[eid]
        mean, sd = float(data["fold"]), float(data["SD (fold)"])
        center = left + (groups.index(group) + 0.5) * group_width
        x = center + (series.index(s) + 0.5 - len(series) / 2) * slot
        width = slot * 0.69
        mark = _rect_item("mark_" + eid, x - width / 2, y(mean), width, y(0) - y(mean),
                          fill=colors[s], cim=eid, layer="node")
        items.append(mark)
        marks.append({"id": mark["id"], "size": size,
                      "box": [x - width / 2, y(mean), x + width / 2, y(0)]})
        upper, lower = y(mean + sd), y(mean - sd)
        items.append(_line_item("sd_" + eid, x, upper, x, lower, cim=eid, layer="node_label"))
        for name, yy in (("hi_", upper), ("lo_", lower)):
            items.append(_line_item(name + eid, x - 3, yy, x + 3, yy, cim=eid, layer="node_label"))
        label("n_" + eid, x, upper - 3, "n=" + data["n"], anchor="middle", cim=eid)
        if "P" in data:
            label("p_" + eid, x, upper - 12, "P=" + data["P"], anchor="middle", cim=eid)

    cursor = left
    for i, s in enumerate(series):
        items.append(_rect_item(f"key_{i}", cursor, h - 14, 6, 6, fill=colors[s], layer="legend"))
        label(f"legend_{i}", cursor + 9, h - 8, s, layer="legend")
        cursor += 18 + engine.width(s, size)
    qa = layout.geometry_qa({"nodes": marks + boxes, "edges": []}, (w, h), 0)
    return {"kind": "figure", "units": "pt", "canvas": {"w": w, "h": h, "dpi": cv["dpi"]},
            "items": items, "panels": [{"id": "plot", "label": panel, "qa": qa}],
            "data_mapping": [{"mark": "mark_" + e["id"], "group": e["group"],
                              "series": e["kind"], "values": values[e["id"]],
                              "source": e["source"]} for e in entities],
            "provenance": {i["id"]: i["cim"] for i in items if i.get("cim")},
            "legend": [{"kind": s, "label": s, "color": colors[s]} for s in series],
            "meta": {"profile": profile["id"], "title": cfg["axis_label"]}}

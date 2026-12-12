"""Source-ordered equipment routes and question / method / result summaries."""
from decimal import Decimal, InvalidOperation
import re

from . import cim, evidence, layout
from .records import records
from .reliability import InputIssue

ACTS = ("question", "method", "result")


def extract(materials, profile):
    model = cim.empty()
    route = profile["layout"]["grammar"] == "sequence"
    optional = None if route else {"minutes": "minutes"}
    try:
        rows = list(records(materials, profile["columns"], "route" if route else "predecessors",
                            optional=optional))
    except InputIssue as issue:
        if issue.code != "missing_input:predecessors":
            raise
        columns = {k: v for k, v in profile["columns"].items() if k != "previous"}
        try:
            rows = list(records(materials, columns, optional=optional))
        except InputIssue as missing:
            if missing.code != "missing_input:table":
                raise
            rows = []
    if not rows:
        if not route:
            model["meta"]["missing_predecessors"] = True
            return model
        raise InputIssue("missing_input:route", "技术路线需要至少一个装置步骤。")
    if route:
        if any(not row["step"].isascii() or not row["step"].isdigit() for row, _ in rows):
            raise InputIssue("constraint_conflict", "路线步骤需要正整数编号。")
        rows.sort(key=lambda pair: int(pair[0]["step"]))
    else:
        if any(row["act"].lower() not in ACTS for row, _ in rows):
            raise InputIssue("constraint_conflict", "摘要表含有无法识别的叙事阶段。")
        if not any(row.get("previous") for row, _ in rows):
            model["meta"]["missing_predecessors"] = True
        rows.sort(key=lambda pair: ACTS.index(pair[0]["act"].lower()))
    seen = {}
    for i, (row, anchor) in enumerate(rows, 1):
        label, previous = row["label"], row.get("previous", "")
        if not label or label in seen:
            raise InputIssue("constraint_conflict", "步骤名称必须非空且唯一。")
        eid = f"E{i}"
        if route:
            if int(row["step"]) != i:
                raise InputIssue("constraint_conflict", "路线步骤编号必须从一开始连续递增。")
            if i == 1 and (previous or row["flow"]):
                raise InputIssue("constraint_conflict", "路线首步不能有前驱连接。")
            kind, order = "device", i
            predecessors = [s.strip() for s in previous.split("|")] if previous else []
            flows = [s.strip() for s in row["flow"].split("|")] if row["flow"] else []
            if (i > 1 and not predecessors or len(predecessors) != len(flows)
                    or any(f not in ("material", "signal") for f in flows)
                    or len(set(predecessors)) != len(predecessors)):
                raise InputIssue("constraint_conflict", "每条入线需要已编号的前驱和一一对应的 material 或 signal，前驱不能重复。")
            types = ["signal" if f == "signal" else "flows_to" for f in flows]
            model["numerics"].append({"id": f"N{i}", "value": row["step"], "unit": "step",
                                      "entity": eid, "source": anchor})
        else:
            kind = row["act"].lower()
            predecessors = [s.strip() for s in previous.split("|")] if previous else []
            order, types = ACTS.index(kind), ["precedes"] * len(predecessors)
            if row.get("minutes"):
                try:
                    minutes = Decimal(row["minutes"])
                except InvalidOperation:
                    minutes = Decimal("NaN")
                if not minutes.is_finite() or minutes < 0:
                    raise InputIssue("constraint_conflict", "minutes 应为非负的有限分钟数。")
                model["numerics"].append({"id": f"N{i}", "value": row["minutes"], "unit": "min",
                                          "entity": eid, "source": anchor})
        model["entities"].append({"id": eid, "label": label, "kind": kind, "zone": "main",
                                  "order": order, "source": anchor})
        for predecessor, relation in zip(predecessors, types):
            if predecessor not in seen:
                raise InputIssue("constraint_conflict", "步骤引用了尚未出现的前驱。")
            model["relations"].append({"id": "R%d" % (len(model["relations"]) + 1),
                                       "src": seen[predecessor], "dst": eid,
                                       "type": relation, "evidence": anchor})
        seen[label] = eid
    return model


def step_sequence(model):
    steps = sorted(model["entities"], key=lambda e: e.get("order", 0))
    flows = {"flows_to": "material", "signal": "signal"}
    links = [{"src": r["src"], "dst": r["dst"], "flow": flows.get(r["type"]),
              "evidence": r.get("evidence")} for r in model["relations"]]
    order = {step["id"]: i for i, step in enumerate(steps)}
    actual = [(r["src"], r["dst"]) for r in links]
    incoming = [sum(r["dst"] == step["id"] for r in links) for step in steps]
    chain = set(actual) == {(a["id"], b["id"]) for a, b in zip(steps, steps[1:])}
    continuous = (bool(steps) and len(order) == len(steps)
                  and all(e.get("order") == i for i, e in enumerate(steps, 1))
                  and len(set(actual)) == len(actual) and all(incoming[1:])
                  and all(s in order and d in order and order[s] < order[d] for s, d in actual)
                  and all(r["flow"] for r in links))
    return {"steps": [{"id": e["id"], "step": e.get("order"), "number": e.get("order"), "label": e["label"],
                       "source": e.get("source")} for e in steps], "links": links,
            "incoming": incoming, "continuous": continuous,
            "topology": ("linear" if chain else "branched") if continuous else "invalid"}


def row_facts(model):
    """Compare submitted entities, links and quantities independently of their CIM ids."""
    labels = {e["id"]: e["label"] for e in model["entities"]}

    def origin(anchor):
        return (anchor or {}).get("locator"), (anchor or {}).get("quote")

    nodes = [(e["label"], e["kind"], e.get("order"), origin(e.get("source"))) for e in model["entities"]]
    links = [(labels.get(r["src"]), labels.get(r["dst"]), r["type"], origin(r.get("evidence")))
             for r in model["relations"]]
    values = [(labels.get(n.get("entity")), n["value"], n["unit"], origin(n.get("source")))
              for n in model["numerics"]]
    return tuple(sorted(group, key=repr) for group in (nodes, links, values))


def _prose_material(materials):
    return bool(materials["sources"]) and all(
        source["kind"] in ("text", "pdf", "docx", "xml") for source in materials["sources"])


def _quoted_labels(labels, anchor, materials):
    if not evidence.verify(anchor, materials)["ok"]:
        return False
    quote = anchor["quote"]
    # Require whole Latin words, so "fins" cannot match "muffins".
    for label in labels:
        if not label:
            return False
        pattern = (r"(?<![A-Za-z0-9])" + re.escape(label) + r"(?![A-Za-z0-9])")
        if not re.search(pattern, quote, re.IGNORECASE):
            return False
    return True


def _prose_quantity(number, labels, materials):
    value, unit = str(number.get("value", "")), number.get("unit")
    numeral = r"[+−-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+−-]?\d+)?"
    if not isinstance(unit, str) or not unit or not re.fullmatch(numeral, value):
        return False
    anchor = number.get("source")
    if not _quoted_labels([labels.get(number.get("entity"))], anchor, materials):
        return False
    measures = r"(?<![A-Za-z0-9_,.+−-])(" + numeral + r")\s*" + re.escape(unit) + r"(?![A-Za-z0-9])"
    label_patterns = {key: r"(?<![A-Za-z0-9])" + re.escape(text) + r"(?![A-Za-z0-9])"
                      for key, text in labels.items() if text}
    branches = "|".join(label_patterns.values())
    boundaries = (r"[。！？；;!?]|\.(?!\d)|\b(?:while|whereas|but)\b|而|"
                  r"(?:，|,|\band\b)\s*(?:the\s+)?(?=(?:" + branches + r"))")
    for clause in re.split(boundaries, anchor["quote"], flags=re.IGNORECASE):
        mentioned = {key for key, pattern in label_patterns.items() if re.search(pattern, clause, re.I)}
        if mentioned == {number["entity"]} and re.findall(measures, clause) == [value]:
            return True
    return False


def abstract_note_supported(note, model, materials):
    labels = [note.get("label")]
    if not isinstance(labels[0], str) or not labels[0].strip() or len(labels[0]) > 80:
        return False
    if note.get("kind") == "scope":
        labels.append(next((e["label"] for e in model["entities"]
                            if e["kind"] == "result" and note.get("entity") == e["id"]), None))
    elif note.get("kind") != "condition":
        return False
    return _quoted_labels(labels, note.get("source"), materials)


def visible_abstract_quantities(model, materials):
    if not _prose_material(materials):
        return model["numerics"]
    labels = {e["id"]: e["label"] for e in model["entities"]}
    return [n for n in model["numerics"] if _prose_quantity(n, labels, materials)]


def source_check(model, materials, profile):
    if profile["layout"]["grammar"] == "three_act" and _prose_material(materials):
        labels = {e["id"]: e["label"] for e in model["entities"]}
        issues = []
        for entity in model["entities"]:
            if not _quoted_labels([entity["label"]], entity.get("source"), materials):
                issues.append({"item": entity["id"], "reason": "label missing from original passage"})
        for edge in model["relations"]:
            ends = [labels.get(edge["src"]), labels.get(edge["dst"])]
            if not _quoted_labels(ends, edge.get("evidence"), materials):
                issues.append({"item": edge["id"], "reason": "edge passage must mention both labels"})
        for number in model["numerics"]:
            if not _prose_quantity(number, labels, materials):
                issues.append({"item": number["id"], "reason": "quantity, unit and linked label must match passage"})
        for note in model.get("abstract_notes", []):
            if not abstract_note_supported(note, model, materials):
                issues.append({"item": note["id"], "reason": "comparison condition or result scope lacks its cited wording"})
        ok = bool(labels and model["relations"]) and not issues
        return {"prose_evidence": {"ok": ok, "issues": issues,
                "scope": "Extractive labels and both narrative endpoints checked in cited passages."}}, issues
    reference = extract(materials, profile)
    matched = row_facts(model) == row_facts(reference)
    return {"source_rows_match": matched}, ([] if matched else [
        {"item": profile["layout"]["grammar"], "reason": "steps or links differ from source rows"}])


def three_act(model, materials, profile):
    blocks = evidence.block_index(materials)
    labels = {e["id"]: e["label"] for e in model["entities"]}
    acts = {act: [] for act in ACTS}
    for entity in model["entities"]:
        source = entity.get("source") or {}
        src, block = blocks.get(source.get("locator"), ({}, {}))
        header = next((b.get("cells", []) for b in src.get("blocks", [])
                       if b.get("page") == block.get("page")), [])
        row = dict(zip(header, block.get("cells", [])))
        matched = (row.get(profile["columns"]["label"]) == entity["label"] and
                   row.get(profile["columns"]["act"], "").lower() == entity["kind"] and
                   block.get("text") == source.get("quote"))
        minutes = row.get("minutes") if matched else None
        minutes_source = source if minutes else None
        if _prose_material(materials):
            match = {"passage_matches": _quoted_labels([entity["label"]], source, materials)}
            entry = next((n for n in model["numerics"] if n.get("entity") == entity["id"]
                          and n.get("unit") == "min" and _prose_quantity(n, labels, materials)), None)
            if entry:
                minutes, minutes_source = entry["value"], entry["source"]
        else:
            match = {"row_matches": matched}
        acts.setdefault(entity["kind"], []).append({"id": entity["id"], "label": entity["label"], **match,
                                     "source": source, "minutes": minutes or None,
                                     "minutes_source": minutes_source})
    return acts


def validate(model, grammar):
    entities = model["entities"]
    problems = []
    if any(r.get("confidence") in ("verified", "inferred") or r.get("direction") == "undetermined"
           or r.get("condition") for r in model["relations"]):
        problems.append("route and narrative links cannot override their source flow or annotation")
    if grammar == "sequence":
        if not step_sequence(model)["continuous"]:
            problems.append("steps need earlier material or signal predecessors")
        return problems
    kinds = [e["kind"] for e in entities]
    if set(kinds) != set(ACTS) or kinds.count("result") != 1:
        problems.append("expected question, method and one result")
    if len(entities) > 8 or any(len(e["label"].split()) > 6 for e in entities):
        problems.append("at most eight entities and six words per label")
    acts = {e["id"]: e["kind"] for e in entities}
    pairs = set()
    if len(acts) != len(entities) or len({e["label"] for e in entities}) != len(entities):
        problems.append("entity ids and labels must be unique")
    for edge in model["relations"]:
        pair = (acts.get(edge["src"]), acts.get(edge["dst"]))
        if pair not in (("question", "method"), ("method", "result")) or edge.get("type") != "precedes":
            problems.append("links must follow question, method, result")
        pairs.add((edge["src"], edge["dst"]))
    if len(pairs) != len(model["relations"]):
        problems.append("duplicate narrative link")
    sources = {s for s, _ in pairs}
    targets = {d for _, d in pairs}
    if any((role != "result" and eid not in sources) or (role != "question" and eid not in targets)
           for eid, role in acts.items()):
        problems.append("each branch needs a complete question-to-result path")
    return problems


def arrange(entities, relations, rect, engine, profile, model, size_scale=1.0, rank_override=None):
    x0, y0, x1, y1 = rect
    route = profile["layout"]["grammar"] == "sequence"
    if route:
        ranks = {}
        for entity in sorted(entities, key=lambda e: e.get("order", 0)):
            earlier = [ranks[r["src"]] for r in relations if r["dst"] == entity["id"] and r["src"] in ranks]
            ranks[entity["id"]] = max(earlier, default=-1) + 1
    else:
        if any(e["kind"] not in ACTS for e in entities):
            raise InputIssue("constraint_conflict", "图形摘要包含未知的叙事阶段。")
        ranks = {e["id"]: ACTS.index(e["kind"]) for e in entities}
    columns = max(ranks.values(), default=0) + 1 if route else len(ACTS)
    groups = {}
    for e in entities:
        groups.setdefault(ranks[e["id"]], []).append(e["id"])
    jumps = {}
    lane_counts = {-1: 0, 1: 0}
    channels = {}
    for r in relations:
        start, end = ranks.get(r["src"], 0), ranks.get(r["dst"], 0)
        if end - start <= 1:
            continue
        row = groups[start].index(r["src"])
        side = 1 if row > (len(groups[start]) - 1) / 2 else -1
        jumps[r["id"]] = (side, lane_counts[side])
        lane_counts[side] += 1
        channels.setdefault((start, "out"), []).append(r["id"])
        channels.setdefault((end, "in"), []).append(r["id"])
    upper, lower = [7 * lane_counts[side] + (3 if lane_counts[side] else 0) for side in (-1, 1)]
    gap = 18 if route else 25
    width = (x1 - x0 - gap * (columns - 1)) / max(1, columns)
    if width <= 12:
        raise InputIssue("constraint_conflict", "指定画布无法容纳全部步骤。")
    typ = profile["type"]
    nodes = {}
    needed = 0
    quantities = {}
    if not route:
        for n in model.get("numerics", []):
            quantities.setdefault(n.get("entity"), []).append((n["id"], f"{n['value']} {n['unit']}"))
        for note in model.get("abstract_notes", []):
            if note["kind"] == "scope":
                quantities.setdefault(note["entity"], []).append((note["id"], note["label"]))
    for rank in range(columns):
        group = [e for e in entities if ranks[e["id"]] == rank]
        plans = [engine.fit(e["label"], typ["entity"] * size_scale, width - 12, y1 - y0,
                            min_pt=typ["min_pt"]) for e in group]
        measures = {}
        for entity in group:
            lines = []
            for item_id, text in quantities.get(entity["id"], []):
                detail = engine.fit(text, max(typ["note"], 6),
                                    width - 10, y1 - y0, min_pt=typ["min_pt"])
                lines.extend({"id": item_id, "s": s, "size": detail["size"],
                              "height": engine.line_height(detail["size"]),
                              "overflow": detail["overflow"]} for s in detail["lines"])
            measures[entity["id"]] = lines
        heights = [max(32, plan["height"] + 22) + sum(s["height"] for s in measures[e["id"]])
                   for e, plan in zip(group, plans)]
        total = sum(heights) + 8 * max(0, len(group) - 1)
        needed = max(needed, total + upper + lower)
        x, y = x0 + rank * (width + gap), (y0 + upper + y1 - lower - total) / 2
        for e, plan, height in zip(group, plans, heights):
            eid = e["id"]
            nodes[eid] = {"id": "n_" + eid, "cim": eid, "kind": e["kind"], "label": e["label"],
                          "heading": f"Step {e['order']}" if route else
                                     f"{chr(65 + rank)}  {e['kind'].title()}",
                          "x": x, "y": y, "w": width, "h": height,
                          "box": [x, y, x + width, y + height], "size": plan["size"],
                          "lines": plan["lines"], "measurements": measures[eid],
                          "overflow": plan["overflow"] or any(s["overflow"] for s in measures[eid])}
            y += height + 8
    edges = layout.route_all(relations, nodes, ranks, profile)
    links = {r["id"]: r for r in relations}
    # Split endpoints along the border. Two methods entering one result must
    # retain two visible arrowheads, including when the flow types differ.
    outgoing = {}
    incoming = {}
    for e in edges:
        link = links[e["cim"]]
        outgoing.setdefault(link["src"], []).append(link)
        incoming.setdefault(link["dst"], []).append(link)

    def port(node, neighbors, side, relation):
        ordered = sorted(neighbors, key=lambda r: (jumps.get(r["id"], (0, 0))[0],
                         nodes[r[side]]["y"] + nodes[r[side]]["h"] / 2))
        n = len(ordered)
        spacing = min(9, node["h"] / (n + 1))
        return node["y"] + node["h"] / 2 + (ordered.index(relation) - (n - 1) / 2) * spacing

    for e in edges:
        link = links[e["cim"]]
        s, d = nodes[link["src"]], nodes[link["dst"]]
        sx, ex = s["x"] + s["w"], d["x"]
        sy = port(s, outgoing[link["src"]], "dst", link)
        ey = port(d, incoming[link["dst"]], "src", link)
        if e["cim"] in jumps:
            side, index = jumps[e["cim"]]
            lane = y0 + 3 + 7 * index if side < 0 else y1 - 3 - 7 * index
            out_slots = channels[ranks[link["src"]], "out"]
            in_slots = channels[ranks[link["dst"]], "in"]
            # Distinct vertical tracks in opposite halves of each column gap.
            left_turn = sx + 5 + (gap / 2 - 5) * (out_slots.index(e["cim"]) + 1) / (len(out_slots) + 1)
            right_turn = ex - 5 - (gap / 2 - 5) * (in_slots.index(e["cim"]) + 1) / (len(in_slots) + 1)
            pts = [(sx, sy), (left_turn, sy), (left_turn, lane),
                   (right_turn, lane), (right_turn, ey), (ex, ey)]
        elif ex > sx:
            pts = [(sx, sy), (ex, ey)]
        else:
            continue
        e["pts"] = [[round(x, 2), round(y, 2)] for x, y in pts]
    return {"nodes": list(nodes.values()), "edges": edges, "bands": [],
            "overflow": {"height": max(0, needed - (y1 - y0))}, "needed_height": needed}

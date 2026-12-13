"""Source-ordered equipment routes and question / method / result summaries."""
from decimal import Decimal, InvalidOperation
import re

from . import cim, evidence, layout
from .records import records
from .reliability import InputIssue

ACTS = ("question", "method", "result", "conclusion")


def text_route(materials):
    """Read explicitly typed arrows, keeping the original sentence for every link."""
    model = cim.empty()
    labels, edges = {}, []
    for source in materials["sources"]:
        for block in source["blocks"]:
            for line in re.split(r"[\n;；。]", block["text"]):
                line = line.strip()
                match = re.fullmatch(r"(物料|信号|material|signal)\s*[:：]\s*(.+)", line, re.I)
                if not match:
                    if re.search(r"→|->|←|<-|⇒", line):
                        raise InputIssue("constraint_conflict", "箭头需逐条注明物料或信号。")
                    continue
                if re.search(r"←|<-|⇒|↔|不连接|断开|禁止|未连接|\b(?:no|not|disconnected)\b", match[2], re.I):
                    raise InputIssue("constraint_conflict", "确认否定描述和连接方向。")
                names = [s.strip() for s in re.split(r"→|->", match[2])]
                if len(names) < 2 or any(not name or len(name) > 64 for name in names):
                    raise InputIssue("constraint_conflict", "连接需要完整的源、箭头和目标。")
                anchor = evidence.find(line, materials, prefer=block["locator"], min_len=1)
                kind = "signal" if match[1].lower() in ("信号", "signal") else "flows_to"
                for name in names:
                    labels.setdefault(name, anchor)
                for start, end in zip(names, names[1:]):
                    edges.append((start, end, kind, anchor))
    if not edges:
        raise InputIssue("missing_input:route", "提供带前驱的表格，或逐条标明物料和信号的有向连接。")
    # The drawing order is derived, not an experimental step number quoted from the paper.
    ids = {}
    while len(ids) < len(labels):
        ready = [name for name in labels if name not in ids and
                 all(start in ids for start, end, _, _ in edges if end == name)]
        if not ready:
            raise InputIssue("constraint_conflict", "箭头形成环路，需从原记录确认回流边。")
        for name in ready:
            idx = len(ids) + 1
            ids[name] = f"E{idx}"
            model["entities"].append(dict(id=ids[name], label=name, kind="device", zone="main",
                                          order=idx, source=labels[name]))
    for idx, (start, end, kind, anchor) in enumerate(edges, 1):
        model["relations"].append(dict(id=f"R{idx}", src=ids[start], dst=ids[end], type=kind, evidence=anchor))
    model["meta"]["derived_order"] = True
    if not step_sequence(model)["continuous"]:
        raise InputIssue("constraint_conflict", "检查重复或未连通的有向连接。")
    _route_status(model, materials)
    return model


def _route_status(model, materials):
    """A declared unknown endpoint is distinct from an intentional terminal."""
    outgoing = {r["src"] for r in model["relations"]}
    for node in model["entities"]:
        key = node.get("device_id",node["label"])
        status = node.get("downstream_status","")
        anchor = node["source"]
        pattern = (r"(?<![\w-])"+re.escape(key)+
                   r"(?:\s+downstream\s+(?:is\s+)?(?:not specified|unknown|unspecified)\b|"
                   r"\s*的?下游(?:去向|设备|连接)?(?:未指定|不明|未知|未说明|未给出|未注明))")
        for src in materials["sources"]:
            if src.get("kind") in ("csv","xlsx"):
                continue
            for block in src["blocks"]:
                match = re.search(pattern,block["text"])
                if match:
                    if status and status!="unknown":
                        raise InputIssue("constraint_conflict",f"{key} 的下游声明与正文矛盾。")
                    status = "unknown"
                    anchor = evidence.find(match[0],materials,prefer=block["locator"],min_len=1)
        if status:
            node["downstream_status"] = status
            node["downstream_evidence"] = anchor
        if status == "unknown":
            entry = dict(entity=node["id"], device_id=key, source=anchor, reason="unknown_downstream")
            model["meta"].setdefault("unknown_downstream",[]).append(entry)
            model.setdefault("uncertainty",[]).append(entry)
        elif (status=="terminal" and node["id"] in outgoing) or (status=="connected" and node["id"] not in outgoing):
            raise InputIssue("constraint_conflict",f"{key} 的下游声明与实际连接不一致。")


def route_rows(materials, profile):
    columns = profile["columns"]
    headers = [set(b.get("cells", [])) for s in materials["sources"] for b in s["blocks"] if b.get("cells")]
    chinese = {"step": "步骤", "label": "设备", "previous": "前驱设备", "flow": "流类型"}
    if not any(set(columns.values()) <= h for h in headers) and any(set(chinese.values()) <= h for h in headers):
        columns = chinese
        optional = {"return_to": "回流至", "return_flow": "回流类型"}
    else:
        optional = {"return_to": "return_to", "return_flow": "return_flow"}
    optional.update({"parameter":"参数","value":"数值","unit":"单位"} if columns==chinese else
                    {"parameter":"parameter","value":"value","unit":"unit"})
    optional.update({"from_port":"上游端口","to_port":"接入端口"} if columns==chinese else
                    {"from_port":"from_port","to_port":"to_port"})
    optional.update({"return_from_port":"回流出口","return_to_port":"回流入口"} if columns==chinese else
                    {"return_from_port":"return_from_port","return_to_port":"return_to_port"})
    optional.update({"phase_id":"阶段号","phase":"阶段"} if columns==chinese else
                    {"phase_id":"phase_id","phase":"phase"})
    optional.update({"device_id":"设备编号","downstream_status":"下游状态"} if columns==chinese else
                    {"device_id":"device_id","downstream_status":"downstream_status"})
    optional.update({k:k for k in ("x_mm","y_mm","width_mm","height_mm")})
    for row, anchor in records(materials, columns, "route", optional=optional):
        for key in ("flow", "return_flow"):
            names = {"物料": "material", "信号": "signal"}
            row[key] = "|".join(names.get(s.strip(), s.strip()) for s in row.get(key, "").split("|"))
        yield row, anchor


def extract(materials, profile):
    model = cim.empty()
    route = profile["layout"]["grammar"] == "sequence"
    optional = None if route else {k: k for k in ("minutes", "reading", "value", "unit", "condition", "procedure", "scope")}
    try:
        rows = list(route_rows(materials, profile) if route else
                    records(materials, profile["columns"], "predecessors", optional=optional))
    except InputIssue as issue:
        if route and issue.code == "missing_input:route" and _prose_material(materials):
            return text_route(materials)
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
    keyed = route and any("device_id" in row for row,_ in rows)
    for i, (row, anchor) in enumerate(rows, 1):
        label, previous = row["label"], row.get("previous", "")
        identity = row.get("device_id","").strip() if keyed else label
        if keyed and (not identity or "|" in identity or identity in seen):
            raise InputIssue("constraint_conflict","device_id 需逐行非空且唯一，不可含分隔符。")
        if not label or identity in seen:
            raise InputIssue("constraint_conflict", "步骤名称必须非空且唯一。同名设备请逐行提供 device_id。")
        eid = f"E{i}"
        if route:
            if int(row["step"]) != i:
                raise InputIssue("constraint_conflict", "路线步骤编号必须从一开始连续递增。")
            if i == 1 and (previous or row["flow"]):
                raise InputIssue("constraint_conflict", "路线首步不能有前驱连接。")
            kind, order = "device", i
            predecessors = [s.strip() for s in previous.split("|")] if previous else []
            flows = [s.strip() for s in row["flow"].split("|")] if row["flow"] else []
            if (len(predecessors) != len(flows)
                    or any(f not in ("material", "signal") for f in flows)
                    or (len(set(predecessors)) != len(predecessors) and not row.get("from_port"))):
                raise InputIssue("constraint_conflict", "每条入线需要已编号的前驱和一一对应的 material 或 signal，同一前驱的多条连接需明确不同端口。")
            types = ["signal" if f == "signal" else "flows_to" for f in flows]
            model["numerics"].append({"id": f"N{i}", "value": row["step"], "unit": "step",
                                      "entity": eid, "source": anchor})
            key,value,unit = (row.get(k,"").strip() for k in ("parameter","value","unit"))
            if key or value or unit:
                if (not key or not unit or unit.lower() in {"na","n/a","null","未提供","—"}
                        or not re.fullmatch(r"[+−-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+−-]?\d+)?",value)):
                    model["meta"].setdefault("missing_parameters",[]).append(
                        dict(entity=eid,device=label,parameter=key,value=value,unit=unit,source=anchor))
                else:
                    model["numerics"].append(dict(id=f"Q{i}",value=value,unit=unit,role="parameter",
                                                  parameter=key,entity=eid,source=anchor))
        else:
            kind = row["act"].lower()
            predecessors = [s.strip() for s in previous.split("|")] if previous else []
            order, types = ACTS.index(kind), ["precedes"] * len(predecessors)
            measured = row.get("reading") or row.get("value")
            if measured or row.get("unit"):
                if (not row.get("unit") or not measured or not re.fullmatch(
                        r"[+−-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+−-]?\d+)?", measured)):
                    raise InputIssue("constraint_conflict", "读数必须给出有限数值和单位。")
                if row.get("value") and row["value"] != measured:
                    raise InputIssue("constraint_conflict", "reading 和 value 不一致。")
                model["numerics"].append({"id": f"V{i}", "value": measured, "unit": row["unit"],
                                          "entity": eid, "source": anchor, "role": "reading"})
            for column,act in (("procedure","method"),("scope","result")):
                if row.get(column):
                    if kind!=act or len(row[column])>80:
                        raise InputIssue("constraint_conflict",f"{column} 仅可填在 {act} 行，最多 80 字。")
                    model.setdefault("abstract_notes",[]).append(dict(id=f"{column}{i}",kind="row_"+column,
                        entity=eid,label=row[column],source=anchor))
            if row.get("condition"):
                model.setdefault("abstract_notes", []).append({"id": f"C{i}", "kind": "row_condition",
                    "entity": eid, "label": row["condition"], "source": anchor})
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
        if keyed:
            model["entities"][-1]["device_id"] = identity
        if route and row.get("downstream_status"):
            status = row["downstream_status"].strip().lower()
            status = {"未知":"unknown","终点":"terminal","已连接":"connected"}.get(status,status)
            if status not in ("unknown","connected","terminal"):
                raise InputIssue("constraint_conflict","下游状态应为 unknown、terminal 或 connected。")
            model["entities"][-1]["downstream_status"] = status
        if route and any(k in row for k in ("x_mm","y_mm","width_mm","height_mm")):
            model["entities"][-1]["footprint"]={k:row.get(k,"") for k in ("x_mm","y_mm","width_mm","height_mm")}
        if route and ("phase" in row or "phase_id" in row):
            phase=row.get("phase","").strip()
            index=row.get("phase_id","").strip()
            if not phase or not re.fullmatch("[1-9][0-9]{0,5}",index):
                raise InputIssue("constraint_conflict",f"{label} 须同时注明阶段号与阶段名。")
            model["entities"][-1].update(phase_id=int(index),phase=phase)
        ports = []
        if route and (row.get("from_port") or row.get("to_port")):
            up,down = ([s.strip() for s in row.get(k,"").split("|")] for k in ("from_port","to_port"))
            if (len(up)!=len(predecessors) or len(down)!=len(up) or not all(up+down)
                    or len(set(down))!=len(down)):
                raise InputIssue("constraint_conflict",f"{label} 的端口需逐一对应，各入线不可共用同一接入端口。")
            if len(set(zip(predecessors,up)))!=len(predecessors):
                raise InputIssue("constraint_conflict","并行线需标出各自独立的上游端口。")
            ports = list(zip(up,down))
        for j,(predecessor, relation) in enumerate(zip(predecessors, types)):
            if predecessor not in seen:
                raise InputIssue("constraint_conflict", "步骤引用了尚未出现的前驱。")
            model["relations"].append({"id": "R%d" % (len(model["relations"]) + 1),
                                       "src": seen[predecessor], "dst": eid,
                                       "type": relation, "evidence": anchor})
            if ports:
                model["relations"][-1].update(from_port=ports[j][0],to_port=ports[j][1])
        if route and any(row.get(key) for key in ("return_to","return_flow","return_from_port","return_to_port")):
            target, flow = row.get("return_to"), row.get("return_flow")
            if target not in seen or flow not in ("material", "signal"):
                raise InputIssue("constraint_conflict", "回流必须指向先前的设备，并逐行标明物料或信号。")
            model["relations"].append({"id": f"R{len(model['relations']) + 1}", "src": eid,
                                       "dst": seen[target], "type": "signal" if flow == "signal" else "flows_to",
                                       "feedback": True, "evidence": anchor})
            outlet,inlet=(row.get(name,"").strip() for name in ("return_from_port","return_to_port"))
            if outlet or inlet:
                if not outlet or not inlet or "|" in outlet+inlet:
                    raise InputIssue("constraint_conflict",f"{label} 的回流出口与目标入口须各提供一个端口号。")
                model["relations"][-1].update(from_port=outlet,to_port=inlet)
        seen[identity] = eid
    if route:
        by_id={e["id"]:e for e in model["entities"]}
        phases={}
        for entity in by_id.values():
            if "phase_id" in entity and phases.setdefault(entity["phase_id"],entity["phase"])!=entity["phase"]:
                raise InputIssue("constraint_conflict","同一阶段号对应不同名称，需核对来源。")
        if phases and any("phase_id" not in e for e in by_id.values()):
            raise InputIssue("constraint_conflict","多表阶段信息不完整。")
        used=set()
        for edge in model["relations"]:
            if phases and not edge.get("feedback") and by_id[edge["src"]]["phase_id"]>by_id[edge["dst"]]["phase_id"]:
                raise InputIssue("constraint_conflict",f"{edge['id']} 逆阶段连接，须复核方向或标注回流。")
            if edge.get("to_port"):
                port=(edge["dst"],edge["to_port"])
                if port in used:
                    raise InputIssue("constraint_conflict",f"设备 {port[0]} 的输入端口 {port[1]} 被多条连接重复占用。")
                used.add(port)
    if route and not step_sequence(model)["known_graph_connected"]:
        raise InputIssue("constraint_conflict", "装置未连通。独立入口可留空前驱，但须通过材料明确给出的连接汇入同一网络。")
    if route:
        _route_status(model, materials)
    return model


def comparison_issues(model, materials=None):
    """Check explicit two-arm directional claims. Never infer the preferred arm."""
    arms = [e for e in model["entities"] if e["kind"] == "method"]
    results = [e for e in model["entities"] if e["kind"] == "result"]
    if materials and _prose_material(materials):
        ids = {a["id"] for a in arms}
        measured = [dict(n,role="reading") for n in visible_abstract_quantities(model,materials)
                    if n.get("entity") in ids]
        if not measured:
            return []
        conflicts=[]
        for arm in arms:
            hits=[n for n in measured if n["entity"]==arm["id"]]
            values={(Decimal(str(n["value"]).replace("−","-")),n["unit"]) for n in hits}
            if len(values)>1:
                conflicts.append(dict(item=arm["id"],reason="conflicting_readings",claim=arm["label"],
                                      source=arm["source"],readings=hits))
        if conflicts:
            return conflicts+[dict(item=e["id"],reason="comparison_multiple_readings",claim=e["label"],
                                   source=e["source"],readings=measured) for e in results]
        model = dict(model,numerics=measured,abstract_notes=[])
    readings = {n["entity"]: n for n in model["numerics"] if n.get("role") == "reading"}
    if len(arms) >= 2 and len(results) == 1 and readings:
        claim = results[0]
        extreme = re.fullmatch(
            r"(.+?)(?:\s+is\s+(?:the\s+)?(longest|shortest|highest|lowest|largest|smallest)|\s*最([长短高低大小]))[。.]?",
            claim["label"], re.I)
        if extreme:
            direction = (extreme[2] or extreme[3]).lower()
            maximize = direction in {"longest","highest","largest","长","高","大"}
            named = [a["id"] for a in arms if a["label"].casefold() == extreme[1].strip().casefold()]
            ids = {a["id"] for a in arms}
            def scope_of(eid):
                return ([Decimal(n["value"]) for n in model["numerics"] if n["entity"]==eid
                         and n.get("role")!="reading" and n["unit"]=="min"],
                        [n["label"] for n in model.get("abstract_notes", []) if n["entity"]==eid
                         and n.get("kind")=="row_condition"],
                        [n["label"] for n in model.get("abstract_notes",[]) if n["entity"]==eid
                         and n.get("kind")=="row_procedure"])
            scales = {"mm":-3, "cm":-2, "m":0, "毫米":-3, "厘米":-2, "米":0}
            reason = "comparison_unresolved"
            if len(named)!=1:
                reason = "comparison_wrong_arm"
            elif any(scope_of(i)!=scope_of(named[0]) for i in ids) or any(
                    v and v!=ref for v,ref in zip(scope_of(claim["id"]),scope_of(named[0]))):
                reason = "comparison_context_mismatch"
            elif ids == set(readings):
                units = {n["unit"] for n in readings.values()}
                if len(units)==1 or units <= scales.keys():
                    values = {}
                    for i,n in readings.items():
                        t = Decimal(n["value"].replace("−","-")).as_tuple()
                        values[i] = Decimal((t.sign,t.digits,t.exponent+scales.get(n["unit"],0)))
                    limit = (max if maximize else min)(values.values())
                    if values[named[0]]!=limit:
                        reason = "comparison_contradicts_readings"
                    elif list(values.values()).count(limit)>1:
                        reason = "comparison_tied"
                    else:
                        return []
            return [dict(item=claim["id"],reason=reason,claim=claim["label"],source=claim["source"],
                         readings=list(readings.values()))]
    if len(arms) != 2 or len(results) != 1 or not readings:
        return []
    result = results[0]
    label = result["label"]
    lower = re.search(r"\b(cooler|colder|lower|smaller|shorter|less)\b|更低|更冷|较小|更短|更小", label, re.I)
    higher = re.search(r"\b(hotter|warmer|higher|larger|longer|greater)\b|更高|更热|较大|更长|更大", label, re.I)
    if not (lower or higher):
        return []
    reason = "comparison_unresolved"
    named = [e for e in arms if re.match(re.escape(e["label"]) + r"(?![A-Za-z0-9_])", label, re.I)]
    if len(named) == 1 and not (lower and higher) and not re.search(r"\b(not|no|never)\b|不|未", label, re.I):
        a = named[0]["id"]
        other = next(e for e in arms if e["id"] != a)
        b = other["id"]
        def context(key):
            return ([Decimal(n["value"]) for n in model["numerics"] if n["entity"] == key
                     and n["unit"] == "min" and n.get("role") != "reading"],
                    [n["label"] for n in model.get("abstract_notes", []) if n["entity"] == key and n.get("kind") not in ("row_scope","row_procedure")],
                    [n["label"] for n in model.get("abstract_notes",[]) if n["entity"]==key and n.get("kind")=="row_procedure"])
        counterpart = re.search(r"\bthan\s+(.+?)\s*[.!。]?$", label, re.I)
        chinese = re.search(r"比(.+?)(?:更|较)[冷热高低长短大小]", label)
        target = counterpart or chinese
        scope = context(result["id"])
        if target and target[1].strip().casefold() != other["label"].casefold():
            reason = "comparison_wrong_arm"
        elif context(a) != context(b) or any(v and v != ref for v,ref in zip(scope,context(a))):
            reason = "comparison_context_mismatch"
        elif a in readings and b in readings:
            # Decimal tuple shifts keep every digit, even for high precision inputs.
            scales = {"mm":-3, "cm":-2, "m":0, "毫米":-3, "厘米":-2, "米":0}
            def normalized(k):
                n = readings[k]
                t = Decimal(n["value"].replace("−","-")).as_tuple()
                return Decimal((t.sign,t.digits,t.exponent+scales.get(n["unit"],0)))
            units = {readings[k]["unit"] for k in (a,b)}
            if len(units) == 1 or units <= scales.keys():
                x, y = normalized(a), normalized(b)
                if (x < y if lower else x > y):
                    return []
                reason = "comparison_contradicts_readings"
    return [{"item": result["id"], "reason": reason, "claim": label,
             "source": result["source"], "readings": list(readings.values())}]


def step_sequence(model):
    steps = sorted(model["entities"], key=lambda e: e.get("order", 0))
    flows = {"flows_to": "material", "signal": "signal"}
    links = [{"src": r["src"], "dst": r["dst"], "flow": flows.get(r["type"]),
              "evidence": r.get("evidence")} for r in model["relations"]]
    order = {step["id"]: i for i, step in enumerate(steps)}
    for link, relation in zip(links, model["relations"]):
        if relation.get("feedback"):
            link["feedback"] = True
        if relation.get("from_port"):
            link.update(from_port=relation["from_port"],to_port=relation["to_port"])
    forward = [r for r in links if not r.get("feedback")]
    returns = [r for r in links if r.get("feedback")]
    actual = [(r["src"], r["dst"]) for r in forward]
    incoming = [sum(r["dst"] == step["id"] for r in forward) for step in steps]
    chain = len(actual)==len(set(actual)) and set(actual) == {(a["id"], b["id"]) for a, b in zip(steps, steps[1:])}
    neighbors = {key: set() for key in order}
    for src, dst in actual:
        if src in order and dst in order:
            neighbors[src].add(dst)
            neighbors[dst].add(src)
    reached = set()
    pending = [steps[0]["id"]] if steps else []
    while pending:
        node = pending.pop()
        if node not in reached:
            reached.add(node)
            pending.extend(neighbors[node] - reached)
    roots = [e["id"] for e, count in zip(steps, incoming) if count == 0]
    reachable = {key: {key} for key in order}
    for dst in order:
        for src, end in actual:
            if end == dst and src in reachable:
                reachable[dst].update(reachable[src])
    valid_returns = all(link["dst"] in reachable.get(link["src"], set()) and link["dst"] != link["src"]
                        for link in returns)
    continuous = (valid_returns and bool(steps) and len(order) == len(steps)
                  and all(e.get("order") == i for i, e in enumerate(steps, 1))
                  and len({(r["src"],r["dst"],r.get("from_port"),r.get("to_port")) for r in forward})==len(actual)
                  and reached == set(order)
                  and all(s in order and d in order and order[s] < order[d] for s, d in actual)
                  and all(r["flow"] for r in links))
    parameters = [dict(n,device=next((e["label"] for e in steps if e["id"]==n.get("entity")),None))
                  for n in model.get("numerics",[]) if n.get("role")=="parameter"]
    phases={}
    for device in steps:
        if device.get("phase"):
            phases.setdefault(device["phase_id"],dict(name=device["phase"],members=[]))["members"].append(device["label"])
    unknown = [e.get("device_id",e["label"]) for e in steps if e.get("downstream_status")=="unknown"]
    if any("device_id" in e for e in steps):
        keys = {e["id"]:e.get("device_id") for e in steps}
        for link in links:
            link.update(src_device_id=keys.get(link["src"]),dst_device_id=keys.get(link["dst"]))
    return {"phases":phases,"parameters":parameters,"steps": [{"id": e["id"], "step": e.get("order"), "number": e.get("order"), "label": e["label"],
                       **{k:e[k] for k in ("device_id","downstream_status","downstream_evidence") if k in e},
                       "source": e.get("source")} for e in steps], "links": links,
            "incoming": incoming, "continuous": continuous and not unknown, "roots": roots,
            "known_graph_connected":continuous,"unknown_downstream":unknown,
            "feedback_count": len(returns), "derived_order": bool(model.get("meta", {}).get("derived_order")),
            "topology": ("linear" if chain and not returns else "branched") if continuous else "invalid"}


def row_facts(model):
    """Compare submitted entities, links and quantities independently of their CIM ids."""
    labels = {e["id"]: e.get("device_id",e["label"]) for e in model["entities"]}

    def origin(anchor):
        return (anchor or {}).get("locator"), (anchor or {}).get("quote")

    nodes = [(e["label"],e.get("device_id"),e.get("downstream_status"),origin(e.get("downstream_evidence")), e["kind"], e.get("order"), e.get("footprint"), e.get("phase_id"), e.get("phase"), origin(e.get("source"))) for e in model["entities"]]
    links = [(labels.get(r["src"]), labels.get(r["dst"]), r["type"], bool(r.get("feedback")), r.get("from_port"), r.get("to_port"), origin(r.get("evidence")))
             for r in model["relations"]]
    values = [(labels.get(n.get("entity")), n["value"], n["unit"], n.get("role"), n.get("parameter"), origin(n.get("source")))
              for n in model["numerics"]]
    notes = [(labels.get(n.get("entity")), n["label"], n["kind"], origin(n.get("source")))
             for n in model.get("abstract_notes", [])]
    return tuple(sorted(group, key=repr) for group in (nodes, links, values, notes))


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
    if note.get("kind") in {"row_condition","row_scope","row_procedure"} and not _prose_material(materials):
        return evidence.verify(note.get("source"), materials)["ok"]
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
        comparisons = comparison_issues(model,materials)
        ok = bool(labels and model["relations"]) and not issues
        return {"comparison_issues":comparisons,"prose_evidence": {"ok": ok, "issues": issues,
                "scope": "Extractive labels and both narrative endpoints checked in cited passages."}}, issues + comparisons
    reference = extract(materials, profile)
    matched = (row_facts(model) == row_facts(reference) and
               bool(model.get("meta",{}).get("derived_order")) == bool(reference.get("meta",{}).get("derived_order")))
    if profile["layout"]["grammar"] == "three_act":
        issues = comparison_issues(reference)
        if not matched:
            issues.append({"item": "three_act", "reason": "source rows or measurements differ"})
        return {"source_rows_match": matched, "comparison_issues": issues}, issues
    pending = reference.get("meta",{}).get("missing_parameters",[])
    unknown = reference.get("meta",{}).get("unknown_downstream",[])
    if pending or model.get("meta",{}).get("missing_parameters") or unknown:
        issues = [{"item":entry["entity"],"reason":"unknown_downstream"} for entry in unknown]
        if pending or model.get("meta",{}).get("missing_parameters"):
            issues.append({"item":"parameter","reason":"missing or invalid value or unit"})
        return {"source_rows_match":matched,"missing_parameters":pending,"unknown_downstream":unknown},issues
    return {"source_rows_match": matched}, ([] if matched else [
        {"item": profile["layout"]["grammar"], "reason": "steps or links differ from source rows"}])


def three_act(model, materials, profile):
    blocks = evidence.block_index(materials)
    labels = {e["id"]: e["label"] for e in model["entities"]}
    acts = {act: [] for act in ACTS[:3]}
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
        if not step_sequence(model)["known_graph_connected"]:
            problems.append("steps need earlier material or signal predecessors")
        return problems
    kinds = [e["kind"] for e in entities]
    if set(kinds)-{"conclusion"} != set(ACTS[:3]) or kinds.count("result") != 1 or kinds.count("conclusion")>1:
        problems.append("expected question, method and one result")
    if len(entities) > 8 or any(len(e["label"].split()) > 6 for e in entities):
        problems.append("at most eight entities and six words per label")
    acts = {e["id"]: e["kind"] for e in entities}
    pairs = set()
    if len(acts) != len(entities) or len({e["label"] for e in entities}) != len(entities):
        problems.append("entity ids and labels must be unique")
    for edge in model["relations"]:
        pair = (acts.get(edge["src"]), acts.get(edge["dst"]))
        if pair not in (("question", "method"), ("method","method"), ("method", "result"), ("result","conclusion")) or edge.get("type") != "precedes":
            problems.append("links must follow question, method, result")
        pairs.add((edge["src"], edge["dst"]))
    if len(pairs) != len(model["relations"]):
        problems.append("duplicate narrative link")
    sources = {s for s, _ in pairs}
    targets = {d for _, d in pairs}
    terminal = "conclusion" if "conclusion" in kinds else "result"
    from graphlib import TopologicalSorter, CycleError
    graph=TopologicalSorter()
    for src,dst in pairs:
        graph.add(dst,src)
    try:
        graph.prepare()
    except CycleError:
        problems.append("narrative cycle")
    if any((role != terminal and eid not in sources) or (role != "question" and eid not in targets)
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
        for _ in entities:
            before=dict(ranks)
            for edge in relations:
                src,dst=edge["src"],edge["dst"]
                if src in ranks and dst in ranks:
                    ranks[dst]=max(ranks[dst],ranks[src]+1)
            if before==ranks:
                break
        else:
            if entities:
                raise InputIssue("constraint_conflict","叙事步骤存在循环。")
    columns = max(ranks.values(), default=0) + 1
    feedback = [r for r in relations if route and r.get("feedback")]
    # Separate the outer feedback path from the inner one at both endpoints.
    upper_ids = set()
    if len(feedback) == 2:
        outer = min(feedback, key=lambda r: ranks[r["dst"]])
        upper_ids = {outer["src"], outer["dst"]}
    groups = {}
    for e in entities:
        groups.setdefault(ranks[e["id"]], []).append(e["id"])
    for group in groups.values():
        group.sort(key=lambda eid: eid not in upper_ids)
    jumps = {}
    lane_counts = {-1: 0, 1: 0}
    channels = {}
    for r in sorted(relations, key=lambda t: (not t.get("feedback"), ranks[t["dst"]] if t.get("feedback") else 0)):
        start, end = ranks.get(r["src"], 0), ranks.get(r["dst"], 0)
        if route and r.get("feedback"):
            side = -1 if r["src"] in upper_ids else 1
            jumps[r["id"]] = (side, lane_counts[side])
            lane_counts[side] += 1
            channels.setdefault((start, "out"), []).append(r["id"])
            channels.setdefault((end, "in"), []).append(r["id"])
            continue
        if end - start <= 1:
            continue
        row = groups[start].index(r["src"])
        side = 1 if row > (len(groups[start]) - 1) / 2 else -1
        jumps[r["id"]] = (side, lane_counts[side])
        lane_counts[side] += 1
        channels.setdefault((start, "out"), []).append(r["id"])
        channels.setdefault((end, "in"), []).append(r["id"])
    upper, lower = [7 * lane_counts[side] + (3 if lane_counts[side] else 0) for side in (-1, 1)]
    if route and any(r.get("feedback") for r in relations):
        x0 += 10
        x1 -= 10
    compact = not route and (len(groups.get(1, [])) >= 3 or any(
        a["kind"]=="row_procedure" for a in model.get("abstract_notes",[])))
    if compact:
        upper += 9
    wired = route and any(r.get("from_port") for r in relations)
    gap = (44 if wired else 18) if route else (9 if columns >= 5 else 15 if compact or columns == 4 else 25)
    width = (x1 - x0 - gap * (columns - 1)) / max(1, columns)
    if width <= 12:
        raise InputIssue("constraint_conflict", "指定画布无法容纳全部步骤。")
    typ = profile["type"]
    nodes = {}
    needed = 0
    quantities = {}
    if route:
        parallel = sum(1 for e in entities if ranks[e["id"]]==0)>1
        for node in entities:
            if node.get("device_id"):
                quantities.setdefault(node["id"],[]).append((node["id"],"ID "+node["device_id"]))
            if node.get("downstream_status")=="unknown":
                quantities.setdefault(node["id"],[]).append((node["id"],"Downstream unknown"))
            if node.get("phase"):
                quantities.setdefault(node["id"],[]).append((node["id"],f"Phase {node['phase_id']} · {node['phase']}"))
        for row in model.get("meta",{}).get("missing_parameters",[]):
            quantities.setdefault(row["entity"],[]).append((row["entity"],"Parameter incomplete"))
        for r in relations:
            if r.get("from_port"):
                for key,direction,port in (("src","OUT","from_port"),("dst","IN","to_port")):
                    quantities.setdefault(r[key],[]).append((r["id"],f"{r['id']} {direction} {r[port]}"))
        for n in model.get("numerics",[]):
            if n.get("role")=="parameter":
                quantities.setdefault(n["entity"],[]).append((n["id"],f"{n['parameter']}  {n['value']} {n['unit']}"))
    else:
        for n in model.get("numerics", []):
            prefix = "Reading  " if n.get("role")=="reading" and any(
                a["kind"]=="row_procedure" and a["entity"]==n["entity"] for a in model.get("abstract_notes",[])) else ""
            quantities.setdefault(n.get("entity"), []).append((n["id"],prefix+f"{n['value']} {n['unit']}"))
        for note in model.get("abstract_notes", []):
            if note["kind"]=="row_procedure":
                quantities.setdefault(note["entity"],[]).insert(0,(note["id"],note["label"]))
            if note["kind"]=="row_scope":
                quantities.setdefault(note["entity"],[]).append((note["id"],"Scope  "+note["label"]))
            if note["kind"] in ("scope", "row_condition"):
                quantities.setdefault(note["entity"], []).append((note["id"], note["label"]))
    for rank in range(columns):
        group = [e for e in entities if ranks[e["id"]] == rank]
        group.sort(key=lambda e: e["id"] not in upper_ids)
        plans = [engine.fit(e["label"], typ["entity"] * size_scale, width - (4 if not route and columns>=5 else 12), y1 - y0,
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
            # Pack short details side by side while retaining separate evidence IDs.
            if compact and rank == 1 and len(lines) >= 2 and len(lines)==len(quantities[entity["id"]]):
                packed = []
                row = []
                used = 0
                for line in lines:
                    span = engine.width(line["s"],line["size"])
                    if row and used + 5 + span > width - 10:
                        packed.append((row,used))
                        row,used = [],0
                    used += 5 if row else 0
                    row.append((line,used+span/2))
                    used += span
                packed.append((row,used))
                for row,used in packed:
                    for j,(line,center) in enumerate(row):
                        line["x_offset"] = center-used/2
                        line["height"] = max(e["height"] for e,_ in row) if j==0 else 0
            measures[entity["id"]] = lines
        heights = [max(32, plan["height"] + 22) + sum(s["height"] for s in measures[e["id"]])
                   for e, plan in zip(group, plans)]
        dense = compact and rank == 1
        padding = 3 if dense else 8
        if dense:
            heights = [max(14, plan["height"] + 5) + sum(s["height"] for s in measures[e["id"]])
                       for e,plan in zip(group,plans)]
        elif compact:
            heights = [max(n, 8*(len(groups[1])+1)) for n in heights]
        total = sum(heights) + padding * max(0, len(group) - 1)
        needed = max(needed, total + upper + lower)
        x, y = x0 + rank * (width + gap), (y0 + upper + y1 - lower - total) / 2
        for e, plan, height in zip(group, plans, heights):
            eid = e["id"]
            nodes[eid] = {"id": "n_" + eid, "cim": eid, "kind": e["kind"], "label": e["label"],
                          "heading": (("Node " if model.get("meta", {}).get("derived_order") else "ID " if parallel else "Step ") +
                                      str(e["order"])) if route else
                                     f"{chr(65 + ACTS.index(e['kind']))}  {e['kind'].title()}",
                          "x": x, "y": y, "w": width, "h": height,
                          "box": [x, y, x + width, y + height], "size": plan["size"],
                          "lines": plan["lines"], "measurements": measures[eid],
                          "overflow": plan["overflow"] or any(s["overflow"] for s in measures[eid])}
            if dense:
                del nodes[eid]["heading"]
            y += height + padding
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
        spacing = min(16 if wired else 9, node["h"] / (n + 1))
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
            if link.get("feedback"):
                # Use a free face of the destination, away from the forward fan-in.
                column = groups[ranks[link["dst"]]]
                if column[0 if side < 0 else -1] == link["dst"]:
                    slot = in_slots.index(e["cim"]) + 1
                    tx = d["x"] + d["w"] * slot / (len(in_slots)+1)
                    pts = pts[:3] + [(tx,lane), (tx,d["y"] if side < 0 else d["y"]+d["h"])]
        elif ex > sx:
            pts = [(sx, sy), (ex, ey)]
        else:
            continue
        if route and link.get("from_port"):
            # Mark the longest span, keeping the terminating arrow visible.
            a,b = max(zip(pts,pts[1:]),key=lambda pair: abs(pair[0][0]-pair[1][0]))
            e["wire"] = (link["id"],(a[0]+b[0])/2,(a[1]+b[1])/2)
        e["pts"] = [[round(x, 2), round(y, 2)] for x, y in pts]
    return {"nodes": list(nodes.values()), "edges": edges, "bands": [],
            "overflow": {"height": max(0, needed - (y1 - y0))}, "needed_height": needed}



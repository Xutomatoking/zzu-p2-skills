"""Source-ordered equipment routes and question / method / result summaries."""
from decimal import Decimal, InvalidOperation
import re

from . import cim, evidence, layout
from .records import records
from .reliability import InputIssue

ACTS = ("question", "method", "result", "conclusion")


def _passage_links(line, known=()):
    """Only accept complete, directional assertions. No adjacency inference."""
    typed = re.fullmatch(r"(物料|信号|回流|material|signal|return)\s*[:：]\s*(.+)",line,re.I)
    pattern = (r"→|->|←|<-|⇒|↔|发送信号|传输信号|信号(?:传送|发送|传输|送)(?:至|到|给)|流向|回流至|流入|汇入|"
               r"flows? from|returns? from|sends? (?:a |its )?signals? to")
    if not typed and not re.search(pattern,line,re.I):
        return []
    if re.search(r"←|<-|⇒|↔|不连接|断开|禁止|未连接|未向|不向|不会向|没有向|并未|未曾|不应|不能|可能|拟向|是否|不流|未流|不得|并非|(?:未|不|没有|拟|可)(?:将|把|回流|汇入)|\b(?:no|not|disconnected|may|might|could|if|never|unless)\b",line,re.I):
        raise InputIssue("constraint_conflict","连接含否定、推测或反向符号，请复核原句："+line[:100])
    if typed:
        names = [s.strip() for s in re.split(r"→|->",typed[2])]
        kind = "signal" if typed[1].lower() in ("信号","signal") else "flows_to"
        back = typed[1].lower() in ("回流","return")
        if len(names)<2 or (back and len(names)!=2):
            raise InputIssue("constraint_conflict","回流须单列，连接需包含源、箭头和目标。")
        return [(u,v,kind,back) for u,v in zip(names,names[1:])]
    substance = r"(?:水|水流|物料|液体|气体|样品|流体)"
    merge = re.fullmatch(substance+r"(?:从|由)(.+?)(?:分别|共同)?汇入(.+)",line)
    if merge:
        group = merge[1].strip()
        # Resolve conjunctions against already named devices. A name such as
        # 饱和器 is not a list. Ambiguous splits must not invent equipment.
        if group in known:
            starts = [group]
        else:
            splits = [(group[:m.start()].strip(),group[m.end():].strip())
                      for m in re.finditer("[和与]",group)]
            choices = [parts for parts in splits if all(s in known for s in parts)]
            if len(choices)>1 or (splits and not choices and "、" not in group):
                raise InputIssue("constraint_conflict","汇流的上游设备名称不唯一，请核对原句："+line[:100])
            starts = choices[0] if choices else [s.strip() for s in group.split("、")]
        return [(s,merge[2].strip(),"flows_to",False) for s in starts]
    returning = re.fullmatch(r"(.+?)(?:中的|内的)"+substance+r"回流至(.+)",line)
    if returning:
        return [(returning[1].strip(),returning[2].strip(),"flows_to",True)]
    match = re.fullmatch(substance+r"(?:从|由)(.+?)(分别)?(流向|流入|回流至)(.+)",line)
    if match:
        dests = re.split(r"[、与和]",match[4]) if match[2] else [match[4]]
        return [(match[1].strip(),v.strip(),"flows_to",match[3]=="回流至") for v in dests]
    match = re.fullmatch(r"(?:water|material|liquid|gas|fluid|sample)\s+(flows?|returns?) from (.+?) (?:to|into) (.+)",line,re.I)
    if match:
        starts = re.split(r"\s+and\s+",match[2],flags=re.I)
        ends = re.split(r"\s+and\s+",match[3],flags=re.I)
        if len(starts)>1 and (len(ends)>1 or any(s not in known for s in starts)):
            raise InputIssue("constraint_conflict","汇流与分支必须分别给出已确认的连接："+line[:100])
        return [(s.strip(),d.strip(),"flows_to",match[1].lower().startswith("return")) for s in starts for d in ends]
    match = (re.fullmatch(r"(.+?)向(.+?)(?:发送|传输)信号",line)
             or re.fullmatch(r"(.+?)(?:将|把)信号(?:传送|发送|传输|送)(?:至|到|给)(.+)",line)
             or re.fullmatch(r"(.+?) sends? (?:a |its )?signals? to (.+)",line,re.I))
    if match:
        return [(match[1].strip(),match[2].strip(),"signal",False)]
    raise InputIssue("constraint_conflict","未定位完整流向与类型，请逐句核对："+line[:100])


def _connections(line, known):
    """Split a *pair* of explicit socket references before assigning device identities."""
    links = _passage_links(line, known)
    if not links:
        return []
    refs = []
    for src, dst, kind, back in links:
        pair = [re.fullmatch(r"([^\[\]【】]+?)\s*(?:\[([^\[\]]+)\]|【([^【】]+)】)", p)
                for p in (src, dst)]
        if not any(re.search(r"[\[\]【】]", s) for s in (src, dst)):
            refs.append((src, dst, kind, back, {}))
            continue
        # Do not assign the same socket to an incoming and an outgoing connection
        # just because it occurred in the middle of a chain.
        if not all(pair) or len(links) != 1:
            raise InputIssue("constraint_conflict", "带端口的原句需逐线注明源和目标两端，不能从一端猜测另一端。")
        out, inp = ((m[2] or m[3]).strip() for m in pair)
        if not all(re.fullmatch(r"[\w.+\-一-龥]{1,24}", p) for p in (out, inp)):
            raise InputIssue("constraint_conflict", "端口号为空、过长或含有歧义符号。")
        refs.append((pair[0][1].strip(), pair[1][1].strip(), kind, back,
                     dict(from_port=out, to_port=inp)))
    return refs


def _route_parameters(model, materials):
    """Only complete scalar observations on an already named device. No derived steps."""
    known = {e.get("device_id", e["label"]): e["id"] for e in model["entities"]}
    quantity = r"([+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+−-]?\d+)?)"
    unit = r"((?:[μµmkMG]?(?:Hz|Pa|V|A|L|W)|°C|℃|K|rpm|r/min|[mμµ]?L/(?:s|min|h)|m³/h|ns|ms|[μµ]s|s|min|h|毫秒|秒|分钟|小时|摄氏度|伏|瓦|赫兹))"
    pattern = re.compile(r"(.+?)(?:\s*的\s*|\s+)(流量|压力|温度|转速|电压|电流|频率|延时|功率|容积|"
                         r"flow rate|pressure|temperature|voltage|current|frequency|delay|power|volume)"
                         r"\s*(?:为|是|=|is\s+|was\s+)\s*" + quantity + r"\s*" + unit, re.I)
    readings = {}
    for line, loc in _route_sentences(materials):
        m = pattern.fullmatch(line)
        if not m or m[1].strip() not in known:
            continue
        key = known[m[1].strip()], m[2]
        anchor = evidence.find(line, materials, prefer=loc, min_len=1)
        readings.setdefault(key, {})[m[3], m[4]] = anchor
    for (eid, parameter), values in readings.items():
        recorded = [(n["value"],n["unit"]) for n in model["numerics"]
                    if n["entity"] == eid and n.get("parameter") == parameter]
        if len(set(values).union(recorded)) > 1:
            model["meta"].setdefault("route_conflicts", []).append(
                dict(item=eid, reason="同一设备参数有不同读数，请逐项核对条件和原件。",
                     parameter=parameter, records=list(values.values())))
        elif not recorded:
            (value, u), anchor = next(iter(values.items()))
            model["numerics"].append(dict(id=f"P{len(model['numerics'])+1}", entity=eid,
                value=value, unit=u, parameter=parameter, role="parameter", source=anchor))


def _route_sentences(materials):
    for source in materials["sources"]:
        if source["kind"] not in ("text", "pdf", "docx", "xml"):
            continue
        for block in source["blocks"]:
            # Device identifiers frequently end in digits (e.g. P-02.). A
            # decimal point is followed by a digit, not a sentence boundary.
            for line in re.split(r"[\n;；。]|\.(?=\s|$)", block["text"]):
                if line.strip():
                    yield line.strip(), block["locator"]


def _supplement_route(model, materials):
    """Keep row identities and order. Only add independently documented links."""
    devices = {e.get("device_id", e["label"]): e for e in model["entities"]}
    edges = model["relations"]
    for line, locator in _route_sentences(materials):
        try:
            links = _connections(line, devices)
        except InputIssue as issue:
            model["meta"].setdefault("route_conflicts", []).append(dict(
                item="route", reason=str(issue), source=evidence.find(line, materials, prefer=locator, min_len=1)))
            continue
        if not links:
            continue
        anchor = evidence.find(line, materials, prefer=locator, min_len=1)
        # Treat a chain or split as one assertion. Never keep just its valid prefix.
        count = len(edges)
        for start, end, kind, back, ports in links:
            if start not in devices or end not in devices:
                reason = "补充连接的端点无法与设备表唯一对应"
                break
            src, dst = devices[start], devices[end]
            existing = [r for r in edges if r["src"] == src["id"] and r["dst"] == dst["id"]]
            if existing:
                if any(r["type"] == kind and bool(r.get("feedback")) == back and
                       all(r.get(k)==v for k,v in ports.items()) for r in existing):
                    continue
                reason = "补充连接的流类型或回流标记与已有连接冲突"
                break
            if (src["order"] == dst["order"] or (src["order"] > dst["order"]) != back
                    or src.get("downstream_status") == "terminal"
                    or (not back and src.get("phase_id", 0) > dst.get("phase_id", 0))):
                reason = "补充连接与步骤方向、阶段或终点声明冲突"
                break
            edge = dict(id=f"R{len(edges)+1}", src=src["id"], dst=dst["id"], type=kind, evidence=anchor, **ports)
            if back:
                edge["feedback"] = True
            edges.append(edge)
        else:
            continue
        del edges[count:]
        model["meta"].setdefault("route_conflicts", []).append(dict(
            item="route", reason=reason, source=anchor))


def text_route(materials):
    """Retain the actual sentence even when arrow notation and prose coexist."""
    model = cim.empty()
    labels, edges, returns = {}, [], []
    for line, locator in _route_sentences(materials):
        links = _connections(line, labels)
        if not links:
            continue
        anchor = evidence.find(line, materials, prefer=locator, min_len=1)
        for start,end,kind,back,ports in links:
            for name in (start,end):
                if (not name or len(name)>64 or
                        re.search(r"[?？、，,]|→|->|从.+至|流向|流入|回流至|\b(?:and|or|to|from)\b",name,re.I)):
                    raise InputIssue("constraint_conflict","端点不明确，请逐项列出连接："+line[:100])
                labels.setdefault(name,anchor)
            (returns if back else edges).append((start,end,kind,anchor,ports))
    if not edges:
        raise InputIssue("missing_input:route", "提供带前驱的表格，或逐条标明物料和信号的有向连接。")
    # The drawing order is derived, not an experimental step number quoted from the paper.
    ids = {}
    while len(ids) < len(labels):
        ready = [name for name in labels if name not in ids and
                 all(start in ids for start, end, _, _, _ in edges if end == name)]
        if not ready:
            raise InputIssue("constraint_conflict", "箭头形成环路，需从原记录确认回流边。")
        for name in ready:
            idx = len(ids) + 1
            ids[name] = f"E{idx}"
            model["entities"].append(dict(id=ids[name], label=name, kind="device", zone="main",
                                          order=idx, source=labels[name]))
    for idx, (start, end, kind, anchor, ports) in enumerate(edges, 1):
        model["relations"].append(dict(id=f"R{idx}", src=ids[start], dst=ids[end], type=kind, evidence=anchor, **ports))
    for start,end,kind,anchor,ports in returns:
        if any(r["src"]==ids[start] and r["dst"]==ids[end] for r in model["relations"]):
            raise InputIssue("constraint_conflict","回流与已列连接重复。")
        model["relations"].append(dict(id=f"R{len(model['relations'])+1}",src=ids[start],dst=ids[end],
                                       type=kind,feedback=True,evidence=anchor,**ports))
    occupied, pairs = set(), {}
    for r in model["relations"]:
        pair = r["src"], r["dst"]
        if pair in pairs and (not r.get("from_port") or None in pairs[pair] or r.get("from_port") in pairs[pair]):
            raise InputIssue("constraint_conflict","同一设备对的平行连接需分别标明不同端口。")
        pairs.setdefault(pair,set()).add(r.get("from_port"))
        if r.get("to_port"):
            target = r["dst"], r["to_port"]
            if target in occupied:
                raise InputIssue("constraint_conflict","同一设备的同一输入端口不能重复占用。")
            occupied.add(target)
    model["meta"]["derived_order"] = True
    if not step_sequence(model)["continuous"]:
        raise InputIssue("constraint_conflict", "检查重复或未连通的有向连接。")
    _route_status(model, materials)
    _route_parameters(model, materials)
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


_ACT_NAMES={"问题":"question","研究问题":"question","方法":"method","结果":"result",
            "核心结果":"result","结论":"conclusion"}


def _abstract_headers(materials,profile):
    """Recognise the source's headers without replacing a single cited cell."""
    columns=profile["columns"]
    optional={k:k for k in ("minutes","reading","value","unit","condition","procedure","scope")}
    headings=[set(b.get("cells",[])) for src in materials["sources"] for b in src["blocks"]
              if b.get("cells")]
    if not any(set(columns.values())<=h for h in headings) and any(
            {"阶段","标签","前驱"}<=h for h in headings):
        return (dict(act="阶段",label="标签",previous="前驱"),
                dict(minutes="分钟",reading="读数",value="数值",unit="单位",condition="条件",
                     procedure="测量方法",scope="适用范围"))
    return columns,optional


def _act(text):
    return _ACT_NAMES.get(text,text.lower())


def extract(materials, profile):
    model = cim.empty()
    route = profile["layout"]["grammar"] == "sequence"
    if not route:
        columns, optional = _abstract_headers(materials,profile)
    try:
        rows = list(route_rows(materials, profile) if route else
                    records(materials, columns, "predecessors", optional=optional))
    except InputIssue as issue:
        if route and issue.code == "missing_input:route" and _prose_material(materials):
            return text_route(materials)
        if issue.code != "missing_input:predecessors":
            raise
        columns = {k: v for k, v in columns.items() if k != "previous"}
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
        if any(_act(row["act"]) not in ACTS for row, _ in rows):
            raise InputIssue("constraint_conflict", "摘要表含有无法识别的叙事阶段。")
        if not any(row.get("previous") for row, _ in rows):
            model["meta"]["missing_predecessors"] = True
        rows.sort(key=lambda pair: ACTS.index(_act(pair[0]["act"])))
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
            kind = _act(row["act"])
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
        _supplement_route(model, materials)
        _route_parameters(model, materials)
        used=set()
        for edge in model["relations"]:
            if phases and not edge.get("feedback") and by_id[edge["src"]]["phase_id"]>by_id[edge["dst"]]["phase_id"]:
                raise InputIssue("constraint_conflict",f"{edge['id']} 逆阶段连接，须复核方向或标注回流。")
            if edge.get("to_port"):
                port=(edge["dst"],edge["to_port"])
                if port in used:
                    raise InputIssue("constraint_conflict",f"设备 {port[0]} 的输入端口 {port[1]} 被多条连接重复占用。")
                used.add(port)
    if route:
        check=step_sequence(model)
        if check["invalid_returns"]:
            err=check["invalid_returns"][0]
            hint="仅有信号边不能闭合物料回路。" if err["flow"]=="material" else ""
            raise InputIssue("constraint_conflict",f"回路 {err['src']} → {err['dst']} 未连接实际的上游设备。"+hint)
    if route and not check["known_graph_connected"]:
        raise InputIssue("constraint_conflict", "装置未连通。独立入口可留空前驱，但须通过材料明确给出的连接汇入同一网络。")
    if route:
        _route_status(model, materials)
    return model


_LENGTH_EXP = {"nm":-9, "µm":-6, "μm":-6, "mm":-3, "cm":-2, "m":0,
               "纳米":-9,"微米":-6, "毫米":-3, "厘米":-2, "米":0}
_THERMAL = {"°C","℃","°F","℉","K","摄氏度","华氏度"}


# SI prefixes are case-sensitive. Do not compare watts with watt-hours,
# or allow an unrecognized unit to change the dimension of the other arm.
_POWER_EXP={"µW":-6,"μW":-6,"mW":-3,"W":0,"kW":3,"MW":6,
            "微瓦":-6,"毫瓦":-3,"瓦":0,"千瓦":3,"兆瓦":6}


def _comparison_scale(units):
    if units <= _POWER_EXP.keys():
        return _POWER_EXP
    return _LENGTH_EXP


def _extreme_claim(label):
    """Only bind an unqualified extreme to a single, explicitly named arm."""
    degree = r"(longest|shortest|hottest|coldest|warmest|coolest|highest|lowest|largest|smallest|greatest|least)"
    metric = r"(?:reading|value|temperature|length|extension|displacement|power|power draw)"
    if not re.search(r"\b"+degree+r"\b|最[长短高低大小冷热]",re.sub(r"\bat least\b","",label,flags=re.I),re.I):
        return None
    if re.search(r"\b(?:not|no|never|may|might|possibly|could|likely|perhaps)\b|可能|不|未|并非|或许",label,re.I):
        return "", ""
    match = re.fullmatch(r"(.+?)\s+(?:is|was|has|had|shows?|showed|exhibits?|exhibited|recorded)"
                         r"\s+(?:the\s+)?"+degree+r"(?:\s+"+metric+r")?[。.]?",label,re.I)
    if match:
        return match[1].strip(), match[2].lower()
    match = re.fullmatch(r"(?:the\s+)?"+degree+r"\s+"+metric+
                         r"\s+(?:was|is)\s+(?:(?:observed|recorded|measured)\s+)?(?:for|in)\s+(.+?)[。.]?",label,re.I)
    if match:
        return match[2].strip(),match[1].lower()
    match = re.fullmatch(r"(.+?)\s*(?:的\s*)?(?:(?:读数|数值|温度|伸长量|长度|位移|功率|功耗)\s*)?最([长短高低大小冷热])[。.]?",label)
    if match:
        return match[1].strip(),match[2]
    return "", ""


def _aligned_readings(model):
    """Keep each input reading and show a common scale only for compatible units."""
    arms = {e["id"] for e in model["entities"] if e["kind"]=="method"}
    rows = [n for n in model.get("numerics",[]) if n.get("role")=="reading" and n["entity"] in arms]
    units = {n["unit"] for n in rows}
    scales=_comparison_scale(units)
    power=scales is _POWER_EXP
    basis,symbol=(0,"W") if power else (-3,"mm")
    if not (len(rows)==len(arms) and {r["entity"] for r in rows}==arms and
            units <= scales.keys() and len({scales[u] for u in units})>1):
        return {}
    out = {}
    for n in rows:
        value, unit = n["value"], n["unit"]
        original = f"{value} {unit}"
        t = Decimal(str(value).replace("−","-")).as_tuple()
        if not isinstance(t.exponent,int) or abs(t.exponent)>45 or len(t.digits)>45:
            return {}
        if scales[unit] == basis:
            out[n["id"]] = original
        else:
            common = Decimal((t.sign,t.digits,t.exponent+scales[unit]-basis))
            out[n["id"]] = f"{common:f} {symbol} = {original}"
    return out


def _length_difference(label):
    """Extract an explicit difference, preserving unit case and comparison order."""
    value=r"(?P<delta>\d+(?:\.\d+)?|\.\d+)\s*(?P<unit>[A-Za-zµμ]+|微米|毫米|厘米|米)"
    patterns=(
        rf"(?P<a>.+?)\s+(?:is|was)\s+{value}\s+(?P<op>longer|shorter)\s+than\s+(?P<b>.+?)",
        rf"(?P<a>.+?)\s+(?:is|was)\s+(?P<op>longer|shorter)\s+than\s+(?P<b>.+?)\s+by\s+{value}",
        rf"(?P<a>.+?)\s*比\s*(?P<b>.+?)\s*(?:更)?(?P<op>长|短)\s*{value}")
    for expr in patterns:
        m=re.fullmatch(expr+r"[。.，]?",label.strip(),re.I)
        if m:
            return (m['a'].strip(),m['b'].strip(),m['op'].lower() in ('longer','长'),
                    m['delta'],m['unit'])


def _relative_claim(label):
    """Return the measured numerator, reference arm, exact ratio and required dimension."""
    from fractions import Fraction
    value=r"(?P<n>\d+(?:\.\d+)?|\.\d+)"
    forms=(
        rf"(?P<a>.+?)\s+(?:is|was)\s+{value}\s*[%％]\s+(?P<change>longer|shorter|higher|lower|greater|less)\s+than\s+(?P<b>.+?)",
        rf"(?P<a>.+?)\s*比\s*(?P<b>.+?)\s*(?P<change>长|短|高|低|大|小)\s*{value}\s*[%％]",
        rf"(?P<a>.+?)\s+(?:is|was)\s+{value}\s*(?P<op>[%％]\s+of|times)\s+(?P<b>.+?)",
        rf"(?P<a>.+?)\s*是\s*(?P<b>.+?)\s*的\s*{value}\s*(?P<op>倍|[%％])")
    for pat in forms:
        m=re.fullmatch(pat+r"[。.]?",label.strip(),re.I)
        if m:
            amount=Fraction(Decimal(m["n"]))
            change=m.groupdict().get("change")
            if change:
                factor=1+(amount if change.lower() in ("longer","higher","greater","长","高","大") else -amount)/100
            else:
                factor=amount/100 if m["op"][0] in "%％" else amount
            return m["a"].strip(),m["b"].strip(),factor,(change or "").lower() in ("longer","shorter","长","短")


def _ordered_claim(label):
    """Return only explicit chains or short Chinese comparisons with both arms."""
    line=label.strip().rstrip("。.").strip()
    terms=re.split(r"\s*(>=|<=|≥|≤|[<>＝=＞＜])\s*",line)
    if len(terms)>=5:
        ops={"＞":">","＜":"<","＝":"="}
        return terms[::2],[ops.get(op,op) for op in terms[1::2]]
    match=re.fullmatch(r"(.+?)\s*比\s*(.+?)\s*(?:更|较)?([高低大小长短冷热])",line)
    if match:
        return [match[1].strip(),match[2].strip()],[match[3]]


def _check_ordered_claim(model, claim, arms, observations, parsed):
    """Check adjacent pairs using exact SI conversions. Never accept just a valid prefix."""
    names,ops=parsed
    lookup={}
    for arm in arms:
        lookup.setdefault(arm["label"].casefold(),[]).append(arm["id"])
    readings={}
    for reading in observations:
        readings.setdefault(reading["entity"],[]).append(reading)
    def failure(reason,index):
        return [dict(item=claim["id"],reason=reason,claim=claim["label"],source=claim["source"],
                     readings=observations,failed_pair=dict(index=index+1,left=names[index],
                     operator=ops[index],right=names[index+1]))]
    def context(k):
        return ([Decimal(n["value"]) for n in model["numerics"] if n["entity"]==k
                 and n.get("role")!="reading" and n["unit"]=="min"],
                [n["label"] for n in model.get("abstract_notes",[]) if n["entity"]==k
                 and n.get("kind") not in ("row_scope","row_procedure")],
                [n["label"] for n in model.get("abstract_notes",[]) if n["entity"]==k
                 and n.get("kind")=="row_procedure"])
    seen=set()
    for i,op in enumerate(ops):
        left,right=(lookup.get(s.casefold(),[]) for s in names[i:i+2])
        if len(left)!=1 or len(right)!=1 or right==left or right[0] in seen:
            return failure("comparison_wrong_arm",i)
        a,b=left[0],right[0]
        seen.add(a)
        if pair:=_condition_pair(model,a,b):
            return [dict(failure("comparison_context_mismatch",i)[0],**pair)]
        if context(a)!=context(b) or any(v and v!=ref for v,ref in zip(context(claim["id"]),context(a))):
            return failure("comparison_context_mismatch",i)
        if any(len(readings.get(k,()))!=1 for k in (a,b)):
            return failure("comparison_unresolved",i)
        pair=[readings[k][0] for k in (a,b)]
        units={n["unit"] for n in pair}
        scales=_comparison_scale(units)
        if ((len(units)!=1 and not units<=scales.keys())
                or (op in ("冷","热") and not units<=_THERMAL)
                or (op in ("长","短") and not units<=_LENGTH_EXP.keys())):
            return failure("comparison_unit_mismatch",i)
        def normalized(n):
            t=Decimal(str(n["value"]).replace("−","-")).as_tuple()
            return Decimal((t.sign,t.digits,t.exponent+scales.get(n["unit"],0)))
        x,y=map(normalized,pair)
        correct=(x==y if op=="=" else x>=y if op in ("≥",">=") else x<=y if op in ("≤","<=")
                 else x>y if op in (">","高","大","长","热") else x<y)
        if not correct:
            return failure("comparison_tied" if x==y else "comparison_contradicts_readings",i)
    return []


def comparison_issues(model, materials=None):
    """Check the stated result and any separately identified conclusion."""
    issues=_check_result(model,materials)
    conclusions=[e for e in model["entities"] if e["kind"]=="conclusion"]
    if len(conclusions)==1:
        # Preserve the conclusion's own source, time and condition. Exclude the
        # result only from the temporary claim selection, never from the graph.
        entities=[e for e in model["entities"] if e["kind"] not in ("result","conclusion")]
        entities.append(dict(conclusions[0],kind="result"))
        extra=_check_result(dict(model,entities=entities),materials)
        issues.extend(issue for issue in extra if issue not in issues)
    return issues


def _neighbor_paragraph(index,locator,step):
    """Adjacent prose paragraphs only. Never infer order from PDF geometry or locator text."""
    source,here=index[locator]
    if source.get("kind") not in {"text","docx"} or here.get("kind")!="para":
        return None
    blocks=source.get("blocks",[])
    for pos,item in enumerate(blocks):
        if item is here and 0<=pos+step<len(blocks):
            other=blocks[pos+step]
            if (other if step>0 else here).get("break_before"):
                return None
            if (other.get("page")==here.get("page") and other.get("kind")=="para"
                    and isinstance(here.get("idx"),int) and other.get("idx")==here["idx"]+step):
                return other
            break
    return None


def _parallel_conditions(measured,arms,materials):
    """Keep unique evidence per arm. Only compare arms named by each claim."""
    labels="|".join(re.escape(a["label"]) for a in arms)
    boundary=(r"[。！？；;!?]|\.(?!\d)|\b(?:but|while|whereas)\b|而|"
              r"[,，]\s*(?=(?:"+labels+r")\s*在)")
    blocks=evidence.block_index(materials)
    matched={}
    for arm in arms:
        rows=[n for n in measured if n["entity"]==arm["id"]]
        if len(rows)!=1:
            continue
        q=rows[0]
        src=q["source"]
        block=blocks[src["locator"]][1]["text"]
        start=src.get("char_start")
        if start is None:
            start=block.find(src["quote"])
        stop=start+len(src["quote"])
        label=r"(?<![A-Za-z0-9])"+re.escape(arm["label"])+r"(?![A-Za-z0-9])"
        reading=(r"(?<![A-Za-z0-9_.,+−-])"+re.escape(str(q["value"]))+r"\s*"+re.escape(q["unit"])
                 +r"(?![A-Za-z0-9²³⁰¹⁴-⁹⁺⁻]|[ \t]*[/／⁄∕·⋅*^])")
        hits=[]
        for m in re.finditer(reading,block,re.I):
            if m.start()<start or m.end()>stop:
                continue
            prefix=re.split(boundary,block[:m.start()],flags=re.I)[-1]
            subject=re.search(label,prefix,re.I)
            if not subject:
                continue
            tail=re.split(r"[。；;!?，,]|\.(?!\d)|\b(?:but|while|whereas|and)\b",block[m.end():],1,flags=re.I)[0]
            marker=re.fullmatch(r"\s+(on|under|at|in|after|with)\s+(.{1,70}?)\s*",tail,re.I)
            fields=[]
            if marker:
                # Retain each explicit qualifier, even after a comma or
                # conjunction. Stop before another subject or a new clause.
                rest=re.split(r"[。；;!?]|\.(?!\d)|\b(?:but|while|whereas)\b",block[m.end():],1,flags=re.I)[0]
                prep=r"(?:on|under|at|in|after|with)"
                parts=re.compile(r"(?:^|\s*,\s*(?:and\s+)?|\s+(?:and\s+)?)("+prep+r")\s+",re.I)
                markers=list(parts.finditer(rest.lstrip()))
                shift=len(rest)-len(rest.lstrip())
                for idx,part in enumerate(markers):
                    pos=shift+part.start(1)
                    end=shift+markers[idx+1].start() if idx+1<len(markers) else len(rest)
                    phrase=re.split(r"[,，]|\band\b",rest[pos:end],1,flags=re.I)[0].strip()
                    if (not re.fullmatch(prep+r"\s+.{1,70}",phrase,re.I)
                            or re.search(r"(?<![A-Za-z0-9])(?:"+labels+r")(?![A-Za-z0-9])",phrase,re.I)):
                        break
                    fields.append((part[1].lower(),phrase,m.end()+pos,src["locator"]))
                    if phrase!=rest[pos:end].strip():
                        break
            else:
                # Match each qualifier separately. Keep every offset in source coordinates.
                phrase_rx=r"在[^，,。；;！？]{1,32}?(?:条件下|环境下|上|下|中|内|后|时)(?=\s*(?:[,，]|测|记录|读数|照度|为|$))"
                def collect(text,base,locator=src["locator"]):
                    for field in re.finditer(phrase_rx,text):
                        fields.append(("在"+field[0][-1],field[0],base+field.start(),locator))
                    for field in re.finditer(r"(?:等待|持续|间隔)(?:时长|时间)?(?:为|是)?\s*(\d+(?:\.\d+)?\s*(?:毫秒|秒|分钟|小时|天))",text):
                        fields.append(("在后",field[1],base+field.start(1),locator))
                offset=m.start()-len(prefix)
                if not re.search(r"[,，]\s*(?:"+labels+r")",prefix[subject.end():]):
                    collect(prefix[subject.end():],offset+subject.end())
                if re.fullmatch(r"\s*(?:"+phrase_rx+r"\s*[,，]?\s*)+",prefix[:subject.start()]):
                    collect(prefix[:subject.start()],offset)
                # A protocol can also precede the measurement. Require the
                # arm's explicit label in both sentences, in the same source.
                if len(re.findall(labels,prefix))==1:
                    prior=block[:offset]
                    locator=src["locator"]
                    if not prior.strip():
                        prev=_neighbor_paragraph(blocks,locator,-1)
                        if prev:
                            prior,locator=prev["text"],prev["locator"]
                    protocol=re.search(r"(?:^|[。！？；;])\s*"+label+
                          r"\s*(?P<details>(?:在|等待|持续|间隔)[^。！？；;]{1,180})。\s*$",prior)
                    if protocol and not re.search(labels,protocol["details"]):
                        collect(protocol["details"],protocol.start("details"),locator)
                # Read the immediate continuation even when the editor cites
                # just the measurement. Keep offsets relative to its own paragraph.
                rest=block[m.end():]
                continuation=re.match(r"\s*。\s*",rest)
                if continuation and len(re.findall(labels,prefix))==1:
                    text=rest[continuation.end():]
                    base=m.end()+continuation.end()
                    locator=src["locator"]
                    if not text:
                        nxt=_neighbor_paragraph(blocks,locator,1)
                        if nxt:
                            text,base,locator=nxt["text"],0,nxt["locator"]
                    follow=re.match(r"\s*(?:该组|"+label+r")\s*(?P<details>(?:在|等待|持续|间隔)[^。！？；;]{1,180})(?=[。！？；;]|$)",text)
                    if follow and not re.search(labels,follow["details"]):
                        collect(follow["details"],base+follow.start("details"),locator)
            if fields:
                hits.append([(kind,dict(entity=arm["id"],locator=loc,quote=phrase,
                                       char_start=off,char_end=off+len(phrase))) for kind,phrase,off,loc in fields])
        if len(hits)==1:
            matched[arm["id"]]=hits[0]
    return matched


def _condition_pair(model,a,b):
    matched=model.get("source_conditions",{})
    def normalize(value):
        value=" ".join(value.casefold().split())
        value=re.sub(r"^(\w+) (?:the|a|an) ",r"\1 ",value)
        value=re.sub(r"^在(\d+(?:\.\d+)?\s*(?:毫秒|秒|分钟|小时|天))后$",r"\1",value)
        return re.sub(r"(?<![A-Za-z0-9_.])\d+(?:\.\d+)?",lambda m:format(Decimal(m[0]).normalize(),"f"),value)
    def scope(key):
        return {(kind,normalize(item["quote"])):item for kind,item in matched.get(key,[])}
    left,right=scope(a),scope(b)
    # Pair comparable dimensions before diagnosing a missing condition.
    xs=sorted(left.keys()-right.keys())
    ys=sorted(right.keys()-left.keys())
    if not xs and not ys:
        return {}
    for x in xs:
        for y in ys:
            if x[0]==y[0]:
                return dict(source_conditions=[left[x],right[y]])
    if xs and ys:
        return dict(source_conditions=[left[xs[0]],right[ys[0]]],condition_status="different_dimensions")
    return dict(source_conditions=[left[xs[0]] if xs else right[ys[0]]],
                missing_condition_for=b if xs else a,condition_status="incomplete")


def _check_result(model, materials=None):
    """Check explicit directional claims and extrema without guessing a comparison arm."""
    arms = [e for e in model["entities"] if e["kind"] == "method"]
    results = [e for e in model["entities"] if e["kind"] == "result"]
    if materials and _prose_material(materials):
        ids = {a["id"] for a in arms}
        quantities = visible_abstract_quantities(model,materials)
        measured = [n for n in quantities if n.get("entity") in ids and n["role"]=="reading"]
        if not measured:
            if len(results)==1 and (_relative_claim(results[0]["label"]) or _ordered_claim(results[0]["label"])):
                return [dict(item=results[0]["id"],reason="comparison_unresolved",claim=results[0]["label"],
                             source=results[0]["source"],readings=[])]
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
        contexts = [n for n in model.get("abstract_notes",[]) if n.get("kind") in {"row_condition","condition"}]
        if any(not abstract_note_supported(n,model,materials) for n in contexts):
            return [dict(item=e["id"],reason="comparison_context_mismatch",claim=e["label"],
                         source=e["source"],readings=measured) for e in results]
        # Different input order does not change the set of conditions.
        unique = {(n["entity"],n["label"].strip().casefold()): n for n in contexts if n["kind"]=="row_condition"}
        model = dict(model,numerics=quantities,abstract_notes=[dict(unique[k],label=k[1]) for k in sorted(unique)],
                     source_conditions=_parallel_conditions(measured,arms,materials))
    if len(results)==1 and (parsed:=_ordered_claim(results[0]["label"])):
        return _check_ordered_claim(model,results[0],arms,
            [n for n in model["numerics"] if n.get("role")=="reading"],parsed)
    readings = {n["entity"]: n for n in model["numerics"] if n.get("role") == "reading"}
    if len(arms) >= 2 and len(results) == 1 and readings:
        claim = results[0]
        label = claim["label"].strip()
        extreme = _extreme_claim(label)
        if extreme:
            name, direction = extreme
            maximize = direction in {"longest","highest","largest","greatest","hottest","warmest","长","高","大","热"}
            named = [a["id"] for a in arms if a["label"].casefold() == name.casefold()]
            ids = {a["id"] for a in arms}
            def scope_of(eid):
                return ([Decimal(n["value"]) for n in model["numerics"] if n["entity"]==eid
                         and n.get("role")!="reading" and n["unit"]=="min"],
                        [n["label"] for n in model.get("abstract_notes", []) if n["entity"]==eid
                         and n.get("kind")=="row_condition"],
                        [n["label"] for n in model.get("abstract_notes",[]) if n["entity"]==eid
                         and n.get("kind")=="row_procedure"])
            reason = "comparison_unresolved"
            if not name:
                reason = "comparison_unresolved"
            elif len(named)!=1:
                reason = "comparison_wrong_arm"
            elif any((pair:=_condition_pair(model,named[0],arm["id"])) for arm in arms):
                return [dict(item=claim["id"],reason="comparison_context_mismatch",claim=label,
                             source=claim["source"],readings=list(readings.values()),**pair)]
            elif any(scope_of(i)!=scope_of(named[0]) for i in ids) or any(
                    v and v!=ref for v,ref in zip(scope_of(claim["id"]),scope_of(named[0]))):
                reason = "comparison_context_mismatch"
            elif ids == set(readings):
                units = {n["unit"] for n in readings.values()}
                scales=_comparison_scale(units)
                if re.search(r"\bpower\b|功率|功耗",label,re.I) and not units<=_POWER_EXP.keys():
                    return [dict(item=claim["id"],reason="comparison_unit_mismatch",claim=label,
                                 source=claim["source"],readings=list(readings.values()))]
                if (re.search(r"\b(?:hottest|coldest|warmest|coolest|temperature)\b|温度|最[冷热]",label,re.I)
                        and not units<=_THERMAL):
                    return [dict(item=claim["id"],reason="comparison_unit_mismatch",claim=label,
                                 source=claim["source"],readings=list(readings.values()))]
                if (re.search(r"\b(?:longest|shortest|length|extension|displacement)\b|长度|伸长量|位移|最[长短]",label,re.I)
                        and not units<=_LENGTH_EXP.keys()):
                    return [dict(item=claim["id"],reason="comparison_unit_mismatch",claim=label,
                                 source=claim["source"],readings=list(readings.values()))]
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
    if len(arms) < 2 or len(results) != 1 or not readings:
        if len(results)==1 and _relative_claim(results[0]["label"]):
            return [dict(item=results[0]["id"],reason="comparison_unresolved",claim=results[0]["label"],
                         source=results[0]["source"],readings=list(readings.values()))]
        return []
    result = results[0]
    label = result["label"]
    relative=_relative_claim(label)
    delta=_length_difference(label)
    if relative:
        left,right,factor,length_only=relative
        arm_names=[arm["label"].casefold() for arm in arms]
        if (left.casefold()==right.casefold() or
                any(arm_names.count(v.casefold())!=1 for v in (left,right))):
            return [dict(item=result["id"],reason="comparison_wrong_arm",claim=label,
                         source=result["source"],readings=list(readings.values()))]
        # Bind both IDs through the existing pair validation and scope checks.
        label=f"{left} = {right}"
    if delta:
        left,right,longer,amount,unit=delta
        names={arm["label"].casefold() for arm in arms}
        if left.casefold() not in names or right.casefold() not in names:
            return [dict(item=result["id"],reason="comparison_wrong_arm",claim=label,
                         source=result["source"],readings=list(readings.values()))]
        label=f"{left} {'>' if longer else '<'} {right}"
    # Normalize only literal comparisons of two recorded groups for validation.
    # Retain the original wording in the figure and issue record.
    pair_ops={"不低于":"≥","不小于":"≥","不高于":"≤","不大于":"≤",
              "equals":"=","is equal to":"=","is not equal to":"≠"}
    literal=re.fullmatch(r"(.+?)\s*(不低于|不小于|不高于|不大于|\bis not equal to\b|\bis equal to\b|\bequals\b)\s*(.+?)[。.]?",label,re.I)
    # Negated strict comparisons include equality. Only accept two literal arm labels.
    inverse=re.fullmatch(r"(.+?)\s*(不超过|不及|\b(?:does|did) not exceed\b|"
                         r"\b(?:is|was) (?:not|no) (?:lower|smaller|shorter|less|higher|larger|longer|greater) than\b)\s*(.+?)[。.]?",label,re.I)
    if inverse:
        literal=inverse
        word=inverse[2].casefold()
        pair_ops[word]="<" if word=="不及" else ("≥" if re.search(r"\b(?:lower|smaller|shorter|less) than$",word) else "≤")
    equal_zh=re.fullmatch(r"(.+?)\s*[与和]\s*(.+?)\s*(不相等|相等)[。.]?",label)
    if literal or equal_zh:
        left,op,right=literal.groups() if literal else (equal_zh[1],"equals" if equal_zh[3]=="相等" else "is not equal to",equal_zh[2])
        names={arm["label"].casefold() for arm in arms}
        if not all(word.strip().casefold() in names for word in (left,right)):
            return [dict(item=result["id"],reason="comparison_wrong_arm",claim=label,
                         source=result["source"],readings=list(readings.values()))]
        label=f"{left.strip()} {pair_ops[op.lower()]} {right.strip()}"
    lower = re.search(r"\b(cooler|colder|lower|smaller|shorter|less)\b|更低|更冷|较小|更短|更小", label, re.I)
    higher = re.search(r"\b(hotter|warmer|higher|larger|longer|greater)\b|更高|更热|较大|更长|更大", label, re.I)
    # Parse two exact group names only. "A above threshold" is not a
    # measured pair unless the comparison group is explicitly identified.
    comparison=re.fullmatch(
        r"(.+?)\s*(?:(?:\b(?:is|was)\s+)?\b(above|below|exceeds?|exceeded)\b"
        r"|(>=|<=|!=|[<>≥≤=≠]|高于|低于|大于|小于))\s*(.+?)[.。]?",label,re.I)
    unresolved=re.search(r"\b(?:not|may|might|could|possibly)\s+(?:be\s+)?(?:above|below|exceed|cooler|colder|lower|smaller|shorter|less|hotter|warmer|higher|larger|longer|greater)\b"
                         r"|(?:不|未|可能)(?:高于|低于|大于|小于)",label,re.I)
    if comparison:
        operator=(comparison[2] or comparison[3]).lower()
        if operator in {"=","!=","≠"} and not any(
                e["label"].casefold() in (comparison[1].strip().casefold(),comparison[4].strip().casefold())
                for e in arms):
            return []
        lower=operator in ("below","<","低于","小于","≤","<=")
        higher=not lower
    if not (lower or higher or unresolved):
        return []
    reason = "comparison_unresolved"
    named = [e for e in arms if re.match(re.escape(e["label"]) + r"(?![A-Za-z0-9_])", label, re.I)]
    if comparison:
        named=[e for e in arms if e["label"].casefold()==comparison[1].strip().casefold()]
        if not named and not unresolved:
            reason="comparison_wrong_arm"
    if len(named) == 1 and not unresolved and not (lower and higher) and not re.search(r"\b(not|no|never)\b|不|未", label, re.I):
        a = named[0]["id"]
        def context(key):
            return ([Decimal(n["value"]) for n in model["numerics"] if n["entity"] == key
                     and n["unit"] == "min" and n.get("role") != "reading"],
                    [n["label"] for n in model.get("abstract_notes", []) if n["entity"] == key and n.get("kind") not in ("row_scope","row_procedure")],
                    [n["label"] for n in model.get("abstract_notes",[]) if n["entity"]==key and n.get("kind")=="row_procedure"])
        counterpart = re.search(r"\bthan\s+(.+?)\s*[.!。]?$", label, re.I)
        chinese = re.search(r"比(.+?)(?:更|较)[冷热高低长短大小]", label)
        target = counterpart or chinese
        if comparison:
            target = (None,comparison[4])
        scope = context(result["id"])
        # With three or more branches only an explicit comparator identifies the pair.
        candidates = [e["id"] for e in arms if e["id"] != a and
                      (not target or e["label"].casefold() == target[1].strip().casefold())]
        b = candidates[0] if len(candidates) == 1 else None
        if b is None:
            reason = "comparison_wrong_arm" if target and not candidates else "comparison_unresolved"
        elif pair:=_condition_pair(model,a,b):
            return [dict(item=result["id"],reason="comparison_context_mismatch",claim=result["label"],
                         source=result["source"],readings=list(readings.values()),
                         **pair)]
        elif context(a) != context(b) or any(v and v != ref for v,ref in zip(scope,context(a))):
            reason = "comparison_context_mismatch"
        elif a in readings and b in readings:
            # Decimal tuple shifts keep every digit, even for high precision inputs.
            units = {readings[k]["unit"] for k in (a,b)}
            scales=_comparison_scale(units)
            def normalized(k):
                n = readings[k]
                t = Decimal(n["value"].replace("−","-")).as_tuple()
                return Decimal((t.sign,t.digits,t.exponent+scales.get(n["unit"],0)))
            # An ordering of power or length readings cannot prove a temperature difference.
            thermal = re.search(r"\b(?:hotter|warmer|colder|cooler)\b|更热|更冷",result["label"],re.I)
            spatial = re.search(r"\b(?:longer|shorter)\b|更长|更短",result["label"],re.I)
            if ((thermal and not units<=_THERMAL) or (spatial and not units<=_LENGTH_EXP.keys())
                    or (relative and units & (_THERMAL-{"K"}))):
                return [dict(item=result["id"],reason="comparison_unit_mismatch",claim=result["label"],
                             source=result["source"],readings=list(readings.values()))]
            if len(units) == 1 or units <= scales.keys():
                x, y = normalized(a), normalized(b)
                outcome=(x < y if lower else x > y)
                if comparison:
                    outcome={"≤":x<=y,"<=":x<=y,"≥":x>=y,">=":x>=y,
                             "=":x==y,"!=":x!=y,"≠":x!=y}.get(operator,outcome)
                if relative:
                    from fractions import Fraction
                    if y<=0 or x<0 or factor<0 or (length_only and not units<=_LENGTH_EXP.keys()):
                        return [dict(item=result["id"],reason="comparison_unresolved",
                                     claim=result["label"],source=result["source"],readings=list(readings.values()))]
                    outcome=Fraction(x)==Fraction(y)*factor
                if outcome and delta:
                    from fractions import Fraction
                    lengths={**_LENGTH_EXP, "μm":-6, "µm":-6, "微米":-6}
                    if unit not in lengths or not units <= _LENGTH_EXP.keys():
                        return [dict(item=result["id"],reason="comparison_unit_mismatch",
                                     claim=result["label"],source=result["source"],readings=list(readings.values()))]
                    expected=Fraction(Decimal(amount))*Fraction(10)**lengths[unit]
                    outcome=abs(Fraction(x)-Fraction(y))==expected
                if outcome:
                    return []
                reason = "comparison_contradicts_readings"
    return [{"item": result["id"], "reason": reason, "claim": result["label"],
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
    # Material must have a physical route back to the origin. A signal
    # path is sufficient for control feedback, never for a material loop.
    reachable = {key: {key} for key in order}
    material = {key: {key} for key in order}
    for dst in order:
        for r in forward:
            src = r["src"]
            if r["dst"] == dst and src in reachable:
                reachable[dst].update(reachable[src])
                if r["flow"]=="material":
                    material[dst].update(material[src])
    bad_returns = []
    for link in returns:
        ancestors=material if link["flow"]=="material" else reachable
        if link["dst"] not in ancestors.get(link["src"],set()) or link["dst"]==link["src"]:
            bad_returns.append(dict(src=link["src"],dst=link["dst"],flow=link["flow"]))
    valid_returns = not bad_returns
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
            "feedback_count": len(returns), "invalid_returns":bad_returns, "derived_order": bool(model.get("meta", {}).get("derived_order")),
            "topology": ("linear" if chain and not returns else "branched") if continuous else "invalid"}


def read_wiring(svg_path, model):
    """Check exported arrows, socket text and order, separately on every device."""
    import xml.etree.ElementTree as ET
    labels, links, issues = {}, [], []
    try:
        tree = ET.parse(svg_path)
        elements = {el.get("data-el"):el for el in tree.iter() if el.get("data-el")}
        def points(item):
            return [tuple(map(float,p.split(","))) for p in elements[item].get("points","").split()]
        for edge in model["relations"]:
            if not edge.get("from_port"):
                continue
            rid = edge["id"]
            item = "e_"+rid
            line = points(item)
            signal = edge["type"] == "signal"
            ok = bool(elements[item].get("stroke-dasharray")) == signal
            if signal:
                end = line[-1]
                ok &= all(all(abs(float(elements[item+wing].get(c))-v)<.05
                              for c,v in zip(("x1","y1"),end)) for wing in ("_o1","_o2"))
            else:
                end = points(item+"_head")[0]
            ok &= elements[item+"_wire"].text == rid
            for side, point, port, role in (("src",line[0],"from_port","OUT"),("dst",end,"to_port","IN")):
                eid = edge[side]
                rect = elements["n_"+eid]
                x,y,w,h = (float(rect.get(c)) for c in ("x","y","width","height"))
                a,b = point
                ok &= x-.05<=a<=x+w+.05 and y-.05<=b<=y+h+.05 and min(
                    abs(a-x),abs(a-x-w),abs(b-y),abs(b-y-h))<=.05
                texts = sorted((el for k,el in elements.items() if k.startswith("n_"+eid+"_q")
                                and el.get("data-cim")==rid), key=lambda t:float(t.get("y")))
                words = " ".join(t.text or "" for t in texts)
                ok &= words == f"{rid} {role} {edge[port]}"
                if texts:
                    labels.setdefault((eid,role),[]).append(dict(
                        id=rid, socket=edge[port], tip=[a,b], baseline=float(texts[0].get("y"))))
            links.append(dict(id=rid,src=edge["src"],dst=edge["dst"],signal=signal,ok=ok))
        for (eid,role), rows in labels.items():
            rows.sort(key=lambda r:(r["tip"][1],r["tip"][0]))
            if any(l["baseline"] >= r["baseline"] for l,r in zip(rows,rows[1:])):
                issues.append(dict(device=eid,role=role,reason="port_order"))
    except (OSError,ET.ParseError,KeyError,IndexError,ValueError,TypeError) as exc:
        issues.append(dict(reason="wiring_not_readable",detail=str(exc)))
    return dict(ok=bool(links) and all(r["ok"] for r in links) and not issues,
                links=links,ports=[dict(device=eid,role=role,rows=rows)
                                   for (eid,role), rows in labels.items()],issues=issues)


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
    # A cited unit must not end inside a quotient, product or exponent (mm/s, N·m, cm²).
    unit_end = r"(?![A-Za-z0-9²³⁰¹⁴-⁹⁺⁻]|[ \t]*[/／⁄∕·⋅*^])"
    measures = r"(?<![A-Za-z0-9_,.+−-])(" + numeral + r")\s*" + re.escape(unit) + unit_end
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


def _condition_subjects(note,model,materials):
    """Do not advertise a branch-specific condition as a shared one."""
    if not _quoted_labels([note["label"]],note.get("source"),materials):
        return False
    arms = {e["id"]:e["label"] for e in model["entities"] if e["kind"]=="method"}
    def pattern(label):
        return r"(?<![A-Za-z0-9])"+re.escape(label)+r"(?![A-Za-z0-9])"
    attribute=pattern(note["label"])
    anchor=note["source"]
    block=evidence.block_index(materials)[anchor["locator"]][1]["text"]
    quote=anchor["quote"]
    start=anchor.get("char_start")
    if start is None:
        start=block.find(quote)
    if start<0 or block[start:start+len(quote)]!=quote:
        return False
    end=start+len(quote)
    # Re-read surrounding clauses even if the plan quotes only the condition.
    # Do not split decimal points, e.g. 1.5 mm.
    boundaries=r"[。！？；;!?]|\.(?!\d)|\b(?:while|whereas|but)\b|而"
    breaks=[(m.start(),m.end()) for m in re.finditer(boundaries,block,re.I)]
    hits=[]
    lo=0
    for hi,nxt in [*breaks,(len(block),len(block))]:
        clause=block[lo:hi]
        offset=lo
        lo=nxt
        if offset>=end or hi<=start:
            continue
        for match in re.finditer(attribute,clause,re.I):
            if offset+match.start()<start or offset+match.end()>end:
                continue
            if re.search(r"(?:\b(?:not|no|without|excluding)\s+(?:a\s+|the\s+)?|并非|未使用|不含|没有)\s*$",
                         clause[:match.start()],re.I):
                return False
            mentions=[(key,m) for key,label in arms.items() for m in re.finditer(pattern(label),clause,re.I)]
            names={key for key,m in mentions}
            if re.match(r"\s*该组",clause):
                # An anaphoric clause must never be treated as a global condition.
                preceding=block[:offset].rstrip()
                if not preceding:
                    neighbor=_neighbor_paragraph(evidence.block_index(materials),anchor["locator"],-1)
                    if not neighbor:
                        return False
                    preceding=neighbor["text"].rstrip()
                    # The previous paragraph must contain an actual reading
                    # for the inferred arm, not just a group name or heading.
                    if not any(n.get("source",{}).get("locator")==neighbor["locator"]
                               and n.get("entity")==note.get("entity")
                               and _prose_quantity(n,arms,materials) for n in model.get("numerics",[])):
                        return False
                if not preceding.endswith("。"):
                    return False
                prior=re.split(boundaries,preceding[:-1],flags=re.I)[-1]
                previous={k for k,v in arms.items() if re.search(pattern(v),prior,re.I)}
                if len(previous)!=1 or names:
                    return False
                names=previous
            if len(names)>1 and (re.search(r"\brespectively\b|分别",clause,re.I) or (
                    any(m.start()>=match.end() for _,m in mentions) and
                    any(m.end()<=match.start() for _,m in mentions))):
                return False
            hits.append(names)
    if note["kind"]=="row_condition":
        return note.get("entity") in arms and {note["entity"]} in hits
    return bool(hits) and all(not names or names==set(arms) for names in hits)


def abstract_note_supported(note, model, materials):
    labels = [note.get("label")]
    if not isinstance(labels[0], str) or not labels[0].strip() or len(labels[0]) > 80:
        return False
    if note.get("kind") in {"row_condition","row_scope","row_procedure"} and not _prose_material(materials):
        return evidence.verify(note.get("source"), materials)["ok"]
    if note.get("kind") in {"condition","row_condition"} and _prose_material(materials):
        return _condition_subjects(note,model,materials)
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
    accepted = [n for n in model["numerics"] if _prose_quantity(n, labels, materials)]
    arms = {e["id"] for e in model["entities"] if e["kind"]=="method"}
    primary = {n["entity"] for n in accepted if n["entity"] in arms and n["unit"]!="min"}
    # Keep elapsed time in the comparison scope. Durations alone can be the outcome.
    return [dict(n,role="duration" if n["unit"]=="min" and
                 (n["entity"] in primary or n["entity"] not in arms)
                 else "reading" if n["entity"] in arms else "context") for n in accepted]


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
    conflicts = reference.get("meta", {}).get("route_conflicts", [])
    if pending or model.get("meta",{}).get("missing_parameters") or unknown or conflicts:
        issues = [{"item":entry["entity"],"reason":"unknown_downstream"} for entry in unknown] + conflicts
        if not matched:
            issues.append({"item":"sequence","reason":"steps or links differ from source rows"})
        if pending or model.get("meta",{}).get("missing_parameters"):
            issues.append({"item":"parameter","reason":"missing or invalid value or unit"})
        return {"source_rows_match":matched,"missing_parameters":pending,"unknown_downstream":unknown,
                "route_conflicts":conflicts},issues
    return {"source_rows_match": matched}, ([] if matched else [
        {"item": profile["layout"]["grammar"], "reason": "steps or links differ from source rows"}])


def three_act(model, materials, profile):
    columns, optional = _abstract_headers(materials,profile)
    blocks = evidence.block_index(materials)
    labels = {e["id"]: e["label"] for e in model["entities"]}
    acts = {act: [] for act in ACTS[:3]}
    for entity in model["entities"]:
        source = entity.get("source") or {}
        src, block = blocks.get(source.get("locator"), ({}, {}))
        header = next((b.get("cells", []) for b in src.get("blocks", [])
                       if b.get("page") == block.get("page")), [])
        row = dict(zip(header, block.get("cells", [])))
        matched = (row.get(columns["label"]) == entity["label"] and
                   _act(row.get(columns["act"], "")) == entity["kind"] and
                   block.get("text") == source.get("quote"))
        minutes = row.get(optional["minutes"]) if matched else None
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
    def brief(e):
        if len(e["label"].split())<=6:
            return True
        # Comparison signs delimit arms and are not extra words. Retain the
        # six-word limit on the actual, explicitly named groups.
        if e["kind"] in ("result","conclusion") and (parsed:=_ordered_claim(e["label"])):
            if len(parsed[1])>=2 and sum(len(name.split()) for name in parsed[0])<=6:
                return True
        # A measured result may include one verified value and unit in addition
        # to its six words. Preserve both verbatim and still check rendered fit.
        delta=(_length_difference(e["label"]) or _relative_claim(e["label"])) if e["kind"] in ("result","conclusion") else None
        if not delta or len(e["label"].split())>8:
            return False
        arms=[a for a in entities if a["kind"]=="method"]
        ids={n["entity"] for n in model.get("numerics",[]) if n.get("role")=="reading"}
        names=[a["label"].casefold() for a in arms if a["id"] in ids]
        return (all(names.count(x.casefold())==1 for x in delta[:2]) and
                delta[0].casefold()!=delta[1].casefold() and not comparison_issues(model))
    if len(entities) > 8 or not all(brief(e) for e in entities):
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


def _segment_hits_box(a, b, box):
    """Clip a possibly diagonal route segment against the padded label box."""
    lo, hi = 0., 1.
    for p, q, low, high in zip(a, b, box[:2], box[2:]):
        if p == q:
            if not low <= p <= high:
                return False
            continue
        x, y = sorted(((low-p)/(q-p), (high-p)/(q-p)))
        lo, hi = max(lo, x), min(hi, y)
        if lo > hi:
            return False
    return True


def _wire_labels(edges, links, nodes, bounds):
    """Place port tags on the actual strokes without covering nearby connectors."""
    def overlap(a,b):
        return a[0] < b[2] and a[2] > b[0] and a[1] < b[3] and a[3] > b[1]

    def positions(edge):
        key = edge["cim"]
        # These dimensions match scene._edge_items, plus clearance for the stroke.
        hw, hh = (6 + 5*len(key))/2 + 1.5, 7
        segments = list(zip(edge["pts"],edge["pts"][1:]))
        segments.sort(key=lambda pair: -abs(pair[0][0]-pair[1][0]))
        for a,b in segments:
            for i in (0,-1,1,-2,2,-3,3,-4,4,-5,5,-6,6,-7,7,-8,8):
                t = .5 + .05*i
                x,y = (u+(v-u)*t for u,v in zip(a,b))
                box = (x-hw,y-hh,x+hw,y+hh)
                if (box[0]<bounds[0] or box[2]>bounds[2] or box[1]<bounds[1]-.01 or box[3]>bounds[3]+.01
                        or any(overlap(box,other) for other in occupied)):
                    continue
                if any(_segment_hits_box(u,v,box) for owner,u,v in strokes if owner!=key):
                    continue
                yield (key,x,y), box

    occupied = [n["box"] for n in nodes.values()]
    strokes = []
    for edge in edges:
        x,y = edge["pts"][-1]
        occupied.append((x-5.5,y-5.5,x+5.5,y+5.5))
        strokes.extend((edge["cim"],a,b) for a,b in zip(edge["pts"],edge["pts"][1:]))
    missing = []
    for edge in edges:
        if not links[edge["cim"]].get("from_port"):
            continue
        placement = next(positions(edge), None)
        if placement:
            edge["wire"],box = placement
            occupied.append(box)
        else:
            # Keep both port labels; withhold an illegible tag and fail panel fit.
            missing.append(edge["cim"])
    return missing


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
    # Prose has no fixed vertical order. Keep parallel branches close to their
    # predecessors so a later merge need not cut across a separate signal.
    if route and model.get("meta", {}).get("derived_order") and not upper_ids:
        for rank in range(1, columns):
            rows = {eid:i for i,eid in enumerate(groups[rank-1])}
            def center(eid):
                incoming = [rows[r["src"]] for r in relations
                            if r["dst"] == eid and r["src"] in rows and not r.get("feedback")]
                return sum(incoming)/len(incoming) if incoming else len(rows)
            groups[rank].sort(key=center)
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
    wired = route and any(r.get("from_port") for r in relations)
    pitch, inset = (15, 7) if wired else (7, 3)
    upper, lower = [pitch * lane_counts[side] + (inset if lane_counts[side] else 0) for side in (-1, 1)]
    if route and any(r.get("feedback") for r in relations):
        x0 += 10
        x1 -= 10
    compact = not route and (len(groups.get(1, [])) >= 3 or any(
        a["kind"]=="row_procedure" for a in model.get("abstract_notes",[])))
    if compact:
        upper += 9
    gap = (44 if wired else 18) if route else (9 if columns >= 5 else 15 if compact or columns == 4 else 25)
    if wired and columns > 1 and any(len(group)>1 for group in groups.values()):
        # Extra space for badge placement on steep fan-in and fan-out lines.
        gap = max(gap,min(58,(x1-x0-74*columns)/(columns-1)))
    width = (x1 - x0 - gap * (columns - 1)) / max(1, columns)
    if width <= 12:
        raise InputIssue("constraint_conflict", "指定画布无法容纳全部步骤。")
    widths = [width] * columns
    # Give the middle column room for label + reading and a second line
    # of procedure / time / condition, retaining one source ID per field.
    power_table = (compact and columns==3 and len(groups.get(1, []))==3 and
                   any(n.get("unit") in _POWER_EXP for n in model.get("numerics",[])) and
                   bool(_aligned_readings(model)))
    table = compact and columns in (3,4) and (len(groups.get(1, [])) >= 4 or power_table)
    if table:
        transfer = min(width * .2, max(0, width - 60))
        if columns==3:
            widths = [width-transfer, width+2*transfer, width-transfer]
        else:
            transfer=min(width*.19,max(0,width-55))
            widths = [width-transfer,width+3*transfer,width-transfer,width-transfer]
    typ = profile["type"]
    nodes = {}
    needed = 0
    quantities = {}
    if route:
        parallel = any(len(group)>1 for group in groups.values())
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
        aligned = _aligned_readings(model) if table else {}
        if aligned:
            widest = max(engine.width(e["label"],max(6, typ["entity"] * size_scale))
                         for e in entities if e["kind"]=="method")
            if widest + max(engine.width(v,max(typ["note"],6)) for v in aligned.values()) + 19 > widths[1]:
                aligned = {}
        for n in model.get("numerics", []):
            prefix = "Reading  " if n.get("role")=="reading" and any(
                a["kind"]=="row_procedure" and a["entity"]==n["entity"] for a in model.get("abstract_notes",[])) else ""
            if n.get("role")=="duration" and not table:
                prefix="Time  "
            quantities.setdefault(n.get("entity"), []).append((n["id"],aligned.get(n["id"],prefix+f"{n['value']} {n['unit']}")))
        for note in model.get("abstract_notes", []):
            if note["kind"]=="row_procedure":
                quantities.setdefault(note["entity"],[]).insert(0,(note["id"],note["label"]))
            if note["kind"]=="row_scope":
                quantities.setdefault(note["entity"],[]).append((note["id"],"Scope  "+note["label"]))
            if note["kind"] in ("scope", "row_condition"):
                quantities.setdefault(note["entity"], []).append((note["id"], note["label"]))
    readings = {n["id"] for n in model.get("numerics", []) if n.get("role") == "reading"}
    for rank in range(columns):
        width = widths[rank]
        group = [e for e in entities if ranks[e["id"]] == rank]
        group.sort(key=lambda e: groups[rank].index(e["id"]))
        label_size = max(6 if table else 0, typ["entity"] * size_scale)
        plans = [engine.fit(e["label"], label_size, width - (4 if not route and columns>=5 else 12), y1 - y0,
                            min_pt=typ["min_pt"]) for e in group]
        measures = {}
        for entity, plan in zip(group, plans):
            review = entity.get("_review")
            if review and review[0]==entity["label"]:
                parts = [line for t in review for line in engine.wrap(t,plan["size"],width-12)]
                widest = max(engine.width(t,plan["size"]) for t in parts)
                height = len(parts)*engine.line_height(plan["size"],1.28)
                if widest<=width-12 and height<=y1-y0:
                    plan.update(lines=parts,width=widest,height=height)
            lines = []
            for item_id, text in quantities.get(entity["id"], []):
                note = max(typ["note"], 6)
                detail = engine.fit(text, note, width - 10, y1 - y0, min_pt=typ["min_pt"])
                if route and len(detail["lines"]) > 1:
                    # Keep port identifiers and compound units such as L/min intact.
                    single = engine.fit(text, note, width-10, engine.line_height(note), min_pt=typ["min_pt"])
                    if not single["overflow"]:
                        detail = single
                    elif "  " in text:
                        name, value = text.rsplit("  ", 1)
                        if max(engine.width(s,note) for s in (name,value)) <= width-10:
                            detail = dict(lines=[name,value], size=note, overflow=False)
                lines.extend({"id": item_id, "s": s, "size": detail["size"],
                              "height": engine.line_height(detail["size"]),
                              "overflow": detail["overflow"]} for s in detail["lines"])
            # Pack short details side by side while retaining separate evidence IDs.
            if compact and rank == 1 and len(lines) >= 2 and len(lines)==len(quantities[entity["id"]]):
                if table and len(plan["lines"]) == 1:
                    reading = [s for s in lines if s["id"] in readings]
                    if len(reading) == 1:
                        value = reading[0]
                        a = engine.width(plan["lines"][0], plan["size"])
                        b = engine.width(value["s"], value["size"])
                        if a + b + 7 <= width - 10:
                            plan["label_offset"] = -(b + 7) / 2
                            value.update(beside_label=True, x_offset=(a + 7) / 2, height=0)
                packed = []  # one source key per displayed value
                row = []
                used = 0
                for line in lines:
                    if line.get("beside_label"):
                        continue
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
            if table and len(group) >= 6:
                padding = 2
            heights = [max(10 if table else 14, plan["height"] + (3 if table else 5)) + sum(s["height"] for s in measures[e["id"]])
                       for e,plan in zip(group,plans)]
        elif compact:
            heights = [max(n, 8*(len(groups[1])+1)) for n in heights]
        total = sum(heights) + padding * max(0, len(group) - 1)
        needed = max(needed, total + upper + lower)
        x, y = x0 + sum(widths[:rank]) + rank * gap, (y0 + upper + y1 - lower - total) / 2
        for e, plan, height in zip(group, plans, heights):
            eid = e["id"]
            nodes[eid] = {"id": "n_" + eid, "cim": eid, "kind": e["kind"], "label": e["label"],
                          "heading": (("Node " if model.get("meta", {}).get("derived_order") else
                                      "Record " if parallel and e.get("device_id") else
                                      "ID " if parallel else "Step ") +
                                      str(e["order"])) if route else
                                     f"{chr(65 + ACTS.index(e['kind']))}  {e['kind'].title()}",
                          "x": x, "y": y, "w": width, "h": height,
                          "box": [x, y, x + width, y + height], "size": plan["size"],
                          "lines": plan["lines"], "measurements": measures[eid],
                          "overflow": plan["overflow"] or any(s["overflow"] for s in measures[eid])}
            if dense:
                del nodes[eid]["heading"]
                if "label_offset" in plan:
                    nodes[eid]["label_offset"] = plan["label_offset"]
            y += height + padding
    if not route and table:
        cards=[n for n in nodes.values() if any(q.get("beside_label") for q in n["measurements"])]
        if len(cards)>=2:
            name=max(engine.width(n["lines"][0],n["size"]) for n in cards)
            value=max(engine.width(q["s"],q["size"]) for n in cards
                      for q in n["measurements"] if q.get("beside_label"))
            if name+value+9<=min(n["w"] for n in cards)-10:
                for n in cards:
                    a=engine.width(n["lines"][0],n["size"])
                    n["label_offset"]=(a-name-value-9)/2
                    for q in n["measurements"]:
                        if q.get("beside_label"):
                            q["x_offset"]=(name-value+9+engine.width(q["s"],q["size"]))/2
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
            lane = y0 + inset + pitch * index if side < 0 else y1 - inset - pitch * index
            if route:
                # Keep return tracks outside the entire node envelope, preserving their order.
                room = max(24, pitch*1.5) + pitch*(lane_counts[side]-1-index)
                if side<0:
                    lane=max(lane, min(n["y"] for n in nodes.values())-room)
                else:
                    lane=min(lane, max(n["y"]+n["h"] for n in nodes.values())+room)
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
        e["pts"] = [[round(x, 2), round(y, 2)] for x, y in pts]
    if wired:
        # Text follows the actual terminal, including top and bottom return sockets.
        # A late record may physically enter above an earlier one. Never change the
        # record IDs, port names or evidence just to make the numbers consecutive.
        terminals = {}
        for ed in edges:
            rel = links[ed["cim"]]
            if not rel.get("from_port"):
                continue
            for side, point in (("src",ed["pts"][0]), ("dst",ed["pts"][-1])):
                terminals[rel[side], rel["id"]] = point[1], point[0]
        for eid, node in nodes.items():
            lines = node["measurements"]
            positions = [j for j,line in enumerate(lines) if (eid,line["id"]) in terminals]
            ordered = sorted((lines[j] for j in positions), key=lambda line:terminals[eid,line["id"]])
            for j, line in zip(positions, ordered):
                lines[j] = line
    overflow = {"height": max(0, needed - (y1 - y0))}
    if wired:
        missing = _wire_labels(edges, links, nodes, rect)
        if missing:
            overflow.update(width=1, unresolved_wire_labels=missing)
    return {"nodes": list(nodes.values()), "edges": edges, "bands": [],
            "overflow": overflow, "needed_height": needed}



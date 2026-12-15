"""P1 component lists and ordered assemblies. Statements are verified against the source."""
import re
from collections import defaultdict
import xml.etree.ElementTree as ET

from kernel import cim, layout
from kernel.scene import _rect_item, _text_item, _edge_items

# An optional identifier belongs only to the complete noun immediately before it.
_CODE = r"[A-Za-z][A-Za-z0-9_-]{0,25}"
_CHINESE = r"(?:电源|[\u4e00-\u9fff]{1,18}(?:系统|组件|模块|单元|电路|通道|支路|终端|装置|平台|阵列|接口|电源|开关|机构|仪|计|器|机|镜|站|板|槽|箱|泵|阀|管|屏|端|台|架|片|层|卡))"
_DECL = re.compile(rf"({_CHINESE})(?:\s*[（(]({_CODE})[)）])?")
_SCALAR = re.compile(r"(.+?)\s*的\s*(延时|延迟|时延|读数|宽度|高度|直径|长度|体积|质量|"
                     r"功率|额定功率|电压|电流|频率|采样率|采样频率|焦距|分辨率|温度|转速|压力|流量|容量)"
                     r"\s*(?:为|是|=)\s*([+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+−-]?\d+)?)\s*"
                     r"(ns|us|[μµ]s|ms|s|min|h|毫秒|秒|分钟|小时|mg|g|kg|mL|L|[μµ]L|%|°C|[kKMGT]i?B|"
                     r"[mμµ]?[AV]|[mkMμµ]?W|[kMG]?Hz|nm|mm|[μµ]m|cm|m|[kM]?Pa|rpm|m?L/(?:s|min)|毫米|厘米|米)")
_UNSUPPORTED = re.compile(r"否|或|不|未|无(?!线)|可能|拟|考虑|假设|据称|如果|若|仅当|尚|可选|是否|推测|建议|预计|例如|以及其他|等$|[?？]|[不未]含")


_BULLET = re.compile(r"^(?:[-*•]\s+|(?:[（(]\d+[)）]|\d+[、)）．]|\d+\.(?!\d)|[①-⑳])\s*)")
_ORDER = r"(?:采集|处理|传输|测量|记录|工作|执行|信号|数据|先后)?(?:顺序|流程)\s*[:：]"
_MEMBER = rf"(?:{_CHINESE}(?:\s*[（(]{_CODE}[)）])?|{_CODE})"
_BEFORE = re.compile(rf"({_MEMBER})\s*在\s*({_MEMBER})\s*之前")
_SIMPLE = re.compile(rf"{_MEMBER}\s*先于\s*{_MEMBER}")


def _clauses(line):
    # Split complete independent orders only. A comma in a component list
    # does not convey direction. All derived clauses cite the whole record.
    if _UNSUPPORTED.search(line) or "分别" in line:
        return [line]
    parts = re.split(r"\s*[,，、]\s*", line)
    if len(parts)>1:
        # Accept only complete quantities. The omitted subject of a second
        # parameter refers to its single explicit device in this same record.
        resolved = []
        subject = None
        for part in parts:
            direct = _SCALAR.fullmatch(part)
            if direct and re.fullmatch(_MEMBER, direct[1]):
                subject = direct[1]
                resolved.append(part)
            elif subject and _SCALAR.fullmatch(subject+"的"+part) and "的" not in part:
                resolved.append(subject+"的"+part)
            else:
                break
        else:
            return resolved
        order = re.match(_ORDER, line)
        if all(re.match(_ORDER, p) or _BEFORE.fullmatch(p) or _SIMPLE.fullmatch(p) for p in parts):
            return parts
        if order and all(re.search(r"→|->", p) for p in parts):
            return [p if re.match(_ORDER, p) else order[0]+p for p in parts]
    return [line]


def _module_records(materials):
    """Preserve exact contiguous evidence even when the order header wraps."""
    blocks = {(s["source_id"],b["locator"]):b["text"]
              for s in materials.get("sources",[]) for b in s.get("blocks",[])}
    continuation = None
    for text, anchor in cim._sentence_records(materials):
        # Join a wrapped header/list within this sentence and block only.
        # Split using offsets into the original, including intervening newlines.
        start=0
        for sep in re.finditer(r"[\n;]|\Z",text):
            raw=text[start:sep.start()]
            line=_BULLET.sub("",raw.strip())
            if sep[0]=="\n" and (re.fullmatch(_ORDER,line) or
                    re.search(r"(?:包含|包括)\s*[:：]?$|(?:→|->|、)$",line)):
                continue
            pos=anchor["char_start"]+start+len(raw)-len(raw.lstrip())
            start=sep.end()
            if not line:
                continue
            quote=raw.strip()
            ref=dict(anchor,char_start=pos,char_end=pos+len(quote),quote=quote)
            normalized=re.sub(r"\s*\n\s*", " ", line).rstrip("。；.").strip()
            # Chinese semicolons split sentences upstream. Carry an order
            # header across one adjacent separator only, within its own block.
            loc=(ref["source_id"],ref["locator"])
            body=blocks[loc]
            if continuation:
                key,begin,stop,header=continuation
                if (loc==key and re.fullmatch(r"\s*[;；]\s*",body[stop:pos])
                        and re.fullmatch(rf"{_MEMBER}(?:\s*(?:→|->)\s*{_MEMBER})+",normalized)):
                    normalized=header+normalized
                    ref=dict(ref,char_start=begin,quote=body[begin:ref["char_end"]])
            continuation=None
            clauses=_clauses(normalized)
            header=re.match(_ORDER,normalized)
            if (header and not _UNSUPPORTED.search(normalized) and
                    all(re.fullmatch(_ORDER+rf"\s*{_MEMBER}(?:\s*(?:→|->)\s*{_MEMBER})+",v)
                        for v in clauses)):
                continuation=(loc,ref["char_start"],ref["char_end"]-int(quote.endswith("；")),header[0])
            for clause in clauses:
                yield clause,ref


def extract(materials, profile):
    """A closed, explicit component list can name a component just once."""
    records = list(_module_records(materials))
    rows, readings, pending = [], [], []
    decl, alias, original = {}, {}, {}
    for text, anchor in records:
        line = text.rstrip("。；.").strip()
        claim = re.fullmatch(r"(.+?)\s*(包含|包括|先于)\s*[:：]?\s*(.+)", line)
        before = _BEFORE.fullmatch(line)
        composition = re.fullmatch(r"(.+?)\s*(由)\s*(.+?)\s*(?:组成|构成)",line)
        ordered = re.fullmatch(_ORDER+r"\s*(.+)",line)
        through = re.fullmatch(r"(?:信号|数据|样品|光线)依次(?:经过|通过|流经)(.+)",line)
        if claim or composition or ordered or through or before:
            if (_UNSUPPORTED.search(line) or "分别" in line or
                    ((before or (claim and claim[2]=="先于")) and re.search(r"以及|(?<!饱)[和与]",line))):
                pending.append(anchor)
                continue
            if before:
                verb = "先于"
                names = list(before.groups())
            elif ordered or through:
                verb = "先于"
                parts = re.split(r"→|->",ordered[1]) if ordered else re.split(r"[,，、]|以及|(?<!饱)[和与]",through[1])
                names=[p.strip() for p in parts]
            else:
                raw, verb, rest = (claim or composition).groups()
                children = [t.strip() for t in re.split(r"[,，、]|以及|(?<!饱)[和与]", rest)]
                names = [raw] + children
            if len(names)<2 or (claim and verb=="先于" and len(names)!=2):
                pending.append(anchor)
                continue
            definitions = []
            for name in names:
                m = _DECL.fullmatch(name)
                if m:
                    definitions.append((name,m[1],m[2]))
                elif not (re.fullmatch(_CODE,name) and (name.isupper() or any(c.isdigit() for c in name))):
                    break
            else:
                for spelling, full, code in definitions:
                    if (code and (alias.setdefault(code,full)!=full or decl.get(full,code)!=code)):
                        return None
                    decl[full] = code or decl.get(full)
                    if code or full not in original:
                        original[full] = spelling, anchor
                rows.append((names,verb,anchor))
                continue
            pending.append(anchor)
        elif m := _SCALAR.fullmatch(line):
            readings.append((m,anchor))
        elif re.search("包含|包括|先于|组成|构成|依次|→|->|顺序|流程[:：]|之前|之后|早于|晚于|后于|(?:频率|功率|延时|增益|焦距|采样率|电压|读数|温度).*[0-9]", line):
            pending.append(anchor)
    if not decl or not rows:
        return None
    model = cim.empty()
    model["meta"].update(producer="named_modules", profile="p1")
    model["uncertainty"] = []
    ids, seen = {}, set()

    def resolve(name):
        d = _DECL.fullmatch(name)
        return d[1] if d else alias.get(name,name)

    for names, verb, anchor in rows:
        resolved = [resolve(name) for name in names]
        if len(set(resolved)) < len(resolved):
            pending.append(anchor)
            continue
        for key in resolved:
            if key not in ids:
                eid = ids[key] = f"E{len(ids)+1}"
                spelling, source = original.get(key,(key,anchor))
                model["entities"].append(dict(id=eid, label=spelling, kind="entity", zone="main",
                    source=source, evidence_state="anchored"))
        for idx,tail in enumerate(resolved[1:]):
            role = "precedes" if verb=="先于" else "contains"
            pair = ids[resolved[idx if role=="precedes" else 0]], ids[tail], role
            if pair in seen:
                continue
            seen.add(pair)
            model["relations"].append(dict(id=f"R{len(seen)}", src=pair[0], dst=pair[1], type=role,
                verb=verb, evidence=anchor, quote=anchor["quote"], confidence="verified", evidence_state="anchored"))
    if not ids or len(ids) > profile.get("cim",{}).get("max_entities",14):
        return None
    values = defaultdict(dict)
    for m, anchor in readings:
        key = resolve(m[1])
        ref = _DECL.fullmatch(m[1])
        if key not in ids or (ref and ref[2] and alias.get(ref[2])!=key):
            pending.append(anchor)
            continue
        values[ids[key],m[2]][m[3],m[4]] = m,anchor
    for (eid, role), choices in values.items():
        if len(choices)>1:
            pending.extend(a for m,a in choices.values())
            continue
        (m,anchor), = choices.values()
        model["numerics"].append(dict(id=f"N{len(model['numerics'])+1}", entity=eid,
            value=m[3], unit=m[4], parameter=role, source=anchor, evidence_state="anchored",
            display_text=m[0][m.start(3):m.end(4)]))
    cim._quarantine_order_cycles(model, records)
    for anchor in pending:
        model["uncertainty"].append(dict(reason="module_record_needs_review", evidence=anchor))
    return model


def _families(model):
    """Use enclosing frames only for a tree whose displayed rows are independent paths."""
    labels = {e["id"]:e["label"] for e in model["entities"]}
    children, parent, sequence, previous = defaultdict(list), {}, {}, {}
    for r in model["relations"]:
        a,b = r["src"], r["dst"]
        if r["type"]=="contains" and b not in parent:
            children[a].append(b)
            parent[b] = r
        elif r["type"]=="precedes" and a not in sequence and b not in previous:
            sequence[a] = r
            previous[b] = a
        else:
            return
    roots = [key for key in labels if key not in parent]
    if len(roots)!=1 or not children or any(n.get("entity") in children for n in model["numerics"]):
        return
    root = roots[0]
    leaves = set(labels)-set(children)
    if not (set(sequence) | set(previous)) <= leaves:
        return
    flat = len(children)==1
    groups = [root] if flat else children[root]
    uneven = not flat and (set(groups)!=set(children)-{root} or any(
            child not in leaves for group in groups for child in children[group]))
    paths = []
    if not sequence and not uneven:
        paths = [list(children[g]) for g in groups]
    else:
        for start in labels:
            if start in leaves and start not in previous:
                path = [start]
                while path[-1] in sequence:
                    tail = sequence[path[-1]]["dst"]
                    if tail in path:
                        return
                    path.append(tail)
                paths.append(path)
        # Mixed isolated and ordered members require the more general graph layout.
        if not paths or set().union(*map(set,paths))!=leaves:
            return
    if uneven:
        # Order chains by the first declared leaf of each path. A lone
        # component stays disconnected even if it is adjacent to a chain.
        order=[key for path in sorted(paths,key=lambda p:-len(p)) for key in path]
        ancestors={}
        for key in order:
            trail=[]
            node=key
            while node!=root:
                if node not in parent or parent[node]["src"] in trail:
                    return
                node=parent[node]["src"]
                trail.append(node)
            ancestors[key]=tuple(reversed(trail[:-1]))
        # A rectangle cannot enclose two disjoint intervals without also
        # claiming their intervening leaves. Fall back on those inputs.
        for owner in set(children)-{root}:
            members=[i for i,key in enumerate(order) if owner in ancestors[key]]
            if not members or members[-1]-members[0]+1!=len(members):
                return
        return root,False,[[(root,order)]],sequence,parent,labels,ancestors
    # Several independent chains can share a single outer frame. A row
    # break preserves their independence, including any unconnected device.
    if flat:
        return root,True,[[(root,path)] for path in paths],sequence,parent,labels,{}
    rows, used = [], set()
    for path in paths:
        sections = []
        for key in path:
            group = parent[key]["src"]
            if not sections or sections[-1][0]!=group:
                if group in used:
                    return
                sections.append((group,[]))
                used.add(group)
            sections[-1][1].append(key)
        rows.append(sections)
    if used!=set(groups):
        return
    return root,flat,rows,sequence,parent,labels,{}


def render(model, profile, engine, constraints, materials, title):
    """Fit independent paths into titled containers and retain per-membership provenance."""
    from kernel.scene import build_figure, split_panels
    from kernel.util import mm2pt
    # Short punctuation-free paragraphs are sometimes classified as headings.
    # Never repeat the entire source record as the diagram's heading.
    if (model.get("meta",{}).get("producer")=="named_modules"
            and re.search(r"包含|包括|先于|之前|组成|构成|→|->", title)
            and any(b.get("kind")=="heading" and b["text"].strip()==title and
                    not title.startswith("#") for src in materials["sources"] for b in src["blocks"])):
        title = "模块层级与先后顺序" if any(r["type"]=="precedes" for r in model["relations"]) else "模块层级"
    def fallback():
        return build_figure(model,profile,engine,constraints,materials,title)
    plan = _families(model)
    if not plan or constraints.get("panels") or len(split_panels(model,materials,constraints,profile))>1:
        return fallback()
    root,flat,rows,sequence,parent,labels,ancestors = plan
    levels=max(map(len,ancestors.values()),default=0 if flat else 1)
    cv = profile["canvas"]
    w,h = mm2pt(cv["w_mm"]), mm2pt(cv["h_mm"])
    if w<218 or h<132:
        return fallback()
    chinese = any(re.search("[一-龥]", s) for s in labels.values())
    navy, edge, muted = "#143D55","#007A76","#445E70"
    pad = min(15, w*.035)
    scale = min(11, max(7,w*.024), h/(4.6*len(rows)+7))
    if scale<6:
        return fallback()
    readings = defaultdict(list)
    for n in model["numerics"]:
        if n.get("display_text"):
            readings[n["entity"]].append(n)
    items, boxes, arrows = [], [], []
    def text(key,x,y,s,size,cid=None,layer="node_label",center=False,bold=False,color=navy):
        width = engine.width(s,size)*(1.12 if bold else 1)
        left = x-width/2 if center else x
        items.append(_text_item(key,x,y,s,size,fill=color,weight="bold" if bold else "regular",
                                anchor="middle" if center else "start",cim=cid,layer=layer))
        boxes.append(dict(id=key,box=[left,y-size,left+width,y+size*.2], size=size))
    def frame(key,x,y,width,height,fill,stroke,layer):
        rid = parent[key]["id"] if key in parent else key
        # Enclosure (container frame) and child name point to different source facts.
        items.append(_rect_item("n_"+key,x,y,width,height,fill=fill,stroke=stroke,
                                sw=.9,r=3,cim=rid,layer=layer))
    title_size = min(15,1.33*scale)
    if engine.width(title,title_size)*1.13>w-2*pad:
        return fallback()
    text("title",pad,pad+title_size,title,title_size,layer="title",bold=True)
    y0, y1 = pad+title_size+10, h-pad-18
    head = 2.2*scale
    # Keep short single-row assemblies compact even on a tall presentation page.
    detail_rows=max([sum(1+bool(n.get("parameter")) for n in group)
                     for group in readings.values()] or [0])
    limit=head+9+len(rows)*(levels*(head+7)+scale*(4.1+1.25*detail_rows))
    unused=max(0,y1-y0-limit)
    y0+=unused*.45
    y1-=unused*.55
    frame(root,pad,y0,w-2*pad,y1-y0,"#F0F5F8",navy,"zone")
    text("n_"+root+"_t0",pad+9,y0+1.5*scale,labels[root],scale*1.1,root,bold=True)
    top=y0+head
    row_h=(y1-top-9)/len(rows)
    if engine.width(labels[root],scale*1.1)*1.12>w-2*pad-18 or row_h<24:
        return fallback()
    for index, sections in enumerate(rows):
        y = top+row_h*index
        left=pad+10
        count=sum(len(keys) for _,keys in sections)
        sep=16 if sequence else 8
        each=(w-2*left-10*(len(sections)-1)-sep*(count-len(sections))-(0 if flat else 16*len(sections)))/count
        body_y = y+levels*head
        body_h = row_h - 6 - levels*(7+head)
        positions={}
        if ancestors:
            # Count left and right padding once per internal frame. Reserve
            # a clear gap at every transition between siblings or subtrees.
            keys = sections[0][1]
            inset=7
            owners=list(dict.fromkeys(o for key in keys for o in ancestors[key]))
            each=(w-2*left-2*inset*len(owners)-sep*(len(keys)-1))/len(keys)
            starts, ends = {}, {}
            cursor=left
            last=()
            for key in keys:
                path=ancestors[key]
                for owner in reversed(last):
                    if owner not in path:
                        cursor+=inset
                        ends[owner]=cursor
                if positions:
                    cursor+=sep
                for owner in path:
                    if owner not in last:
                        starts[owner]=cursor
                        cursor+=inset
                positions[key]=cursor
                cursor+=each
                last=path
            for owner in reversed(last):
                cursor+=inset
                ends[owner]=cursor
            for owner in owners:
                level=next(p.index(owner) for p in ancestors.values() if owner in p)
                x=starts[owner]
                width=ends[owner]-x
                ty=y+level*head
                if engine.width(labels[owner],scale)*1.12>width-14:
                    return fallback()
                frame(owner,x,ty,width,body_y+body_h+(levels-level)*inset-ty,
                      "#FFFFFF" if level%2==0 else "#F0F5F8","#7B9AAA","zone")
                text("n_"+owner+"_t0",x+7,ty+1.45*scale,labels[owner],scale,owner,bold=True,color=edge)
        if each<30 or body_h<16:
            return fallback()
        row = []
        for owner, keys in sections:
            width = each*len(keys)+sep*(len(keys)-1)+(0 if flat else 16)
            if not flat and not ancestors:
                frame(owner,left,y,width,row_h-5,"#FFFFFF","#7B9AAA","zone")
                if engine.width(labels[owner],scale)*1.12>width-16:
                    return fallback()
                text("n_"+owner+"_t0",left+8,y+1.45*scale,labels[owner],scale,owner,bold=True,color=edge)
            for j,key in enumerate(keys):
                x=positions[key] if ancestors else left+(0 if flat else 8)+j*(each+sep)
                size=min(scale,each*.24)
                fit=engine.fit(labels[key],size,(each-9)/1.13,body_h-6,min_pt=6)
                if fit["overflow"]:
                    return fallback()
                size=fit["size"]
                sub=min(9,max(6,scale*.82))
                lines=[]
                for n in readings[key]:
                    if n.get("parameter"):
                        lines.append((n["id"],n["parameter"]))
                    lines.append((n["id"],n["display_text"]))
                while sub>6 and any(engine.width(v,sub)>each-7 for _,v in lines):
                    sub=max(6,sub-.25)
                total=fit["height"]+len(lines)*1.32*sub
                if total>body_h-6 or any(engine.width(v,sub)>each-7 for _,v in lines):
                    return fallback()
                frame(key,x,body_y,each,body_h,"#E2F2F0",edge,"node")
                cursor=body_y+(body_h-total)/2
                for k,line in enumerate(fit["lines"]):
                    text(f"n_{key}_t{k}",x+each/2,cursor+size,line,size,key,center=True,bold=True)
                    cursor+=size*1.28
                for k,(ident,value) in enumerate(lines):
                    text(f"n_{key}_q{k}",x+each/2,cursor+sub,value,sub,ident,center=True,color=muted)
                    cursor+=sub*1.32
                row.append((key,x))
            left+=width+10
        for (src,x),(dst,end) in zip(row,row[1:]):
            if src in sequence:
                r=sequence[src]
                assert r["dst"]==dst
                cy=body_y+body_h/2
                arrows.append(dict(id="e_"+r["id"],cim=r["id"],head="arrow",
                                   pts=[[x+each,cy],[end,cy]],routed=True))
                items.extend(_edge_items(arrows[-1], profile))
    lg= min(9,scale)
    legend_y=h-pad
    items.append(_rect_item("lg_group",pad,legend_y-lg,15,lg,fill="#F0F5F8",stroke=navy,r=1,layer="legend"))
    key_text="外框表示包含" if chinese else "Enclosure = membership"
    text("lg_group_text",pad+20,legend_y,key_text,lg,layer="legend",color=muted)
    if sequence:
        x=pad+33+engine.width(key_text,lg)
        symbols=_edge_items(dict(id="lg_sequence",cim=None,head="arrow",
            pts=[[x,legend_y-lg*.35],[x+21,legend_y-lg*.35]]),profile)
        for symbol in symbols:
            symbol["layer"]="legend"
        items.extend(symbols)
        text("lg_sequence_text",x+27,legend_y,"先后顺序" if chinese else "Sequence",lg,layer="legend",color=muted)
    qa=layout.geometry_qa(dict(nodes=boxes,edges=arrows), (w,h), 0)
    if qa["overlaps"] or qa["offcanvas"]:
        return fallback()
    qa.update(node_count=len(labels),edge_count=len(model["relations"]))
    return dict(kind="figure",canvas=dict(w=round(w,2),h=round(h,2),dpi=cv["dpi"],bg="#FFFFFF"),
        units="pt",items=items,provenance={i["id"]:i["cim"] for i in items if i.get("cim")},
        panels=[dict(id="P0",label="",qa=qa,fits=True,overflow={})],
        legend=[dict(kind=k,label="Module or component",color=edge) for k in sorted({e["kind"] for e in model["entities"]})],
        meta=dict(profile="p1",title=title,nested_modules=True,required_readings={
            n["id"]:n["display_text"] for n in model["numerics"] if n.get("display_text")}))


def readback(path, model):
    """The smallest visible enclosing frame must be the recorded direct parent."""
    findings=[]
    try:
        svg = ET.parse(path)
        elements = {e.get("data-el"):e for e in svg.iter() if e.get("data-el")}
        def bounds(eid):
            rect = elements["n_"+eid]
            x,y,w,h=(float(rect.get(k)) for k in ("x","y","width","height"))
            return x,y,x+w,y+h
        boxes = {e["id"]:bounds(e["id"]) for e in model["entities"]}
        for r in model["relations"]:
            src,dst,k = r["src"],r["dst"],r["id"]
            target = boxes[dst]
            if r["type"]=="contains":
                x,y,X,Y=target
                enclosures = [((c-a)*(d-b),eid) for eid,(a,b,c,d) in boxes.items() if a<x<X<c and b<y<Y<d]
                container = min(enclosures)[1] if enclosures else None
                ok = container==src and elements["n_"+dst].get("data-cim")==k
            else:
                a,b,c,d=boxes[src]
                x,y,X,Y=target
                shaft=elements["e_"+k]
                sx,sy=map(float,shaft.get("points").split()[0].split(","))
                tx,ty=map(float,elements["e_"+k+"_head"].get("points").split()[0].split(","))
                ok=(abs(sx-c)<.05 and b<sy<d and abs(tx-x)<.05 and y<ty<Y and tx>sx
                    and shaft.get("data-cim")==k)
            findings.append(dict(relation=k,src=src,dst=dst,kind=r["type"],ok=ok))
    except (ET.ParseError,OSError,ValueError,TypeError,KeyError,IndexError) as exc:
        return dict(ok=False,rows=findings,detail=str(exc))
    return dict(ok=bool(findings) and all(r["ok"] for r in findings),rows=findings)

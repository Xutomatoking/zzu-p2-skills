"""P5 compare complete, parallel, measured arms without inventing measurements."""
from decimal import Decimal
from fractions import Fraction
import re
import xml.etree.ElementTree as ET

from kernel import layout, sequence
from kernel.scene import _rect_item, _text_item, _edge_items, _line_item, build_figure
from kernel.util import mm2pt


def _basis(model):
    """Return exact common values only when every arm has the same measured context."""
    nodes=model["entities"]
    arms=[e for e in nodes if e["kind"]=="method"]
    ids={e["id"] for e in arms}
    if not 2<=len(arms)<=6:
        return
    observed=[n for n in model.get("numerics",[]) if n.get("role")=="reading"]
    if len(observed)!=len(ids) or {n.get("entity") for n in observed}!=ids:
        return
    by_id={n["entity"]:n for n in observed}
    conditions={}
    for e in nodes:
        key=e["id"]
        notes=[r for r in model.get("abstract_notes",[]) if r.get("entity")==key]
        times=[r for r in model["numerics"] if r.get("entity")==key and r not in observed]
        if any(n.get("unit")!="min" for n in times) or len(times)>1:
            return
        conditions[key]=dict(
            duration=[(n["value"]+" min",n["id"],n["source"]) for n in times],
            condition=[(n["label"],n["id"],n["source"]) for n in notes if n["kind"]=="row_condition"],
            procedure=[(n["label"],n["id"],n["source"]) for n in notes if n["kind"]=="row_procedure"])
    ref=conditions[arms[0]["id"]]
    if not (ref["duration"] or ref["condition"]):
        return
    for key,context in conditions.items():
        if any((key in ids or actual) and [v[0] for v in actual]!=[v[0] for v in ref[k]]
               for k,actual in context.items()):
            return
    shared=[]
    for k in ("duration","condition"):
        if ref[k]:
            shared.append(dict(kind=k,text=ref[k][0][0],id=ref[k][0][1],
                contributors=[dict(entity=key,id=v[1],source=v[2])
                              for key,context in conditions.items() for v in context[k]]))
    units={n["unit"] for n in observed}
    thermal=sequence._THERMAL
    if units<=sequence._LENGTH_EXP.keys():
        conversion=sequence._LENGTH_EXP
        base,unit=(-3,"mm") if len(units)>1 else (conversion[observed[0]["unit"]],observed[0]["unit"])
    elif units<=sequence._POWER_EXP.keys():
        conversion=sequence._POWER_EXP
        base,unit=(0,"W") if len(units)>1 else (conversion[observed[0]["unit"]],observed[0]["unit"])
    elif len(units)==1 and units<=(thermal|{"V","mV","A","mA","s","ms","Hz","kHz","kg","g","mg","mL","L"}):
        unit=observed[0]["unit"]
        conversion,base={unit:0},0
    else:
        return
    records=[]
    for arm in arms:
        key=arm["id"]
        n=by_id[key]
        val=n["value"]
        t=Decimal(val.replace("−","-")).as_tuple()
        if not isinstance(t.exponent,int) or abs(t.exponent)>35 or len(t.digits)>28:
            return
        common=Decimal((t.sign,t.digits,t.exponent+conversion[n["unit"]]-base))
        original=val+" "+n["unit"]
        main=original if unit==n["unit"] else f"{common:f} "+unit
        records.append(dict(entity=key,label=arm["label"],id=n["id"],raw=original,main=main,
                            value=f"{common:f}",source=n["source"]))
    values=[Decimal(r["value"]) for r in records]
    dots=unit in thermal or min(values)<0
    lo=min(values) if dots else Decimal(0)
    hi=max(values)
    if hi<=lo:
        return
    for r,n in zip(records,values):
        r["fraction"]=float((Fraction(n)-Fraction(lo))/(Fraction(hi)-Fraction(lo)))
    # A narrow bar rounding to nothing could be mistaken for a true zero.
    if any(0<r["fraction"]<.006 for r in records) and not dots:
        return
    order=[r["entity"] for r in sorted(records,key=lambda x:Decimal(x["value"]),reverse=True)]
    return dict(mode="position" if dots else "length",unit=unit,lower=f"{lo:f}",upper=f"{hi:f}",
                readings=records,shared=shared,order=order,procedure=ref["procedure"])


def render(model,profile,engine,constraints,materials,title):
    def fallback():
        return build_figure(model,profile,engine,constraints,materials,title)
    if sequence._prose_material(materials) or sequence.validate(model,"three_act"):
        return fallback()
    nodes=model["entities"]
    questions=[e for e in nodes if e["kind"]=="question"]
    edges={(r["src"],r["dst"]):r for r in model["relations"]}
    roles={e["id"]:e["kind"] for e in nodes}
    if len(questions)!=1 or any(roles[a]==roles[b] for a,b in edges):
        return fallback()
    issues=sequence.comparison_issues(model,materials)
    if any("failed_pair" not in i for i in issues):
        return fallback()
    data=_basis(model)
    if not data:
        return fallback()
    cv=profile["canvas"]
    w,h=mm2pt(cv["w_mm"]),mm2pt(cv["h_mm"])
    if w<260 or h<140:
        return fallback()
    chinese=any(re.search("[一-龥]",e["label"]) for e in nodes)
    flagged={i["item"]:i for i in issues}
    notices={
        "comparison_wrong_arm":("组名不匹配","Unknown group"),
        "comparison_context_mismatch":("实验条件不同","Different conditions"),
        "comparison_unit_mismatch":("单位不可比","Incompatible units"),
        "comparison_contradicts_readings":("方向与读数不符","Order conflicts with readings"),
        "comparison_tied":("两组读数相同","Equal readings"),
    }
    role_names=(["A  问题","B  方法与读数","C  结果","D  结论"] if chinese else
                ["A  Question","B  Method & readings","C  Result","D  Conclusion"])
    colors=dict(question="#254F69",method="#007873",result="#8B4618",conclusion="#524081")
    fills=dict(question="#EDF3F8",method="#EFF8F7",result="#FFF5E8",conclusion="#F3F0FB")
    ink,muted="#142F43","#425F71"
    items,boxes,arrows=[],[],[]
    def label(key,x,y,s,size,cid=None,fill=ink,strong=False,anchor="start",layer="node_label"):
        size=round(size,2)
        width=engine.width(s,size)*(1.10 if strong else 1)
        left=x-width/2 if anchor=="middle" else x-width if anchor=="end" else x
        boxes.append(dict(id=key,size=size,box=[left,y-size,left+width,y+size*.18]))
        items.append(_text_item(key,x,y,s,size,fill=fill,weight="bold" if strong else "regular",
                                anchor=anchor,cim=cid,layer=layer))
    def card(k,x,y,b,d):
        role=roles[k]
        items.append(_rect_item("n_"+k,x,y,b,d,fill=fills[role],stroke=colors[role],sw=.55,
                                r=2.5,cim=k,layer="node"))
    def arrow(a,b,start,end):
        r=edges[a,b]
        arrow_item=dict(id="e_"+r["id"],pts=[start,end],cim=r["id"],head="arrow")
        arrows.append(arrow_item)
        items.extend(_edge_items(arrow_item,profile))

    # A compact band records exactly the conditions shared by all measured arms.
    rows=data["readings"]
    total=len(rows)
    # On dense sheets each measurement retains its own method, duration
    # and condition. Use the standard per-arm cards if two lines cannot fit.
    local_context=total>=5
    step=min(w/288,h/162,1.55)
    pad=8*step
    size=max(6,6.5*step)
    cursor=pad
    if not local_context:
        context="共用条件" if chinese else "Shared conditions"
        label("shared_title",cursor,pad+size,context,size,fill=colors["question"],strong=True)
        cursor+=engine.width(context,size)*1.15+9
        for note in data["shared"]:
            label("shared_"+note["id"],cursor,pad+size,note["text"],size,note["id"])
            cursor+=engine.width(note["text"],size)+12
        if cursor>w-pad+12:
            return fallback()
    mixed=any(r["main"]!=r["raw"] for r in rows)
    if mixed:
        guide="括号内为原始读数" if chinese else "Original readings in parentheses"
        if (not local_context or engine.width(guide,size)<w*.225-pad) and cursor+engine.width(guide,size)<w-pad:
            label("raw_legend",w-pad,pad+size,guide,size,fill=muted,anchor="end",layer="legend")
    if not local_context:
        items.append(_line_item("context_rule",pad,pad+size+5,w-pad,pad+size+5,
                                stroke="#B9C9D3",sw=.6,layer="legend"))
    top=pad if local_context else pad+size+11
    bottom=h-pad-11*step
    gap=16*step
    available=w-2*pad-gap*2
    q_w=available*.225
    r_w=available*.265
    m_w=available-q_w-r_w
    x_m,x_r=pad+q_w+gap,w-pad-r_w
    main=min(10.5,max(7.2,8*step))
    q=questions[0]
    res=next(e for e in nodes if e["kind"]=="result")
    end=next((e for e in nodes if e["kind"]=="conclusion"),None)
    scope=next((n for n in model.get("abstract_notes",[]) if n["kind"]=="row_scope"),None)
    title_y=top+size
    top=title_y+5
    row_gap=3*step
    row_h=(bottom-top-row_gap*(total-1))/total
    if row_h<15*step or (local_context and row_h<26):
        return fallback()
    label("method_heading",x_m,title_y,role_names[1],size,fill=colors["method"],strong=True)
    method=data["procedure"]
    if method:
        if not local_context:
            if engine.width(role_names[1],size)*1.1+engine.width(method[0][0],size)+7>m_w:
                return fallback()
            label("method_detail",x_m+m_w,title_y,method[0][0],size,method[0][1],muted,anchor="end")
        data["procedure"]=[dict(id=n["id"],source=n["source"],text=n["label"])
                           for n in model.get("abstract_notes",[]) if n["kind"]=="row_procedure"]
    left=x_m+5
    span=m_w-10
    data["axis_pt"]=[round(left,2),round(left+span,2)]
    # Measured decimal positions are aligned without splitting the source strings.
    metric=max(6,min(9.3*step,row_h*.29))
    metric=round(metric,2)
    prefixes=[engine.width(r["main"].partition(".")[0].split()[0],metric) for r in rows]
    suffix=max((engine.width(r["main"],metric)-v)*1.14 for v,r in zip(prefixes,rows))
    # In a dense comparison use a separate original-value column. Its width
    # comes from the longest source string, never from the matching arm alone.
    inline=mixed and (local_context or row_h<metric+size+10)
    raw_size=min(size,metric) if inline else size
    raw_space=max([engine.width("("+r["raw"]+")",raw_size) for r in rows if r["main"]!=r["raw"]] or [0])
    anchor=left+span-suffix-2-(raw_space+6 if inline else 0)
    limit=min(anchor-max(prefixes)*1.12,
              left+span-raw_space)
    if any(engine.width(r["label"],metric)*1.12>limit-left-5 for r in rows):
        return fallback()
    axis_y=bottom+size+4
    lo=data["lower"]+" "+data["unit"]
    hi=data["upper"]+" "+data["unit"]
    if engine.width(lo+hi,size)+12>span:
        return fallback()
    label("scale_min",left,axis_y,lo,size,fill=muted,layer="legend")
    label("scale_max",left+span,axis_y,hi,size,fill=muted,anchor="end",layer="legend")
    for j,row in enumerate(rows):
        key=row["entity"]
        y=top+j*(row_h+row_gap)
        card(key,x_m,y,m_w,row_h)
        position=y+row_h-5*step
        value_y=y+.5*(row_h-8*step+metric-(size+1 if mixed and not inline else 0))
        if local_context:
            value_y=y+metric+1.5
            details=[(n["id"],n["label"]) for n in model.get("abstract_notes",[])
                     if n["entity"]==key and n["kind"]=="row_procedure"]
            details.extend((c["id"],note["text"]) for note in data["shared"]
                           for c in note["contributors"] if c["entity"]==key)
            note_size=max(6,min(size,row_h*.215))
            baseline=value_y+1.2*metric*.2+note_size+1
            position=y+row_h-3*step
            if baseline+note_size*.2+1>position-2*step:
                return fallback()
            x=left
            for ident,detail in details:
                if x+engine.width(detail,note_size)>left+span:
                    return fallback()
                label("arm_"+ident,x,baseline,detail,note_size,ident,muted)
                x+=engine.width(detail,note_size)+note_size*1.4
            row["context_ids"]=[ident for ident,_ in details]
        label("n_"+key+"_t0",left,value_y,row["label"],metric,key,strong=True)
        label("common_"+row["id"],anchor-prefixes[j],value_y,row["main"],metric,
              row["id"],colors["method"],strong=True)
        if row["main"]!=row["raw"]:
            raw_y=value_y if inline else value_y+size+metric*.31
            label("raw_"+row["id"],left+span,raw_y,"("+row["raw"]+")",raw_size,
                  row["id"],muted,anchor="end")
        row["y_pt"]=round(position,2)
        row["height_pt"]=round(3*step,2)
        cid=row["id"]
        items.append(_line_item("track_"+cid,left,position,left+span,position,stroke="#A9CBC7",
                                sw=.8,layer="measurements"))
        if data["mode"]=="position":
            items.append(dict(t="ellipse",id="mark_"+cid,cim=cid,cx=round(left+span*row["fraction"],2),
                              cy=row["y_pt"],rx=2*step,ry=2*step,fill=colors["method"],stroke=None,
                              sw=0,layer="measurements"))
        else:
            items.append(_rect_item("mark_"+cid,left,position-1.5*step,span*row["fraction"],3*step,
                                    fill=colors["method"],cim=cid,layer="measurements"))

    def panel(node,x,width,cy,extra=None):
        key,role=node["id"],node["kind"]
        color=colors[role]
        heading=role_names[sequence.ACTS.index(role)]
        if engine.width(heading,size)*1.12>width-7:
            return
        display=node["label"]
        ordered=sequence._ordered_claim(display) if role in ("result","conclusion") else None
        chain=ordered and len(ordered[1])>=2
        lines=None
        if key in flagged:
            issue=flagged[key]
            pair=issue["failed_pair"]
            why=notices.get(issue["reason"],("缺少可比读数","Missing readings"))[0 if chinese else 1]
            heading="待复核" if chinese else "Review"
            display=(f"第{pair['index']}处比较" if chinese else f"Pair {pair['index']}") + " · " + why
            if chinese:
                lines=[pair["left"],"与"+pair["right"],why]
        elif chain:
            # Wrap only before a comparator so a multi-character arm name
            # stays on a single line. Preserve the original operator glyphs.
            lines=re.split(r"\s+(?=[＞＜＝<>≥≤=])|(?<![=<>])(?=[＞＜＝<>≥≤=])",display)
            lines=[s.strip() for s in lines if s.strip()]
        text=engine.fit(display,main,width-9,bottom-top,min_pt=6)
        if text["overflow"]:
            return
        if lines and len(text["lines"])>1:
            point=main
            while point>6 and any(engine.width(s,point)>width-10 for s in lines):
                point=max(6,point-.25)
            if all(engine.width(s,point)<=width-10 for s in lines):
                text=dict(lines=lines,size=point,height=point*1.28*len(lines))
        elif role=="question" and len(text["lines"])==2 and re.fullmatch(r"[一-龥]+？",display):
            split=len(display)//2
            balanced=[display[:split],display[split:]]
            if all(engine.width(s,text["size"])<=width-9 for s in balanced):
                text["lines"]=balanced
        for i,line in enumerate(text["lines"][1:],1):
            prior=text["lines"][i-1]
            if line[:1] in "？？！。，" and len(prior)>2:
                text["lines"][i-1]=prior[:-1]
                text["lines"][i]=prior[-1]+line
        extras=[]
        if extra:
            more=engine.fit(extra[0],size,width-7,bottom-top,min_pt=6)
            if more["overflow"]:
                return
            extras=[("适用范围" if chinese else "Scope",None)]+[(line,extra[1]) for line in more["lines"]]
        ranking=None
        if role=="result" and total>=3 and not end and key not in flagged and not chain:
            order=[next(r for r in rows if r["entity"]==k) for k in data["order"]]
            ranking=" > ".join(r["label"] for r in order)
            if (len({Decimal(r["value"]) for r in rows})==total and
                    engine.width(ranking,size)<width-8 and
                    text["height"]+(len(extras)+2)*size*1.3+26*step<bottom-top):
                extras.extend([("读数排序" if chinese else "Reading order",None),(ranking,None)])
        height=18*step+size+text["height"]+len(extras)*size*1.32
        if not end or role=="question":
            height=max(height,total*8*step)
        if cy is None:
            return height
        y=cy-height/2
        if y<top-5 or cy+height/2>bottom+2:
            return
        card(key,x,y,width,height)
        cx=x+width/2
        baseline=y+size+4*step
        label("n_"+key+"_heading",cx,baseline,heading,size,key,color,True,"middle")
        baseline+=5*step
        for j,line in enumerate(text["lines"]):
            label(f"n_{key}_t{j}",cx,baseline+text["size"],line,text["size"],key,anchor="middle")
            baseline+=text["size"]*1.28
        baseline+=2*step
        for j,(line,ref) in enumerate(extras):
            section=ref is None and line in {"读数排序","Reading order","Scope","适用范围"}
            label(f"n_{key}_note{j}",cx,baseline+size,line,size,ref,color if section else muted,
                  strong=section,anchor="middle")
            baseline+=size*1.32
        if ranking and (ranking,None) in extras:
            data["displayed_order"]=ranking
        return height

    mid=(top+bottom)/2
    qh=panel(q,pad,q_w,mid)
    extra=(scope["label"],scope["id"]) if scope else None
    rh=panel(res,x_r,r_w,None,extra)
    rc=mid
    if not qh or not rh:
        return fallback()
    if end:
        eh=panel(end,x_r,r_w,None)
        if not eh or rh+eh+10>bottom-top:
            return fallback()
        rc=mid-(eh+10)/2
        ec=mid+(rh+10)/2
        if not panel(end,x_r,r_w,ec):
            return fallback()
        r_mid=x_r+r_w/2
        arrow(res["id"],end["id"],[r_mid,rc+rh/2],[r_mid,ec-eh/2])
    if not panel(res,x_r,r_w,rc,extra):
        return fallback()
    for j,row in enumerate(rows):
        cy=top+(j+.5)*row_h+j*row_gap
        place=(j+.5)/total-.5
        arrow(q["id"],row["entity"],[x_m-gap,mid+place*(qh-6)],[x_m,cy])
        arrow(row["entity"],res["id"],[x_r-gap,cy],[x_r,rc+place*(rh-6)])
    qa=layout.geometry_qa(dict(nodes=boxes,edges=arrows), (w,h),0)
    if qa["overlaps"] or qa["offcanvas"] or qa["edge_crossings"]:
        return fallback()
    qa.update(node_count=len(nodes),edge_count=len(edges))
    return dict(kind="figure",canvas=dict(w=round(w,2),h=round(h,2),dpi=cv["dpi"],bg="#FFFFFF"),
        units="pt",items=items,provenance={i["id"]:i["cim"] for i in items if i.get("cim")},
        panels=[dict(id="P0",label="",qa=qa,fits=True,overflow={})],
        legend=[dict(kind=k,label=k.title(),color=colors[k]) for k in sequence.ACTS if k in roles.values()],
        meta=dict(profile="p5",title=title,reading_scale=data))


def readback(path, model, data):
    """Independently reconstruct the exported position or length in points."""
    rows=[]
    try:
        observed=_basis(model)
        xml=ET.parse(path)
        nodes={n.get("data-el"):n for n in xml.iter() if n.get("data-el")}
        for r in observed["readings"]:
            key=r["id"]
            mark=nodes["mark_"+key]
            track=nodes["track_"+key]
            start,end=(float(track.get(axis)) for axis in ("x1","x2"))
            expected=start+(end-start)*r["fraction"]
            item=nodes["common_"+key]
            is_point=observed["mode"]=="position"
            measured=float(mark.get("cx")) if is_point else float(mark.get("x"))+float(mark.get("width"))
            ok=(abs(expected-measured)<.03 and end>start and [start,end]==data["axis_pt"]
                and item.text==r["main"] and
                item.get("data-cim")==mark.get("data-cim")==key and
                (is_point or abs(float(mark.get("x"))-start)<.02))
            if r["main"]!=r["raw"]:
                raw=nodes["raw_"+key]
                ok=ok and raw.text=="("+r["raw"]+")" and raw.get("data-cim")==key
            rows.append(dict(id=key,expected_pt=round(expected,4),actual_pt=round(measured,4),ok=ok))
    except (ValueError,IndexError,KeyError,OSError,TypeError,ET.ParseError) as exc:
        return dict(data,ok=False,detail=str(exc),marks=rows)
    return dict(data,ok=bool(rows) and all(r["ok"] for r in rows),marks=rows)

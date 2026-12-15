"""Read back a labelled, linear, grouped bar SVG after a proof correction."""
from hashlib import sha256
from pathlib import Path
import json
import csv
import math
import io
import tempfile
from decimal import Decimal
import re
from lxml import etree
import pymupdf
import chart_revision


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(v):
    x = float(v.replace("−","-"))
    require(math.isfinite(x), "坐标或读数必须有限")
    return x


def read_bars(svg):
    tree = etree.fromstring(svg, etree.XMLParser(resolve_entities=False,no_network=True))
    def layer(*keys):
        choices=[node for node in tree.iter() if node.get("id","").lower() in keys]
        require(len(choices)==1, "未唯一定位图层 " + "/".join(keys))
        return choices[0]

    def items(layer,kind):
        return layer.xpath(".//*[local-name()=$name]", name=kind)

    def val(n):
        return "".join(n.itertext()).strip()

    def x(n):
        return number(n.get("x","0"))

    def y(n):
        return number(n.get("y","0"))

    def width(n):
        return number(n.get("width","0"))

    def color(n):
        return n.get("fill","").strip().lower()

    def declared(item,key,expected):
        for node in (item,*item.iterancestors()):
            if key in node.attrib:
                require(node.get(key).strip()==expected,f"原稿 {key} 与可见分组、读数或图例不符")

    axes=layer("axes","axis")
    series=layer("legend","key")
    bars=layer("bars","columns")
    require(not tree.xpath("//*[local-name()='style' or @transform or @style or @clip-path or @display or @visibility]"),
            "复杂样式、裁切或坐标变换需要单独核实")
    text=items(axes,"text")
    ticks=sorted([(number(val(t)),x(t),y(t)) for t in text
                  if re.fullmatch(r"[−+-]?\d+(?:\.\d+)?",val(t))])
    require(len(ticks)>=2 and len({v for v,_,_ in ticks})==len(ticks),"未识别唯一的线性纵轴刻度")
    v0,_,y0=ticks[0]
    v1,_,y1=ticks[-1]
    factor=(y0-y1)/(v1-v0)
    require(factor>0 and all(abs((y0-y)-(v-v0)*factor)<=0.75 for v,_,y in ticks),
            "纵轴无法通过线性校验")
    swatches=items(series,"rect")
    legend={}
    for swatch in swatches:
        rgb=color(swatch)
        require(rgb and rgb not in legend, "系列色缺失或重复")
        candidates=sorted((t for t in items(series,"text")
                          if x(t)>=x(swatch)+width(swatch) and y(swatch)-1<=y(t)<=y(swatch)+number(swatch.get("height","0"))+4),
                          key=x)
        require(candidates and val(candidates[0]), "系列色块没有对应文字")
        require(len(candidates)==1 or x(candidates[0])<x(candidates[1]),"同一位置有多项图例")
        legend[rgb]=val(candidates[0])
        for item in (swatch,candidates[0]):
            declared(item,"data-series",legend[rgb])
    require(legend and len(set(legend.values()))==len(legend), "无法区分图例")
    marks=items(bars,"rect")
    require(marks and all(width(t)>0 for t in marks),"没有可校核的柱形")
    baseline=max(y(t)+number(t.get("height")) for t in marks)
    require(all(abs(y(t)+number(t.get("height"))-baseline)<0.25 for t in marks), "各柱未共享基线")
    require(any(abs(v)<1e-9 and abs(baseline-loc)<min(12,factor*(v1-v0)*0.15) for v,_,loc in ticks),
            "柱状图不是明确的零基线")
    categories=sorted((x(t),val(t)) for t in text if y(t)>baseline+5 and x(t)>max(x0 for _,x0,_ in ticks))
    require(categories and len(set(k for _,k in categories))==len(categories),"横轴类别不唯一")
    for t in text:
        if (x(t),val(t)) in categories:
            declared(t,"data-category",val(t))
    label_nodes=items(bars,"text")
    used=set()
    pairs=set()
    data=[]
    for i,bar in enumerate(marks,1):
        rgb=color(bar)
        require(rgb in legend, "柱形与系列图例不对应")
        cx=x(bar)+width(bar)/2
        distances=sorted((abs(cx-xx),group) for xx,group in categories)
        require(len(distances)<2 or distances[0][0]+0.5<distances[1][0], "分组位置存在歧义")
        group=distances[0][1]
        labels=[t for t in label_nodes if x(bar)-1<=x(t)<=x(bar)+width(bar)+1
                and 0<=y(bar)-y(t)<=max(24,width(bar)*0.75)
                and re.fullmatch(r"[-+−]?\d+(?:\.\d+)?",val(t))]
        require(len(labels)==1 and labels[0] not in used, "柱形读数缺失、重复或位置不明确")
        label=labels[0]
        for item in (bar,label):
            declared(item,"data-series",legend[rgb])
            declared(item,"data-category",group)
            declared(item,"data-value",val(label))
        used.add(label)
        require((group,rgb) not in pairs,"类别和系列不能重复")
        pairs.add((group,rgb))
        value=number(val(label))
        height=number(bar.get("height"))
        require(abs(height-value*factor)<=0.51, "柱高与原图读数不一致")
        data.append(dict(category=group,series=legend[rgb],color=rgb,value=value,
                         label=val(label),height=height,y_units_per_value=factor,
                         bar_index=list(tree.iter()).index(bar),label_index=list(tree.iter()).index(label),
                         bar_id=bar.get("id"),label_id=label.get("id"),
                         bar_locator=f"#{bars.get('id')}/rect[{i}]",label_locator=f"#{bars.get('id')}/text[{label_nodes.index(label)+1}]"))
    require(set(legend)==set(r["color"] for r in data), "图例存在无对应柱形的系列")
    unit=[val(t) for t in text if t.get("id","").lower() in ("unit","ylabel","y-label","y-unit")]
    require(len(unit)==1 and unit[0], "纵轴标识未唯一定位")
    return dict(mapping=data,legend=legend,axis=unit[0],ticks=[v for v,_,_ in ticks])


def source_tables(case):
    sources=[]
    for item in case.get("materials",[]) or []:
        if isinstance(item,dict):
            item=item.get("path") or item.get("file")
        if isinstance(item,str) and item.lower().endswith((".csv",".tsv",".xlsx",".xls")):
            sources.append(item)
    return sources


def tie_to_table(chart,folder,names):
    """Match each unchanged printed value with exactly one authoritative cell."""
    import io
    from decimal import Decimal, InvalidOperation
    require(len(names)==1, "修订需要唯一的校准表，请核对输入版本")
    folder=Path(folder).resolve()
    source=(folder/names[0]).resolve()
    require(folder in source.parents and source.suffix.lower() in (".csv",".tsv"), "请提供包内 CSV 或 TSV 校准表")
    raw=source.read_bytes()
    digest=sha256(raw).hexdigest()
    rows=csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""),strict=True,
                    delimiter="\t" if source.suffix.lower()==".tsv" else ",")
    lines=raw.decode("utf-8-sig").splitlines()
    head=[h.strip() for h in next(rows,[])]
    require(rows.line_num==1,"校准表需要单行表头")
    previous_line=rows.line_num
    require(head and len(set(head))==len(head) and all(head),"表头缺失或重复")
    def column(keys):
        cols=[k for k,h in enumerate(head) if h.lower() in keys]
        require(len(cols)==1,"无法明确识别表头 "+"/".join(keys))
        return cols[0]
    unit=column(("unit","units","单位","量纲"))
    series=set(chart["legend"].values())
    if series.issubset(head):
        mode="wide"
        fields={k:head.index(k) for k in series}
        remaining=set(range(len(head)))-{unit}-set(fields.values())
        require(len(remaining)==1 and unit not in fields.values(),"宽表需要一个分组列、每系列一列、一个单位列")
        group=remaining.pop()
    else:
        mode="long"
        group=column(("group","category","region","zone","site","分区","类别","分组","组别","区域"))
        name=column(("series","condition","analyte","系列","条件","指标"))
        value=column(("value","reading","mean","数值","读数","均值"))
        require(len(head)==4, "长表的其他字段需要单独复核")
    lookup={}
    axis=chart["axis"].strip()
    for record in rows:
        line=rows.line_num
        require(line==previous_line+1 and line<=len(lines),"每条校准记录应占一个物理行")
        previous_line=line
        if not record:
            continue
        require(len(record)==len(head) and all(c.strip() for c in record),f"校准表第 {line} 行有缺项")
        # Keep the actual character positions, including quoted group names,
        # escaped double quotes and empty fields. Validate against csv.reader.
        text=lines[line-1]
        sep=rows.dialect.delimiter
        pos=0
        ranges=[]
        for i,cell in enumerate(record):
            quoted=text.startswith('"',pos)
            encoded=('"'+cell.replace('"','""')+'"') if quoted else cell
            require(text.startswith(encoded,pos),"校准表单元格编码或引号无法定位")
            start=pos+int(quoted)+len(cell)-len(cell.lstrip())
            ranges.append((start,start+len(cell.strip())))
            pos+=len(encoded)
            if i+1<len(record):
                require(text.startswith(sep,pos),"校准表单元格分隔符不符")
                pos+=1
        require(pos==len(text),"校准表行存在无法定位的尾部字符")
        cells=[c.strip() for c in record]
        u=cells[unit]
        require(axis==u or axis.endswith(("("+u+")","（"+u+"）","["+u+"]")),
                f"校准表第 {line} 行单位与修订轴不符")
        for label,k in (fields.items() if mode=="wide" else [(cells[name],value)]):
            key=cells[group],label
            require(key not in lookup, f"校准表第 {line} 行有重复键 {key}")
            try:
                exact=Decimal(cells[k].replace("−","-"))
            except InvalidOperation as exc:
                raise ValueError(f"校准表第 {line} 行 {head[k]} 非数值") from exc
            require(exact.is_finite(), "不能使用非有限读数")
            lookup[key]=(exact,dict(file=names[0],line=line,column=head[k],column_number=k+1,
                                    group_column=head[group],unit=u,raw=record[k],
                                    char_start=ranges[k][0],char_end=ranges[k][1],
                                    sha256=digest,checked=True))
    for mark in chart["mapping"]:
        key=mark["category"],mark["series"]
        require(key in lookup, f"校准表缺少与柱形一致的分组和系列 {key}")
        exact,ref=lookup.pop(key)
        require(exact==Decimal(mark["label"].replace("−","-")),
                f"校准表第 {ref['line']} 行 {ref['column']} 与柱标值不同")
        mark["source_cell"]=ref
    require(not lookup,"校准表还有未匹配的数据，请检查是否漏绘")
    chart.update(table=dict(file=names[0],sha256=digest,format=mode,checked=True),
                 scope="逐柱核对修订后分组、图例、轴单位、源表读数与柱高。未推算样本量、误差或检验结果。")


def audit(src,out,folder=None,tables=(),recalibrated=False):
    original=src.read_bytes()
    old=read_bars(original)
    new=read_bars((out/"figure.svg").read_bytes())
    signature=lambda rows:[(r["color"],r["height"],r["value"]) for r in rows["mapping"]]
    if not recalibrated:
        require(signature(old)==signature(new) and old["ticks"]==new["ticks"], "校订前后数据或刻度不同，需复核源表")
    old_groups=[r["category"] for r in old["mapping"]]
    if not tables:
        require(old_groups==[r["category"] for r in new["mapping"]], "分组变更需核对源表")
    with pymupdf.open(out/"figure.pdf") as pdf:
        require(len(pdf)==1, "应交付单页图稿")
        lines=[''.join(span['text'] for span in line['spans']).strip() for b in pdf[0].get_text('dict',flags=0)['blocks'] for line in b.get('lines',[])]
        for token in [new["axis"], *new["legend"].values(), *[r['label'] for r in new['mapping']]]:
            require(token in lines, "PDF 缺少原图标签 "+token)
    new.update(original_sha256=sha256(original).hexdigest(),source=src.name,original_legend=old['legend'],
               original_axis=old['axis'],scope="按原图可见标签与柱高回读。未对不可见的原始观测做统计推断。")
    new["original_categories"]=old_groups
    if tables:
        tie_to_table(new,folder,tables)
    return new


def _proof_request(case,base,tables):
    """A value edit on a table-backed bar label authorizes its y geometry only."""
    req=case.get("svg_revision",{})
    paths=[(base/req[k]).resolve() for k in ("source","plan")]
    require(all(base in p.parents and p.is_file() for p in paths),"原图和勘误计划应在输入目录内")
    src,planfile=paths
    plan=json.loads(planfile.read_text("utf-8-sig"))
    edits=plan.get("edits") or []
    if not edits:
        return None
    tree=etree.parse(io.BytesIO(src.read_bytes()),etree.XMLParser(resolve_entities=False,no_network=True))
    chart_revision.validate_svg(tree)
    selected=[chart_revision.element(tree,e) for e in edits]
    def in_bars(node):
        return any(a.get("id","").lower() in ("bars","columns") for a in node.iterancestors())
    if not any(in_bars(node) for node in selected):
        return None
    # Select by original layer, never by the proposed text. A unit, whitespace
    # or an exponent cannot turn a numeric correction into a generic edit.
    require(all(in_bars(node) and e.get("field")=="#text" and
                all(isinstance(e.get(k),str) and re.fullmatch(r"[+−-]?\d+(?:\.\d+)?",e[k])
                    for k in ("before","after")) for e,node in zip(edits,selected)),
            "柱形读数请提供原稿与校准表的完整数值，其他勘误需分开核对。")
    numeric=edits
    if not tables:
        inferred={(planfile.parent/plan["evidence"][e["evidence"]]["file"]).resolve() for e in numeric}
        if len(inferred)==1:
            table=next(iter(inferred))
            if base in table.parents and table.suffix.lower() in (".csv",".tsv"):
                tables.append(table.relative_to(base).as_posix())
    require(len(tables)==1,"请提供与原图对应的唯一校准表，避免只改读数文字而未重算柱高。")
    return src,planfile,plan,tree,selected


def _repair_bars(case,base,out,tables,request):
    """Recalculate a bounded amendment on the original linear zero scale."""
    from kernel.reliability import resolve_dpi
    src,planfile,plan,tree,selected=request
    original=src.read_bytes()
    before=chart_revision.canonical(tree)
    old=read_bars(original)
    nodes=list(tree.iter())
    # Only labels and plain bars. Moving a bar independently of a linked
    # uncertainty path, data tag or significance mark would invalidate the plot.
    require(not tree.xpath("//*[local-name()='path' or local-name()='polyline' or local-name()='polygon' or "
                           "local-name()='circle' or local-name()='ellipse' or local-name()='use' or "
                           "local-name()='image' or @opacity or @fill-opacity or @mask or @filter]"),
            "原图有附加图元或裁切，需核实误差线、关联标注与可见性")
    for line in tree.xpath("//*[local-name()='line']"):
        require(any(a.get("id","").lower() in ("axes","axis") for a in line.iterancestors()),
                "逐柱编辑无法同步原有统计线段")
    affected={r["label_index"]:r for r in old["mapping"]}
    require(len(set(selected))==len(selected),"同一柱标不能重复修订")
    changes=[]
    def assign(node,field,new,proof,mark):
        was=node.text if field=="#text" else node.get(field)
        if was==new:
            return
        changes.append(dict(field=field,before=was,after=new,category=mark["category"],series=mark["series"],
                            source=proof,element_xpath=tree.getpath(node),serialized_index=nodes.index(node),
                            verification="source_cell" if field=="#text" else "linear_axis",
                            id=node.get("id"),y_units_per_value=mark["y_units_per_value"]))
        chart_revision.assign(node,field,new)
    for edit,label in zip(plan["edits"],selected):
        index=nodes.index(label)
        require(index in affected,"请将数值校订单独定位到具体的柱标文字")
        mark=affected[index]
        require(not len(label) and label.text==edit["before"]!=edit["after"],"原稿读数与修订单不一致")
        ref=chart_revision.verify_evidence(plan["evidence"][edit["evidence"]],planfile.parent)
        for record in (edit,ref):
            for key,expected in (("category",mark["category"]),("series",mark["series"])):
                require(key not in record or record[key]==expected,"勘误声明的类别或系列与原图不一致")
        require(ref.get("certainty")!="uncertain","未确认的勘误不能变更读数")
        bar=nodes[mark["bar_index"]]
        require(not any(k.startswith("data-") and k not in {"data-el","data-series","data-category"} for el in (bar,label,*bar.iterancestors(),*label.iterancestors())
                        for k in el.attrib),"原柱形内有额外绑定字段，请先核对附加数据")
        value=Decimal(edit["after"].replace("−","-"))
        require(0<=value<=Decimal(str(max(old["ticks"]))),"新读数超出原图刻度或小于零，需重绘坐标轴")
        # Preserve baseline and the original label-to-endpoint distance.
        top=Decimal(bar.get("y","0"))
        bottom=top+Decimal(bar.get("height"))
        height=value*Decimal(str(mark["y_units_per_value"]))
        new_top=bottom-height
        require(new_top>=0,"修订后图元越界")
        assign(bar,"height",format(height,"f"),ref,mark)
        assign(bar,"y",format(new_top,"f"),ref,mark)
        assign(label,"y",format(Decimal(label.get("y"))+new_top-top,"f"),ref,mark)
        assign(label,"#text",edit["after"],ref,mark)
    chart_revision.check_marker_targets(tree)
    amended=etree.tostring(tree,encoding="UTF-8",xml_declaration=True)
    checked=read_bars(amended)
    tie_to_table(checked,base,tables)
    by_key={(r["category"],r["series"]):r["source_cell"] for r in checked["mapping"]}
    saved=etree.parse(io.BytesIO(amended),etree.XMLParser(resolve_entities=False,no_network=True))
    restored=list(saved.iter())
    for edit in reversed(changes):
        cell=by_key[edit["category"],edit["series"]]
        ref=edit["source"]
        require((planfile.parent/ref["file"]).resolve()==(base/cell["file"]).resolve()
                and ref["line"]==cell["line"] and ref["sha256"]==cell["sha256"]
                and ref["char_start"]<=cell["char_start"]<cell["char_end"]<=ref["char_end"]
                and ref.get("column",cell["column"])==cell["column"]
                and ("column_number" not in ref or (type(ref["column_number"]) is int
                     and ref["column_number"]==cell["column_number"])),"修订证据必须覆盖同一类别、系列的校准表单元格")
        edit["source_cell"]=cell
        item=restored[edit["serialized_index"]]
        field=edit["field"]
        edit["readback"]=item.text if field=="#text" else item.get(field)
        require(edit["readback"]==edit["after"],"序列化后读数不符")
        if field=="#text":
            require(cell["raw"].strip()==edit["after"],"应保留校准表报告的小数位与符号")
        chart_revision.assign(item,field,edit["before"])
    require(chart_revision.canonical(saved)==before,"反向还原后 XML 与原稿不符")
    constraints=case.get("constraints") or {}
    dpi=resolve_dpi(constraints,72 if "min_dpi" in constraints else 600,1200,72)
    with tempfile.TemporaryDirectory(dir=out) as folder:
        staging=Path(folder)
        svg=staging/"figure.svg"
        svg.write_bytes(amended)
        checks=chart_revision.export(svg,dpi)
        verified=audit(src,staging,base,tables,recalibrated=True)
        checks["bars"]=verify_bar_pdf(svg,verified)
        notes=["# 柱形读数校准","",f"原稿 {src.name}。对每根柱使用原纵轴比例及零基线，保持柱宽和标注间距。",""]
        for edit in changes:
            c=edit["source_cell"]
            notes.append(f"- {edit['category']} / {edit['series']} · {edit['field']} · {edit['before']} → "
                         f"{edit['after']}（{c['file']} 第 {c['line']} 行，{c['column']} 列）")
        (staging/"notes.md").write_text("\n".join(notes)+"\n","utf8")
        provenance=dict(source=src.name,source_sha256=sha256(original).hexdigest(),
                        output_sha256=sha256(amended).hexdigest(),plan_sha256=sha256(planfile.read_bytes()).hexdigest(),
                        restored_c14n_sha256=sha256(before).hexdigest(),edits=changes,serialized_verified=True,
                        unchanged_after_reversal=True)
        for name in ("edit_log.json","provenance.json"):
            chart_revision.dump(staging/name,provenance)
        result=dict(status="success",workflow="svg_revision",case_id=case.get("case_id") or case.get("id") or src.stem,
                    artifacts=dict(editable="figure.svg",exports=["figure.pdf","figure.png","figure.tiff"]),
                    sources=[dict(file=src.name,sha256=sha256(original).hexdigest())],
                    export_checks=checks,reason="已按源表校准柱高和读数，反向还原与原稿一致。",
                    reason_code=None,uncertainty=[],change_log=changes,
                    qa=dict(verified_edits=len(changes),unchanged_after_reversal=True,calibrated_bars=len(selected)))
        if not checks["bars"]["ok"]:
            result.update(status="partial",reason="PDF 柱形或文字与修改后的 SVG 不完全一致，请复核。",
                          reason_code="deliverable_check_failed")
            result["uncertainty"].append(dict(reason="bar_export_mismatch",detail=checks["bars"]["failed"]))
        chart_revision.add_contract(result,case)
        chart_revision.dump(staging/"result.json",result)
        chart_revision.publish(staging,out)
        return result


def verify_bar_pdf(svg,chart):
    """Check actual PDF fills, positions, labels, clipping and any new overlaps."""
    tree=etree.fromstring(svg.read_bytes())
    elements=list(tree.iter())
    failures=[]
    with pymupdf.open(svg.with_suffix(".pdf")) as pdf:
        page=pdf[0]
        vb=[float(v) for v in tree.get("viewBox","").replace(","," ").split()]
        if not vb:
            vb=[0,0,*[number(tree.get(k).removesuffix("px")) for k in ("width","height")]]
        x,y,w,h=vb
        scale=min(page.rect.width/w,page.rect.height/h)
        dx=(page.rect.width-w*scale)/2-x*scale
        dy=(page.rect.height-h*scale)/2-y*scale
        drawings=page.get_drawings()
        items=[line for b in page.get_text("dict",flags=0,clip=pymupdf.INFINITE_RECT())["blocks"]
               for line in b.get("lines",[]) if line["spans"]]
        for mark in chart["mapping"]:
            bar=elements[mark["bar_index"]]
            label=elements[mark["label_index"]]
            left,top=dx+number(bar.get("x","0"))*scale,dy+number(bar.get("y","0"))*scale
            right=left+number(bar.get("width"))*scale
            box=pymupdf.Rect(left,top,right,top+mark["height"]*scale)
            color=mark["color"]
            if re.fullmatch("#[a-f0-9]{3}",color):
                color="#"+"".join(c*2 for c in color[1:])
            code=mark["bar_locator"]
            if not re.fullmatch("#[a-f0-9]{6}",color):
                failures.append(code+" color")
                continue
            rgb=tuple(int(color[k:k+2],16)/255 for k in (1,3,5))
            if mark["height"] and not any(d.get("fill") and len(d["fill"])==3
                    and max(abs(a-b) for a,b in zip(d["fill"],rgb))<.01
                    and max(abs(a-b) for a,b in zip(d["rect"],box))<.5 and page.rect.contains(d["rect"])
                    for d in drawings):
                failures.append(code+" geometry or fill")
            matches=[line for line in items if "".join(s["text"] for s in line["spans"]).strip()==mark["label"]
                     and abs(line["spans"][0]["origin"][1]-(dy+scale*number(label.get("y"))))<.5
                     and left-.5<sum(line["bbox"][::2])/2<right+.5 and page.rect.contains(line["bbox"])]
            if len(matches)!=1:
                failures.append(code+" label")
            elif any(other is not matches[0] and pymupdf.Rect(other["bbox"]).intersects(matches[0]["bbox"])
                     for other in items):
                failures.append(code+" overlapping labels")
    return dict(ok=not failures,failed=failures,checked=len(chart["mapping"]))


def revision_dimensions(out,case,result):
    from PIL import Image
    limits=case.get("constraints") or {}
    target=limits.get("canvas_px")
    checks=result["export_checks"]
    if not result["artifacts"].get("exports"):
        return
    problems=[]
    with pymupdf.open(out/"figure.pdf") as pdf:
        page=pdf[0]
        if target is not None:
            allowed=(isinstance(target,list) and len(target)==2 and
                     all(type(n) is int and n>0 for n in target) and target[0]*target[1]<=80_000_000)
            if allowed:
                w,h=target
                scale=min(w/page.rect.width,h/page.rect.height)
                allowed=max(w-scale*page.rect.width,h-scale*page.rect.height)<.51
            if not allowed:
                problems.append("原比例与目标像素不符或像素约束无效")
            elif list(target)!=checks.get("pixels"):
                pix=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),alpha=False)
                image=Image.frombytes("RGB",(pix.width,pix.height),pix.samples)
                if image.size!=(w,h):
                    image=image.resize((w,h),Image.Resampling.LANCZOS)
                image.save(out/"figure.png",dpi=(checks["dpi"],)*2)
                image.save(out/"figure.tiff",dpi=(checks["dpi"],)*2,compression="tiff_lzw")
                checks.update(pixels=[w,h],pixels_per_source_inch=round(scale*72,3))
        if "canvas_mm" in limits:
            if target is not None and (not isinstance(target,list) or len(target)!=2 or
                    any(type(n) is not int for n in target) or
                    any(abs(a*checks["dpi"]/25.4-b)>.51 for a,b in zip(limits["canvas_mm"],target))):
                problems.append("像素、毫米和 dpi 相互冲突")
            physical=[n*25.4/72 for n in (page.rect.width,page.rect.height)]
            if len(limits["canvas_mm"])!=2 or any(abs(a-b)>.05 for a,b in zip(limits["canvas_mm"],physical)):
                problems.append("原图物理尺寸与工单不同")
        sizes=[s["size"] for b in page.get_text("dict",flags=0)["blocks"]
               for line in b.get("lines",[]) for s in line["spans"] if s["text"].strip()]
        checks["min_font_pt"]=round(min(sizes,default=0),3)
        if checks["min_font_pt"]+.01<float(limits.get("min_font_pt",0)):
            problems.append("最小字号低于工单要求")
    with Image.open(out/"figure.png") as image, Image.open(out/"figure.tiff") as tif:
        checks["raster_readback"]=dict(pixels=list(image.size),mode=image.mode,dpi=list(image.info.get("dpi",())),
                                      tiff_equal=tif.size==image.size and tif.tobytes()==image.tobytes())
    if not checks["raster_readback"]["tiff_equal"]:
        problems.append("PNG 与 TIFF 像素不一致")
    if problems:
        result["uncertainty"].append(dict(reason="revision_dimensions",detail=problems))
        result.update(status="partial",reason_code="constraint_conflict",reason="；".join(problems))


def run_case(case,input_dir,out_dir,stage="auto"):
    out=Path(out_dir)
    from kernel.reliability import InputIssue
    base=Path(input_dir).resolve()
    if out.resolve().is_relative_to(base):
        return dict(case_id=case.get("case_id","unknown"),status="failed",
                    reason_code="constraint_conflict",reason="修订输出目录必须与输入目录分开。")
    out.mkdir(parents=True,exist_ok=True)
    tables=source_tables(case)
    request=None
    try:
        if stage!="prepare":
            request=_proof_request(case,base,tables)
        result=(_repair_bars(case,base,out,tables,request) if request else
                chart_revision.run_case(case,input_dir,out_dir,stage))
        revision_dimensions(out,case,result)
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError,ArithmeticError,
            OSError,etree.Error,csv.Error,InputIssue,RuntimeError) as exc:
        result=dict(case_id=case.get("case_id","unknown"),workflow="svg_revision",
                    status="failed",reason=str(exc),reason_code="constraint_conflict",
                    uncertainty=[dict(reason="revision_unverified",detail=str(exc))],
                    artifacts={"editable":None,"exports":[]},sources=[],change_log=[],qa={},export_checks={})
        chart_revision.add_contract(result,case)
        with tempfile.TemporaryDirectory(dir=out) as folder:
            stage_dir=Path(folder)
            chart_revision.dump(stage_dir/"result.json",result)
            chart_revision.publish(stage_dir,out)
    if stage=="prepare" or result["status"]=="failed":
        return result
    if (out/"figure.png").is_file():
        result["artifacts"]["previews"]=["figure.png"]
    result["artifacts"].update(notes="notes.md",provenance="provenance.json",edit_log="edit_log.json")
    result["case_files"]={p.name:sha256(p.read_bytes()).hexdigest() for p in (base/"case.json",base/"task.md") if p.is_file()}
    pending={x.get("field") for x in result["uncertainty"] if x.get("reason")=="contract_unresolved"}
    goods={"图表":result["artifacts"]}
    if tables or pending.intersection({"图例","统计标注","数据映射表","data_mapping","source_mapping"}):
        try:
            rows=audit(Path(input_dir)/case['svg_revision']['source'],out,input_dir,tables,recalibrated=bool(request))
        except (ValueError,TypeError,KeyError,OSError,AttributeError,etree.Error,csv.Error) as exc:
            result["uncertainty"].append(dict(reason="bar_mapping_unverified",detail=str(exc)))
            if tables and result["status"]=="success":
                result.update(status="partial",reason_code="semantic_incomplete",reason=str(exc))
        else:
            if "table" in rows:
                ref=dict(rows["table"],id="calibration",cells=[r["source_cell"] for r in rows["mapping"]])
                result["sources"].append(ref)
                if isinstance(result.get("来源与定位"),list) and result["来源与定位"] is not result["sources"]:
                    result["来源与定位"].append(ref)
            chart_revision.dump(out/"bar_readback.json",rows)
            result["artifacts"]["bar_readback"]="bar_readback.json"
            result["qa"]["bar_count"]=len(rows["mapping"])
            goods.update({"数据映射表":rows["mapping"],"data_mapping":rows["mapping"],"source_mapping":rows["mapping"],
                          "图例":dict(series=rows["legend"],axis=rows["axis"]),
                          "统计标注":dict(reported_values=[r["label"] for r in rows["mapping"]],
                                      scope=rows["scope"],source="bar_readback.json")})
    covered=pending.intersection(goods)
    for key in covered:
        result[key]=goods[key]
    result["uncertainty"]=[x for x in result["uncertainty"] if not
        (x.get("reason")=="contract_unresolved" and x.get("field") in covered)]
    report=result["_contract_report"]
    report["covered"]+=len(covered)
    report["fallback"]-=len(covered)
    for row in report["mapped"]:
        if row["field"] in covered:
            row["handler"]="bar_readback" if row["field"]!="图表" else "figure"
    if (not report["fallback"] and result.get("reason_code")=="semantic_incomplete"
            and not result["uncertainty"]):
        result.update(status="success",reason_code=None,reason="原图按已核实的修订项更新，所需字段已回读。")
    chart_revision.dump(out/"result.json",result)
    return result

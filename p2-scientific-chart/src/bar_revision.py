"""Read back a labelled, linear, grouped bar SVG after a proof correction."""
from hashlib import sha256
from pathlib import Path
import json
import csv
import math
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
        candidates=sorted((x(t),val(t)) for t in items(series,"text")
                          if x(t)>=x(swatch)+width(swatch) and y(swatch)-1<=y(t)<=y(swatch)+number(swatch.get("height","0"))+4)
        require(candidates and candidates[0][1], "系列色块没有对应文字")
        legend[rgb]=candidates[0][1]
    require(legend and len(set(legend.values()))==len(legend), "无法区分图例")
    marks=items(bars,"rect")
    require(marks and all(width(t)>0 for t in marks),"没有可校核的柱形")
    baseline=max(y(t)+number(t.get("height")) for t in marks)
    require(all(abs(y(t)+number(t.get("height"))-baseline)<0.25 for t in marks), "各柱未共享基线")
    require(any(abs(v)<1e-9 and abs(baseline-loc)<min(12,factor*(v1-v0)*0.15) for v,_,loc in ticks),
            "柱状图不是明确的零基线")
    categories=sorted((x(t),val(t)) for t in text if y(t)>baseline+5 and x(t)>max(x0 for _,x0,_ in ticks))
    require(categories and len(set(k for _,k in categories))==len(categories),"横轴类别不唯一")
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
        used.add(label)
        require((group,rgb) not in pairs,"类别和系列不能重复")
        pairs.add((group,rgb))
        value=number(val(label))
        height=number(bar.get("height"))
        require(abs(height-value*factor)<=0.51, "柱高与原图读数不一致")
        data.append(dict(category=group,series=legend[rgb],color=rgb,value=value,
                         label=val(label),height=height,y_units_per_value=factor,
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
    head=[h.strip() for h in next(rows,[])]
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
        if not record:
            continue
        require(len(record)==len(head) and all(c.strip() for c in record),f"校准表第 {line} 行有缺项")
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


def audit(src,out,folder=None,tables=()):
    original=src.read_bytes()
    old=read_bars(original)
    new=read_bars((out/"figure.svg").read_bytes())
    signature=lambda rows:[(r["color"],r["height"],r["value"]) for r in rows["mapping"]]
    require(signature(old)==signature(new) and old['ticks']==new['ticks'], "校订前后数据或刻度不同，需复核源表")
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


def run_case(case,input_dir,out_dir,stage="auto"):
    out=Path(out_dir)
    result=chart_revision.run_case(case,input_dir,out_dir,stage)
    if stage=="prepare" or result["status"]=="failed":
        return result
    pending={x.get("field") for x in result["uncertainty"] if x.get("reason")=="contract_unresolved"}
    goods={"图表":result["artifacts"]}
    tables=source_tables(case)
    if tables or pending.intersection({"图例","统计标注","数据映射表"}):
        try:
            rows=audit(Path(input_dir)/case['svg_revision']['source'],out,input_dir,tables)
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
            goods.update({"数据映射表":rows["mapping"],"图例":dict(series=rows["legend"],axis=rows["axis"]),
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

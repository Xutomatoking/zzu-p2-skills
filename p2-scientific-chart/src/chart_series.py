"""Stable series encoding, category spans and readback of interval chart exports."""
from colorsys import hls_to_rgb
from itertools import groupby
from math import isclose


def series_key(rows):
    """First-seen order follows the actual plot, including explicit reordering."""
    palette = ("#00679B", "#B04F00", "#007E65", "#864A92", "#794023", "#404570", "#8D364A")
    result = {}
    for row in rows:
        name = row.get("series")
        if not name or name in result:
            continue
        i = len(result)
        if i < len(palette):
            color = palette[i]
        else:
            rgb = hls_to_rgb((i * 0.618034) % 1, 0.35, 0.67)
            color = "#" + "".join(f"{round(c * 255):02X}" for c in rgb)
        marker="bar" if row.get("chart_type")=="bar" else ("ring" if i % 2 else "solid")
        result[name] = dict(color=color, marker=marker, svg_id=f"series_{i+1}")
    return result


def category_runs(rows):
    """Keep repeated non-adjacent categories separate. Never silently sort the data."""
    for name, block in groupby(enumerate(rows, 1), key=lambda pair: pair[1]["category"]):
        positions = [i for i, _ in block]
        yield name, positions[0], positions[-1]


def audit_series(root, marks, groups, index):
    """Audit category assignment and point, cap and legend colors apart from hashes."""
    key = series_key(groups)
    if not key:
        return []
    failed = []
    if len(set(e["color"] for e in key.values())) != len(key):
        failed.append("duplicate series colors")
    grid = root.find(".//*[@id='axis-zero']")
    if grid is None:
        return ["missing axis"]
    left = float(grid.get("x1"))
    runs=list(category_runs(groups))
    gap = 32 if len(runs)>1 and any(a<b for _,a,b in runs) else 0
    step = (float(grid.get("x2")) - left - gap*(len(runs)-1)) / len(groups)
    if step<=0:
        return ["invalid group pitch"]
    def centered(node, x):
        return node is not None and isclose(float(node.get("x", "nan")), x, abs_tol=1e-6)
    def marker(name, item):
        dot, ring = marks.get(name), marks.get(name + "_core")
        if dot is None or dot.get("fill") != item["color"]:
            return False
        if item["marker"] == "solid":
            return ring is None
        return (ring is not None and ring.get("fill") == "white"
                and all(dot.get(k) == ring.get(k) for k in ("cx", "cy"))
                and 0 < float(ring.get("r")) < float(dot.get("r")))
    for name, item in key.items():
        label = marks.get(item["svg_id"])
        if label is None or label.text != name or not marker(item["svg_id"] + "_dot", item):
            failed.append("legend: " + name)
    for ordinal,(category, start, end) in enumerate(runs):
        origin=left+ordinal*gap
        label_id = f"category_{start}"
        label = marks.get(label_id)
        if not centered(label, origin + step * (start + end - 1) / 2) or label.text != category:
            failed.append("category: " + category)
        for i in range(start, end + 1):
            g = groups[i-1]
            item = key[g["series"]]
            note = marks.get(f"note0-{i}")
            good = (centered(note, origin + step * (i - 0.5)) and
                    note.get("data-series") == g["series"] and note.get("data-category") == category and
                    g["group"] == f"{category} / {g['series']}")
            if g["mean"] is not None:
                good &= marker(f"mean-{i}", item)
                if None not in (g["lower"], g["upper"]):
                    for role in ("interval", "lower", "upper"):
                        element = marks.get(f"{role}-{i}")
                        good &= element is not None and element.get("stroke") == item["color"]
            if not good:
                failed.append(g["group"])
            related = [label_id, item["svg_id"], item["svg_id"] + "_dot",
                       item["svg_id"] + "_dot_core", f"mean-{i}_core"]
            index[i-1].update(category=category, series=g["series"], color=item["color"])
            index[i-1]["svg_ids"].extend(k for k in related if k in marks)
    return list(dict.fromkeys(failed))


def check_pdf_series(svg, page, groups):
    """Verify actual PDF text positions and vector fills, including the legend."""
    import pymupdf
    key = series_key(groups)
    if not key:
        return None
    elements = {node.get("id"): node for node in svg.iter() if node.get("id")}
    _, _, width, height = map(float, svg.get("viewBox").split())
    scale = min(page.rect.width / width, page.rect.height / height)
    dx, dy = (page.rect.width - width * scale) / 2, (page.rect.height - height * scale) / 2
    lines = [line for b in page.get_text("dict", flags=0)["blocks"] for line in b.get("lines", [])]
    drawings = page.get_drawings()
    defects, boxes = [], []
    def check_label(name, label):
        node = elements[name]
        x = dx + scale * float(node.get("x"))
        y = dy + scale * float(node.get("y"))
        for line in lines:
            box = pymupdf.Rect(line["bbox"])
            origin = line["spans"][0]["origin"]
            anchor = (box.x0 + box.x1)/2 if node.get("text-anchor") == "middle" else origin[0]
            content = "".join(s["text"] for s in line["spans"])
            if (abs(origin[1] - y) < 1 and abs(anchor - x) < 1 and
                    " ".join(content.split()) == " ".join(label.split()) and page.rect.contains(box)):
                if any(box.intersects(other) for other in boxes):
                    defects.append(name + " overlaps a label")
                boxes.append(box)
                return
        defects.append(name + " missing, misplaced or clipped")

    def check_dot(name, color):
        dot = elements[name]
        x = dx + scale * float(dot.get("cx"))
        y = dy + scale * float(dot.get("cy"))
        diameter = scale * 2 * float(dot.get("r"))
        rgb = tuple(int(color[i:i+2], 16) / 255 for i in (1, 3, 5))
        for drawing in drawings:
            fill = drawing.get("fill")
            box = drawing["rect"]
            if (fill and len(fill) == 3 and max(abs(a-b) for a,b in zip(fill, rgb)) < 0.005
                    and abs((box.x0 + box.x1) / 2 - x) < 0.2 and abs((box.y0 + box.y1) / 2 - y) < 0.2
                    and abs(box.width - diameter) < 0.2 and abs(box.height - diameter) < 0.2
                    and page.rect.contains(box)):
                return
        defects.append(name + " missing or wrong color")

    for name, item in key.items():
        check_label(item["svg_id"], name)
        check_dot(item["svg_id"] + "_dot", item["color"])
    for name, start, _ in category_runs(groups):
        check_label(f"category_{start}", name)
    for i, g in enumerate(groups, 1):
        if g["mean"] is not None:
            check_dot(f"mean-{i}", key[g["series"]]["color"])
        check_label(f"note0-{i}", elements[f"note0-{i}"].text)
    return dict(ok=not defects, failed=defects, legend=key, checked_labels=len(boxes),
                plotted_points=sum(g["mean"] is not None for g in groups))


# Time courses and grouped bars use the same statistics as the point renderer.
# Values and intervals sit in a separate table inside the editable figure.
# This lets even crossing lines and very short intervals remain readable.
import math
from xml.etree import ElementTree as ET


def arrange(rows, kind):
    """Group intact source records, never interpolate or jitter quantitative x."""
    names=list(dict.fromkeys(r.get("category",r["group"]) for r in rows))
    if kind=="line":
        try:
            xs=[float(n.replace("−","-")) for n in names]
        except ValueError as exc:
            raise ValueError("折线图须使用实际数值横轴，并注明单位") from exc
        if len(xs)<2 or not all(math.isfinite(x) for x in xs) or len(set(xs))!=len(xs):
            raise ValueError("折线横轴至少要有两个有限值，不能以不同写法重复同一横坐标")
        names=[n for x,n in sorted(zip(xs,names))]
    levels=list(dict.fromkeys(r.get("series") for r in rows))
    for row in rows:
        key=row.get("category",row["group"])
        row.update(chart_type=kind,category_index=names.index(key),
                   series_index=levels.index(row.get("series")))
        if kind=="line":
            row["x_value"]=float(key.replace("−","-"))
    # Retain ledger order and original source locations. Geometric order has
    # its own explicit indices, including absent combinations.
    return names,levels


def table_geometry(rows,kind):
    cats={r["category_index"]:r.get("category",r["group"]) for r in rows}
    levels={r["series_index"]:r.get("series") for r in rows}
    cats=[cats[k] for k in range(len(cats))]
    levels=[levels[k] for k in range(len(levels))]
    placements={(r["category_index"],r["series_index"]):i for i,r in enumerate(rows,1)}
    paths=[]
    if kind=="line":
        for level in range(len(levels)):
            prev=None
            for j in range(len(cats)):
                cur=placements.get((j,level))
                if cur and rows[cur-1]["mean"] is None:
                    cur=None
                if prev and cur:
                    paths.append((prev,cur))
                prev=cur
    return cats,levels,placements,paths


def axis_ticks(lo,hi):
    raw=(hi-lo or 1)/5
    power=10**math.floor(math.log10(raw))
    step=next(f*power for f in (1,2,2.5,5,10) if f*power>=raw)
    first=math.floor(lo/step+1e-11)
    last=max(first+1,math.ceil(hi/step-1e-11))
    return [k*step for k in range(first,last+1)]


def _extent(s,size):
    import pymupdf
    return sum(size if ord(c)>255 else pymupdf.get_text_length(c,fontsize=size) for c in s)*1.06


def _mark_positions(kind,cats,levels,rows,left,right):
    group_width=(right-left)/len(cats)
    tick=lambda k:left+group_width*(k+.5)
    bar_step=group_width*(.58 if kind=="point" else .76)/len(levels)
    bar_width=min(58,bar_step*.78)
    if kind=="line":
        start,stop=(float(cats[j].replace("−","-")) for j in (0,-1))
        def value_pos(k):
            v=float(cats[k].replace("−","-"))
            return left+12+(v-start)*(right-left-24)/(stop-start)
        return [value_pos(r["category_index"]) for r in rows],bar_width,tick
    return [tick(r["category_index"])+(r["series_index"]-(len(levels)-1)/2)*bar_step
            for r in rows],bar_width,tick


def render_profile(rows,args,comparisons,display):
    """Single editable figure with a quantitative or categorical x scale."""
    kind=args.chart_type
    cats,levels,placements,paths=table_geometry(rows,kind)
    series=series_key(rows)
    styles=series or {None:dict(color="#00679B",marker="solid",svg_id="series_1")}
    values=[r[k] for r in rows if r["mean"] is not None for k in ("mean","lower","upper") if r[k] is not None]
    if not values:
        raise ValueError("没有可绘制的均值")
    ticks=axis_ticks(min(values+[0]),max(values+[0]))
    unit=args.unit
    xname=args.x_label or args.group
    yname=(args.y_label+" ("+unit+")") if args.y_label else unit
    error=args.ci_label if args.error_kind=="CI" else args.error_kind
    method="Weighted mean" if args.weight else "Mean"
    if args.error_kind!="NONE":
        method+=(" with " if args.error_kind=="CI" else " ± ")+error
    if args.subject:
        method+=f"   |   Independent unit: {args.subject}"
    if args.weight and args.weight_kind=="relative":
        method+="   |   n = positive-weight rows"
    if args.weight and args.weight_kind=="frequency":
        method+="   |   n = frequency sum"
    zh=any("\u4e00"<=c<="\u9fff" for c in args.title)
    if args.error_kind=="CI":
        if zh:
            method="均值与 "+args.ci_label
        if any(r.get("asymmetric") for r in rows):
            method+="   |   "+("含非对称区间，按原表上下限绘制" if zh else "Asymmetric bounds as reported")
    title=args.title
    if kind=="point" and not args.y_label:
        if not title.endswith(("("+unit+")","（"+unit+"）","["+unit+"]")):
            title+=" ("+unit+")"
        subtitle=method
    else:
        subtitle=yname+"   |   "+method
    target=args.min_font_pt
    if not math.isfinite(target) or target<0:
        raise ValueError("无效的字号限制")
    if args.canvas_mm:
        w,h=args.canvas_mm
        if not all(math.isfinite(a) and a>0 for a in (w,h)) or w*h*(args.dpi/25.4)**2>80000000:
            raise ValueError("请核对物理尺寸及分辨率")
    def entry(r):
        val=lambda x:"NR" if x is None else display[x]
        first=val(r["mean"])
        if args.error_kind=="CI":
            second=f"[{val(r['lower'])}, {val(r['upper'])}]"
        elif args.error_kind!="NONE":
            second="± "+val(r["error"])
        else:
            second=""
        count="n = "+("NR" if r["n"] is None else str(r["n"]))
        return first,second,count
    entries=[entry(r) for r in rows]
    missing=any("NR" in value for item in entries for value in item)
    empty=len(placements)<len(levels)*len(cats)
    caption=("NR = not reported or unavailable" if missing else "")
    if empty:
        caption+=("   |   " if caption else "")+"— = no source row"
    lane_title=lambda name:name if name else "Mean"
    # In a multi-series table, keep room for series names in their own stub.
    left=max(62,22+max(_extent(f"{v:.6g}",12) for v in ticks),
             40+max(_extent(lane_title(v),13) for v in levels))
    if kind=="point":
        left=max(left,_extent("0 "+unit,12)+21)
    stub=left
    cell_width=max(78,max(_extent(n,13)+15 for n in cats),
                   max(_extent(value,12)+15 for item in entries for value in item))
    if kind=="point":
        cell_width=max(cell_width, len(levels)*(max(_extent(v[0],13) for v in entries)+20)/.58)
    legend_width=sum(_extent(n,14)+45 for n in series)
    widest=max([_extent(e["label"],12)+52 for e in comparisons]+[0])
    # Reserve room for every glyph, then use only the plot height needed to
    # fit requested print type. Do not shrink a large figure to fit a short page.
    if args.canvas_mm and target:
        allowable_width=w*72/25.4*12/target
        allowable_height=h*72/25.4*12/target
    else:
        allowable_width=allowable_height=float("inf")
    base_width=min(665,max(345,allowable_width-1))
    width=math.ceil(max(base_width,stub+len(cats)*cell_width+25,legend_width+65,widest,
                         _extent(title,21)+64,_extent(subtitle,14)+70,_extent(xname,13)+52))
    top=90+(21 if series else 0)+len(comparisons)*37
    row_h=61 if args.error_kind!="NONE" and kind!="point" else 42
    bottom_space=(94 if kind=="line" else 67)+row_h*len(levels)+(22 if caption else 0)
    preferred_height=math.floor(min(190,max(102,allowable_height-top-bottom_space-1)))
    if kind=="point":
        preferred_height=max(preferred_height,30*(len(ticks)-1))
    height=top+bottom_space+preferred_height
    if args.canvas_mm:
        height=max(height,min(height+330,round(width*h/w)))
        width=max(width,min(width+320,round(height*w/h)))
    if not args.canvas_mm and width*height*(args.dpi/72)**2>80000000:
        raise ValueError("图面超出位图预算，请分面或指定尺寸")
    bottom=height-bottom_space
    right=width-25
    scale=(bottom-top)/(ticks[-1]-ticks[0])
    zero=bottom+ticks[0]*scale
    y=lambda value:zero-scale*value
    positions,bar_width,cell=_mark_positions(kind,cats,levels,rows,left,right)
    svg=ET.Element("svg",xmlns="http://www.w3.org/2000/svg",width=str(width),height=str(height),
                   viewBox=f"0 0 {width} {height}")
    if args.canvas_mm:
        svg.set("width",f"{w:.12g}mm")
        svg.set("height",f"{h:.12g}mm")
    for k,v in dict(kind=kind,scale=scale,zero=zero,left=left,right=right).items():
        svg.set("data-"+k,str(v))
    def item(parent,tag,**attrs):
        return ET.SubElement(parent,tag,{k.replace("_","-"):str(v) for k,v in attrs.items()})
    def group(name,**attrs):
        return item(svg,"g",id="layer_"+name,**attrs)
    def text(parent,key,x,yy,s,size=12,align="middle",fill="#172D3D",**attrs):
        n=item(parent,"text",id=key,x=x,y=yy,text_anchor=align,font_size=size,font_family="sans-serif",fill=fill,**attrs)
        n.text=s
    def line(parent,key,x1,y1,x2,y2,color,sw=1,**attrs):
        return item(parent,"line",id=key,x1=x1,y1=y1,x2=x2,y2=y2,stroke=color,stroke_width=sw,**attrs)
    def point(parent,key,x,yy,r,style):
        item(parent,"circle",id=key,cx=x,cy=yy,r=r,fill=style["color"])
        if style["marker"]=="ring":
            item(parent,"circle",id=key+"_core",cx=x,cy=yy,r=r*.55,fill="white")
    header=group("caption")
    item(header,"rect",x=0,y=0,width=width,height=height,fill="#FFFFFF")
    text(header,"title",24,31,title,21,"start",font_weight="bold")
    text(header,"convention",24,55,subtitle,14,"start","#41596B")
    if series:
        legend=group("series_key")
        cursor=24
        for name,style in series.items():
            key=style["svg_id"]
            if kind=="point":
                point(legend,key+"_dot",cursor+11,76,5,style)
            elif kind=="line":
                line(legend,key+"_line",cursor,76,cursor+22,76,style["color"],2)
                point(legend,key+"_dot",cursor+11,76,4.5,style)
            else:
                item(legend,"rect",id=key+"_swatch",x=cursor,y=70,width=17,height=12,fill=style["color"])
            text(legend,key,cursor+29,81,name,14,"start")
            cursor+=_extent(name,14)+45
    for j,test in enumerate(comparisons):
        key=test["svg_id"]
        bracket=group(key,data_source=test["source"],data_line=test["line"])
        a,b=[positions[i-1] for i in test["indices"]]
        yy=top-21-37*(len(comparisons)-j-1)
        text(bracket,key+"_text",width/2,yy-6,test["label"])
        if abs(a-b)>.1:
            item(bracket,"path",id=key,d=f"M {a} {yy+5} V {yy} H {b} V {yy+5}",stroke="#456374",
                 stroke_width=1.6,fill="none")
        else:
            line(bracket,key,a,yy,a,yy+7,"#456374",1.6)
    axes=group("axes")
    if kind=="point":
        band=(right-left)/len(cats)
        for j in range(0,len(cats),2):
            item(axes,"rect",x=cell(j)-band/2,y=top,width=band,height=bottom-top+32,fill="#EFF5F8")
    for j,v in enumerate(ticks):
        yy=y(v)
        line(axes,"axis-zero" if v==0 else f"y-grid_{j}",left,yy,right,yy,
             "#4F6977" if v==0 else "#DBE4E9",1.35 if v==0 else .9)
        text(axes,f"y-tick_{j}",left-11,yy+4,"0 "+unit if kind=="point" and v==0 else f"{v:.6g}",12,"end","#41596B")
    if kind=="line":
        # Retain true coordinates; an equal-column data table supplies exact
        # values independently when closely spaced x ticks would collide.
        labels=[(positions[next(i for i,r in enumerate(rows) if r["category_index"]==j)],cat)
                for j,cat in enumerate(cats)]
        previous=-math.inf
        for j,(x,cat) in enumerate(labels):
            line(axes,f"tick_{j}",x,bottom,x,bottom+5,"#4F6977")
            half=_extent(cat,12)/2
            if j!=len(labels)-1 and (x-half<previous or x+half+5>labels[-1][0]-_extent(cats[-1],12)/2):
                continue
            text(axes,f"x-tick_{j}",x,bottom+20,cat)
            previous=x+half+6
        text(axes,"x-title",(left+right)/2,bottom+40,xname,13)
    trend=group("trends")
    for a,b in paths:
        style=styles[rows[a-1].get("series")]
        line(trend,f"segment_{a}_{b}",positions[a-1],y(rows[a-1]["mean"]),positions[b-1],
             y(rows[b-1]["mean"]),style["color"],2.5,data_role="trend",data_from=a,data_to=b)
    header_y=bottom+(67 if kind=="line" else 23)
    table=group("labels")
    line(table,"table-rule",20,header_y+10,right,header_y+10,"#AEC1CB")
    for j,name in enumerate(cats):
        text(table,f"category_{j+1}",cell(j),header_y,name,13,font_weight="bold")
    for k,name in enumerate(levels):
        yy=header_y+10+k*row_h
        style=styles[name]
        if k%2==0:
            item(table,"rect",x=20,y=yy+1,width=right-20,height=row_h-2,fill="#F1F6F8")
        text(table,f"row_{k+1}",30,yy+row_h/2+4,lane_title(name),13,"start",style["color"],font_weight="bold")
        for j in range(len(cats)):
            if (j,k) not in placements:
                text(table,f"absent_{j}_{k}",cell(j),yy+row_h/2+4,"—")
    if kind in ("bar","point"):
        text(axes,"x-title",(left+right)/2,header_y+10+row_h*len(levels)+20,xname,13)
    if caption:
        text(table,"missing",22,height-12,caption,12,"start","#41596B")
    for i,(r,x,entry_values) in enumerate(zip(rows,positions,entries),1):
        j,k=r["category_index"],r["series_index"]
        style=styles[r.get("series")]
        color=style["color"]
        g=group(f"observation_{i}",data_source=r["source"],data_group=r["group"],
                data_rows=",".join(map(str,r["rows"])),data_value_field=r["source_fields"]["value"])
        if r["mean"] is not None:
            yy=y(r["mean"])
            if kind=="bar":
                item(g,"rect",id=f"mean-{i}",x=x-bar_width/2,y=min(zero,yy),width=bar_width,
                     height=abs(zero-yy),fill=color,data_role="bar")
                if not r["mean"]:
                    line(g,f"zero-{i}",x-bar_width/2,zero,x+bar_width/2,zero,color,3)
            if r["lower"] is not None and r["upper"] is not None:
                hi,lo=y(r["upper"]),y(r["lower"])
                cap=min(6,bar_width*.42) if kind=="bar" else 5
                # A white underlay keeps both halves of a bar's interval legible.
                for prefix,tone,sw in ([("halo-","white",4),("","#172D3D",1.8)] if kind=="bar" else [("",color,1.9)]):
                    line(g,f"{prefix}interval-{i}",x,hi,x,lo,tone,sw)
                    for label,bound in (("upper",hi),("lower",lo)):
                        line(g,f"{prefix}{label}-{i}",x-cap,bound,x+cap,bound,tone,sw)
            if kind in ("line","point"):
                radius=4.7
                if r["lower"] is not None and r["upper"] is not None:
                    span=scale*(r["upper"]-r["lower"])
                    if span>0:
                        radius=max(1.5,min(radius,.24*span))
                point(g,f"mean-{i}",x,yy,radius,style)
        cx=cell(j)
        cy=header_y+10+k*row_h
        val,bounds,count=entry_values
        if kind=="point" and r["mean"] is not None:
            # Use the nearest clear text baseline. Never cut the grid or hide
            # the sign of a near-zero value behind the reference line.
            yy=y(r["mean"])
            candidates=[yy+4,yy-8,yy+17,yy-16,yy+23,yy-22,yy+29]
            valid=[v for v in candidates if top-2<v<bottom+14 and
                   not any(v-16<y(t)<v+6 for t in ticks)]
            position=valid[0] if valid else yy+4
            text(g,f"value-{i}",x+11,position,val,13,"start",color,font_weight="bold")
        else:
            text(g,f"value-{i}",cx,cy+16,val,13,fill=color,font_weight="bold")
        if bounds:
            text(g,f"note1-{i}",cx,cy+(16 if kind=="point" else 33),bounds,12,fill=color if kind=="point" else "#172D3D")
        text(g,f"note0-{i}",cx,cy+row_h-9,count,12,fill="#41596B")
    return ET.tostring(svg,encoding="utf-8",xml_declaration=True)



def audit_profile(root,marks,rows,index,display):
    """Independently invert vectors and visible ticks to check data values."""
    kind=rows[0]["chart_type"]
    cats,levels,placements,paths=table_geometry(rows,kind)
    series=series_key(rows)
    failed=[]
    zero=float(marks["axis-zero"].get("y1"))
    left=float(marks["axis-zero"].get("x1"))
    right=float(marks["axis-zero"].get("x2"))
    tick_values={int(key.split("_")[1]):float(n.text.split()[0]) for key,n in marks.items() if key.startswith("y-tick_")}
    tick_y={j:float(marks["axis-zero" if v==0 else f"y-grid_{j}"].get("y1")) for j,v in tick_values.items()}
    scale=(tick_y[0]-tick_y[len(tick_values)-1])/(max(tick_values.values())-min(tick_values.values()))
    close=lambda a,b:isclose(float(a),float(b),abs_tol=1e-5)
    if scale<=0 or not all(close(zero-scale*v,tick_y[k]) for k,v in tick_values.items()):
        failed.append("y scale")
    if not (close(zero,root.get("data-zero")) and close(scale,root.get("data-scale")) and root.get("data-kind")==kind):
        failed.append("scale metadata")
    if kind=="line":
        xs=[float(n.replace("−","-")) for n in cats]
        if any(a>=b for a,b in zip(xs,xs[1:])):
            failed.append("x order")
        for j,val in enumerate(xs):
            if not close((float(marks[f"tick_{j}"].get("x1"))-left-12)/(right-left-24),(val-xs[0])/(xs[-1]-xs[0])):
                failed.append("x axis")
    for j,name in enumerate(cats):
        if marks[f"category_{j+1}"].text!=name:
            failed.append(f"category {j+1}")
    for name,style in series.items():
        key=style["svg_id"]
        sample=marks[key+("_swatch" if kind=="bar" else "_dot")]
        if sample.get("fill")!=style["color"] or marks[key].text!=name:
            failed.append("legend "+name)
    actual={(int(n.get("data-from")),int(n.get("data-to"))) for n in marks.values() if n.get("data-role")=="trend"}
    if actual!=set(paths):
        failed.append("trajectory edges")
    for a,b in paths:
        seg=marks[f"segment_{a}_{b}"]
        for k,i in enumerate((a,b),1):
            mark=marks[f"mean-{i}"]
            if (not close(seg.get("x"+str(k)),mark.get("cx")) or
                    not close(seg.get("y"+str(k)),mark.get("cy")) or seg.get("stroke")!=mark.get("fill")):
                failed.append(seg.get("id"))
            index[i-1]["svg_ids"].append(seg.get("id"))
    def fmt(v):
        return "NR" if v is None else display[v]
    for i,r in enumerate(rows,1):
        cat,level=r["category_index"],r["series_index"]
        style=series.get(r.get("series"),dict(color="#00679B"))
        ink=style["color"]
        center=left+(right-left)*(cat+.5)/len(cats)
        index[i-1].update(category=cats[cat],series=levels[level],color=ink,chart_type=kind)
        index[i-1]["svg_ids"].extend([f"category_{cat+1}",f"row_{level+1}",f"layer_observation_{i}"])
        if "svg_id" in style:
            index[i-1]["svg_ids"].extend(k for k in marks if k==style["svg_id"] or k.startswith(style["svg_id"]+"_"))
        node=marks.get(f"mean-{i}")
        value=marks[f"value-{i}"]
        count=marks[f"note0-{i}"]
        ok=(value.text==fmt(r["mean"]) and value.get("fill")==ink and (kind=="point" or close(value.get("x"),center))
            and count.text=="n = "+("NR" if r["n"] is None else str(r["n"])) and close(count.get("x"),center))
        if r["error_kind"]!="NONE":
            bound=marks[f"note1-{i}"]
            exact=(f"[{fmt(r['lower'])}, {fmt(r['upper'])}]" if r["error_kind"]=="CI" else "± "+fmt(r["error"]))
            ok &= bound.text==exact and close(bound.get("x"),center)
        if r["mean"] is None:
            ok &= node is None and f"interval-{i}" not in marks
        else:
            ok &= node is not None and node.get("fill")==ink
            if node is None:
                failed.append(r["group"])
                continue
            if kind=="bar":
                x=float(node.get("x"))+float(node.get("width"))/2
                y=float(node.get("y"))
                h=float(node.get("height"))
                expected=center+(level-(len(levels)-1)*.5)*(right-left)*.76/(len(cats)*len(levels))
                ok &= (close(x,expected) and close(y,min(zero,zero-scale*r["mean"])) and
                       close(h,abs(r["mean"])*scale) and float(node.get("width"))>0)
            elif kind=="point":
                x=float(node.get("cx"))
                expected=center+(level-(len(levels)-1)*.5)*(right-left)*.58/(len(cats)*len(levels))
                ok &= close(x,expected) and close(node.get("cy"),zero-scale*r["mean"]) and close(value.get("x"),x+11)
                ok &= abs(float(value.get("y"))-float(node.get("cy")))<31
            else:
                x=float(node.get("cx"))
                ok &= (close(x,marks[f"tick_{cat}"].get("x1")) and close(node.get("cy"),zero-scale*r["mean"])
                       and close(r["x_value"],xs[cat]))
            interval=marks.get(f"interval-{i}")
            if None not in (r["lower"],r["upper"]):
                ok &= interval is not None and close(interval.get("x1"),x) and close(interval.get("x2"),x)
                for name,k in [("lower","y2"),("upper","y1")]:
                    c=marks.get(f"{name}-{i}")
                    yy=zero-scale*r[name]
                    ok &= (interval is not None and c is not None and close(interval.get(k),yy)
                           and close(c.get("y1"),yy) and close(c.get("y2"),yy)
                           and close((float(c.get("x1"))+float(c.get("x2")))/2,x))
            else:
                ok &= interval is None
        if not ok:
            failed.append(r["group"])
    return list(dict.fromkeys(failed))


def profile_pdf(svg,page,groups):
    """Match each text run and each chart vector to its actual PDF counterpart."""
    import pymupdf
    _,_,width,height=map(float,svg.get("viewBox").split())
    factor=min(page.rect.width/width,page.rect.height/height)
    dx,dy=(page.rect.width-factor*width)*.5,(page.rect.height-factor*height)*.5
    textlines=[line for b in page.get_text("dict",flags=0,clip=pymupdf.INFINITE_RECT())["blocks"]
               for line in b.get("lines",[]) if line["spans"]]
    drawings=page.get_drawings()
    def normalize(s):
        return " ".join(s.split())
    boxes={}
    checked=[]
    failures=[]
    def match_text(key,node):
        x,y=dx+factor*float(node.get("x")),dy+factor*float(node.get("y"))
        for line in textlines:
            if normalize("".join(span["text"] for span in line["spans"]))!=normalize(node.text):
                continue
            box=pymupdf.Rect(line["bbox"])
            center=dict(middle=(box.x0+box.x1)/2,start=box.x0,end=box.x1)[node.get("text-anchor")]
            if (abs(center-x)>.9 or abs(line["spans"][0]["origin"][1]-y)>.8 or not page.rect.contains(box)):
                continue
            for other,prev in boxes.items():
                overlap=box&prev
                if overlap.width>.4 and overlap.height>.4:
                    failures.append(f"labels overlap: {key}, {other}")
            boxes[key]=box
            return
        failures.append(f"unreadable or misplaced label: {key}")
    for node in svg.iter():
        key=node.get("id","")
        if not key:
            continue
        if node.tag.endswith("}text"):
            match_text(key,node)
            continue
        get=lambda k:float(node.get(k))
        if node.tag.endswith("}line"):
            x1,x2=sorted((get("x1"),get("x2")))
            y1,y2=sorted((get("y1"),get("y2")))
            field="color"
        elif node.tag.endswith("}rect"):
            x1,y1=get("x"),get("y")
            x2,y2=x1+get("width"),y1+get("height")
            if y2==y1:
                continue
            field="fill"
        elif node.tag.endswith("}circle"):
            x,y,r=get("cx"),get("cy"),get("r")
            x1,x2,y1,y2=x-r,x+r,y-r,y+r
            field="fill"
        else:
            continue
        color=node.get("fill" if field=="fill" else "stroke")
        rgb=(1,1,1) if color=="white" else tuple(int(color[i:i+2],16)/255 for i in (1,3,5))
        box=[dx+x1*factor,dy+y1*factor,dx+x2*factor,dy+y2*factor]
        for d in drawings:
            tone=d.get(field)
            if (tone and len(tone)==3 and max(abs(a-b) for a,b in zip(tone,rgb))<.005
                    and max(abs(a-b) for a,b in zip(d["rect"],box))<.18):
                if key.startswith("segment_"):
                    desired=((dx+factor*get("x1"),dy+factor*get("y1")),(dx+factor*get("x2"),dy+factor*get("y2")))
                    if not any(item[0]=="l" and math.dist(item[1],desired[0])<.2 and math.dist(item[2],desired[1])<.2
                               for item in d["items"]):
                        continue
                checked.append(key)
                break
        else:
            failures.append(f"vector mismatch: {key}")
    if svg.get("data-kind")=="point":
        ygrid=[dy+factor*float(n.get("y1")) for n in svg.iter() if n.get("id","").startswith(("y-grid_","axis-zero"))]
        for key,box in boxes.items():
            if key.startswith("value-") and any(box.y0<=yy<=box.y1 for yy in ygrid):
                failures.append("grid intersects "+key)
    return dict(ok=not failures,failed=failures,checked_labels=len(boxes),checked_vectors=checked,
                legend=series_key(groups),plotted_points=sum(r["mean"] is not None for r in groups))



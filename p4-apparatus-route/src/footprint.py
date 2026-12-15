"""Scale a verified plan view separately from the logical flow diagram."""
from pathlib import Path
from contextvars import ContextVar
from decimal import Decimal, InvalidOperation
import math
import re
from xml.etree import ElementTree as ET
import pymupdf
from PIL import Image

from kernel.reliability import InputIssue, load_case
from kernel.util import read_json, write_json


_plan_dpi = ContextVar("plan_dpi",default=300)
_plan_canvas = ContextVar("plan_canvas",default=None)


def requested_dpi(case, default):
    constraints = case.get("constraints") or {}
    from kernel.reliability import resolve_dpi
    if "dpi" in constraints:
        return resolve_dpi(constraints,default,1200,72)
    raw = constraints.get("min_dpi", default)
    try:
        dpi = math.ceil(float(raw))
        if isinstance(raw, bool) or not 0 < dpi <= 1200:
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        raise InputIssue("constraint_conflict","分辨率要求无效或超出渲染支持范围，请核实 1 至 1200 dpi 的数值。")
    return max(72,dpi)


def read_png(png, pdf, minimum):
    """Use both PNG density and the independent pixel-to-PDF-page ratio."""
    with pymupdf.open(pdf) as doc:
        w,h = doc[0].rect.width,doc[0].rect.height
    with Image.open(png) as image:
        pixels = image.size
        density = image.info.get("dpi",(0.,0.))
        image.verify()
    effective = [n*72/length for n,length in zip(pixels,(w,h))]
    # pHYs stores integer pixels per metre. Also allow one raster boundary pixel.
    ok = (min(density)+.013>=minimum and
          all(n+1 >= length*minimum/72 for n,length in zip(pixels,(w,h))))
    return dict(file=png.name,pdf=pdf.name,minimum_dpi=minimum,pixels=list(pixels),
                metadata_dpi=list(density),effective_dpi=[round(v,3) for v in effective],ok=ok)


def run_figure(profile,input_dir,out_dir,work_dir,**options):
    """Render the main figure, overview and preview at the order's minimum DPI."""
    from kernel import runner
    if profile.get("id") != "p4":
        return runner.run_figure(profile,input_dir,out_dir,work_dir,**options)
    case = load_case(input_dir)
    minimum = requested_dpi(case,150)
    exports = dict(profile["exports"])
    for key in ("dpi","preview_dpi"):
        exports[key] = max(minimum,int(exports[key]))
    render = dict(profile,exports=exports,canvas=dict(profile["canvas"],dpi=exports["dpi"]))
    token = _plan_dpi.set(max(300,minimum))
    page_token = _plan_canvas.set((case.get("constraints") or {}).get("canvas_mm"))
    try:
        result = runner.run_figure(render,input_dir,out_dir,work_dir,**options)
    finally:
        _plan_dpi.reset(token)
        _plan_canvas.reset(page_token)
    if result.get("status") not in ("success","partial"):
        return result
    root = Path(out_dir)
    files = [row["path"] for row in result["artifacts"]["exports"] if row["format"]=="png"]
    files.extend(p for p in result["artifacts"].get("plan_view",[]) if p.endswith(".png"))
    audit = [read_png(root/name,root/("plan.pdf" if name=="plan.png" else "figure.pdf"),minimum)
             for name in files]
    result["export_checks"]["png_readback"] = audit
    plan_view = result["qa"].get("plan_view",{})
    if plan_view.get("page"):
        result["export_checks"]["plan_page"] = plan_view["page"]
    # In prose-only routes the topology supplies the display order. Record this
    # explicitly instead of presenting Node 1, Node 2 ... as source step values.
    route = result["qa"]["step_sequence"]
    values = result.get("步骤数值")
    if route["derived_order"] and isinstance(values,dict) and values.get("count")==0:
        materials = read_json(str(Path(work_dir)/"materials.json"))
        if not any(re.search(r"\bsteps?\b|步骤|第.+?步",b["text"],re.I) for b in materials["blocks"]):
            values.update(status="not_provided",
                          reason="原始记录描述连线方向，未给出明确步骤数值。Node 编号仅为排版顺序。",
                          reviewed_sources=result["sources"],
                          locators=[b["locator"] for b in materials["blocks"]])
    unsuccessful = [row for row in audit if not row["ok"]]
    if unsuccessful:
        result.update(status="partial",reason_code="export_failed",reason="位图尺寸或分辨率未达到要求。")
        result["uncertainty"].append(dict(reason="png_resolution",detail=unsuccessful))
        result["export_checks"]["summary"]["ok"] = False
    write_json(str(root/"result.json"),result)
    return result


def _span(text,size):
    """Conservative text extents in points, including full-width CJK glyphs."""
    s = " ".join(text.split())
    latin = s.encode("ascii","ignore").decode()
    return size*(max(pymupdf.get_text_length(latin,fontsize=1,fontname=name)
                     for name in ("helv","tiro"))+len(s)-len(latin))*1.06


def _fit_page(canvas, bounds, rows, header, boxes):
    """Fit one isotropic survey transform and a separate, unscaled text area."""
    x0,y0,x1,y1 = bounds
    dx,dy = x1-x0,y1-y0
    n = len(rows)
    title = "Plan view   /   mm   /   +X right, +Y up"
    subtitle = "Lower left (x, y)     /     width x height in mm"
    def footer(scale):
        return f"1 mm = {float(scale):.6g} pt    |    plan bounds: ({x0}, {y0}) to ({x1}, {y1})"
    def scale_for(w,h):
        return min(Decimal(str(w))/dx,Decimal(str(h))/dy)

    # Keep the original page if no physical size was supplied. Preserve its
    # placement on requested pages where the standard drawing fits unaltered.
    w,h = ([v*72/25.4 for v in canvas] if canvas else (800,max(370,92+24*n)))
    span = max(_span(s,11) for s in [subtitle,*rows])
    if not canvas or (w >= 425+max(span,_span(header,13))+15 and h >= max(370,92+24*n)):
        scale = scale_for(370,284)
        notes = [(20,26,title,15),(425,26,header,13),(425,48,subtitle,11),
                 (20,350,footer(scale),9)] + [(425,76+i*24,s,11) for i,s in enumerate(rows)]
        return w,h,20.,46.,scale,notes,"standard"

    margin = min(18,max(7,min(w,h)*.047))
    inner = w-2*margin
    options = []
    for font in (11,10,9,8,7,6):
        big = min(15,font+3)
        small = max(6,font-2)
        gap = font*1.35
        pitch = font*1.95
        tab_w = max(span*font/11,_span(header,font+1))+4
        tab_h = pitch*(n+2)
        top = margin+big+gap
        body = h-margin-small-gap-top
        if max(tab_w,_span(title,big))>inner or tab_h>body:
            continue
        for style in ("side","stack"):
            if style=="side":
                rw,rh = inner-gap-tab_w,body
                tx,ty = w-margin-tab_w,top+(body-tab_h)/2
            else:
                rw,rh = inner,body-gap-tab_h
                tx,ty = margin,top+rh+gap
            if min(rw,rh)<=0:
                continue
            scale = scale_for(rw,rh)
            if _span(footer(scale),small)>inner:
                continue
            left = margin+(rw-float(scale*dx))/2
            upper = top+(rh-float(scale*dy))/2
            notes = [(margin,margin+big,title,big),(margin,h-margin,footer(scale),small),
                     (tx,ty+font+1,header,font+1),(tx,ty+pitch+font,subtitle,font)]
            notes.extend((tx,ty+(i+2)*pitch+font,s,font) for i,s in enumerate(rows))
            # Favour legibility as well as scale. Do not stretch a shape to
            # consume unused space in the shorter dimension.
            ids_fit = all(float(bw*scale)>=4+_span(e.get("device_id",e["id"]),6) and float(bh*scale)>=9
                          for e,_,_,bw,bh in boxes)
            options.append(((ids_fit,float(scale)*font),(w,h,left,upper,scale,notes,style)))
    return max(options,key=lambda item:item[0])[1] if options else None


def plan(model,out_dir):
    boxes=[]
    issues=[]
    for e in model['entities']:
        row=e.get("footprint",{})
        if not row:continue
        try:
            x,y,w,h=[Decimal(str(row[k]).replace("−","-")) for k in ("x_mm","y_mm","width_mm","height_mm")]
            if not all(n.is_finite() and abs(n)<=10**8 for n in (x,y,w,h)) or min(w,h)<=0:
                raise ValueError
        except (ValueError,InvalidOperation,KeyError):
            issues.append({"device":e["label"],"reason":"missing_or_invalid_mm"})
            continue
        boxes.append((e,x,y,w,h))
    if len(boxes)!=len(model["entities"]):
        issues.append({"reason":"incomplete_plan"})
    if issues:return dict(ok=False,issues=issues)
    x0=min(x for e,x,y,w,h in boxes);x1=max(x+w for e,x,y,w,h in boxes)
    y0=min(y for e,x,y,w,h in boxes);y1=max(y+h for e,x,y,w,h in boxes)
    canvas=_plan_canvas.get()
    rows=[]
    for e,x,y,w,h in boxes:
        label=f"{e['id']}    {e['device_id']}" if "device_id" in e else e["id"]
        rows.append(f"{label}    {e['label']}    ({x}, {y})    {w} x {h}")
    header="Ref     Device ID     Device" if any("device_id" in e for e,*_ in boxes) else "ID     Device"
    layout = _fit_page(canvas,(x0,y0,x1,y1),rows,header,boxes)
    if layout is None:
        return dict(ok=False,issues=[dict(reason="plan_canvas_too_small",canvas_mm=canvas,min_pt=6)])
    page_w,page_h,left_pt,top_pt,scale,notes,style = layout
    attrs = (dict(width=f"{canvas[0]}mm",height=f"{canvas[1]}mm",viewBox=f"0 0 {page_w} {page_h}")
             if canvas else dict(width=f"{page_w}pt",height=f"{page_h}pt"))
    root=ET.Element("svg",xmlns="http://www.w3.org/2000/svg",**attrs)
    layer=ET.SubElement(root,"g",id="plan_heading")
    def text(x,y,s,size=11):
        ET.SubElement(layer,"text",x=str(x),y=str(y),fill="#173D50",**{"font-size":str(size)}).text=s
    for note in notes[:4]:
        text(*note)
    labels=[]
    for i,(e,x,y,w,h) in enumerate(boxes):
        collision=False
        for other,a,b,c,d in boxes[:i]:
            if x<a+c and a<x+w and y<b+d and b<y+h:
                collision=True
                issues.append(dict(reason="overlapping_footprints",devices=[other["label"],e["label"]],
                                   ids=[other.get("device_id",other["id"]),e.get("device_id",e["id"])]))
        left=left_pt+float((x-x0)*scale)
        top=top_pt+float((y1-y-h)*scale)
        width,height=float(w*scale),float(h*scale)
        device_id=e.get("device_id",e["id"])
        span=pymupdf.get_text_length(device_id,fontsize=10) if device_id.isascii() else 10*len(device_id)
        size=min(10,10*(width-4)/max(span,1),height-3)
        if size<6:
            issues.append(dict(reason="id_too_small",device=e["label"],device_id=device_id))
        layer=ET.SubElement(root,"g",id=f"plan_device_{i+1}",**{"data-key":device_id})
        ET.SubElement(layer,"rect",id=e["id"],x=str(left),y=str(top),width=str(width),height=str(height),
            fill="#ffe4d1" if collision else "#dbf0f2",stroke="#1b5368",
            **{"data-source":str(e["source"]["locator"]),"data-device-id":device_id})
        if size>=6:
            text(left+width/2-span*size/20,top+height/2+size*.32,device_id,round(size,2))
            labels.append((device_id,pymupdf.Rect(left,top,left+width,top+height)))
        layer=ET.SubElement(root,"g",id=f"plan_key_{i+1}",**{"data-key":device_id})
        text(*notes[4+i])
    dest=Path(out_dir)/"plan.svg"
    ET.ElementTree(root).write(dest,encoding="utf-8",xml_declaration=True)
    with pymupdf.open(dest) as graphic, pymupdf.open(stream=graphic.convert_to_pdf(),filetype="pdf") as pdf:
        pdf.save(dest.with_suffix(".pdf"))
        actual = [pdf[0].rect.width*25.4/72,pdf[0].rect.height*25.4/72]
        expected = canvas or [page_w*25.4/72,page_h*25.4/72]
        page = dict(requested_mm=canvas,actual_mm=[round(v,4) for v in actual],layout=style,
                    ok=all(abs(a-b)<.02 for a,b in zip(actual,expected)))
        if not page["ok"]:
            issues.append(dict(reason="plan_page_mismatch",detail=page))
        dpi=_plan_dpi.get()
        pdf[0].get_pixmap(dpi=dpi).save(str(dest.with_suffix(".png")))
        raw="".join(pdf[0].get_text().split())
        if any("".join(s.split()) not in raw for _,_,s,_ in notes):
            issues.append(dict(reason="plan_label_readback"))
        for label,box in labels:
            if "".join(label.split()) not in "".join(pdf[0].get_textbox(box).split()):
                issues.append(dict(reason="plan_id_readback",device_id=label))
    png=read_png(dest.with_suffix(".png"),dest.with_suffix(".pdf"),dpi)
    if not png["ok"]:
        issues.append(dict(reason="plan_resolution",detail=png))
    return dict(ok=not issues,issues=issues,unit="mm",points_per_mm=float(scale),png=png,page=page,
                transform=dict(left_pt=left_pt,top_pt=top_pt,x_min_mm=float(x0),y_max_mm=float(y1)),
                devices=[dict(id=e["id"],device=e["label"],bounds=e["footprint"],source=e["source"],
                              **({"device_id":e["device_id"]} if "device_id" in e else {})) for e,*_ in boxes],
                paths=["plan.svg","plan.pdf","plan.png"])

"""Scale a verified plan view separately from the logical flow diagram."""
from pathlib import Path
from decimal import Decimal, InvalidOperation
from xml.etree import ElementTree as ET
import pymupdf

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
    scale=min(Decimal(370)/(x1-x0),Decimal(284)/(y1-y0))
    root=ET.Element("svg",xmlns="http://www.w3.org/2000/svg",width="800pt",height=f"{max(370,92+24*len(boxes))}pt")
    def text(x,y,s,size=11):
        ET.SubElement(root,"text",x=str(x),y=str(y),fill="#173D50",**{"font-size":str(size)}).text=s
    text(20,26,"Plan view   /   mm   /   +X right, +Y up",15)
    text(425,26,"ID     Device",13)
    text(425,48,"Lower left (x, y)     /     width x height in mm")
    text(20,350,f"1 mm = {float(scale):.6g} pt    |    plan bounds: ({x0}, {y0}) to ({x1}, {y1})",9)
    for i,(e,x,y,w,h) in enumerate(boxes):
        collision=False
        for other,a,b,c,d in boxes[:i]:
            if x<a+c and a<x+w and y<b+d and b<y+h:
                collision=True
                issues.append(dict(reason="overlapping_footprints",devices=[other["label"],e["label"]]))
        left,top,width,height=map(float,(20+(x-x0)*scale,46+(y1-y-h)*scale,w*scale,h*scale))
        if min(width,height)<13 or width<8*len(e["id"]):
            issues.append(dict(reason="id_too_small",device=e["label"]))
        ET.SubElement(root,"rect",id=e["id"],x=str(left),y=str(top),width=str(width),height=str(height),
            fill="#ffe4d1" if collision else "#dbf0f2",stroke="#1b5368",**{"data-source":str(e["source"]["locator"])})
        text(left+width/2-3.3*len(e["id"]),top+height/2+3,e["id"],10)
        text(425,76+i*24,f"{e['id']}    {e['label']}    ({x}, {y})    {w} x {h}")
    dest=Path(out_dir)/"plan.svg"
    ET.ElementTree(root).write(dest,encoding="utf-8",xml_declaration=True)
    with pymupdf.open(dest) as graphic, pymupdf.open(stream=graphic.convert_to_pdf(),filetype="pdf") as pdf:
        pdf.save(dest.with_suffix(".pdf"))
        pdf[0].get_pixmap(dpi=150).save(str(dest.with_suffix(".png")))
        raw=pdf[0].get_text()
        if any(e["label"] not in raw for e,*_ in boxes):
            issues.append(dict(reason="plan_label_readback"))
    return dict(ok=not issues,issues=issues,unit="mm",points_per_mm=float(scale),
                devices=[dict(id=e["id"],device=e["label"],bounds=e["footprint"],source=e["source"]) for e,*_ in boxes],
                paths=["plan.svg","plan.pdf","plan.png"])

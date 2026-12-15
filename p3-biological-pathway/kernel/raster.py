"""Raster exports: PNG / TIFF from the vector PDF, with a PIL fallback.

The PNG is produced *from the PDF*, so preview and vector can never disagree.
The fallback painter exists for hosts without PyMuPDF; it draws the same item
list with Pillow and is reported as ``renderer=pil`` (lower fidelity, never
silently mixed with the vector path).
"""
from __future__ import annotations

import os

from .util import pt2mm


def from_pdf(pdf_path: str, png_path: str, dpi: int, page: int = 0, target_px=None) -> dict:
    import pymupdf as fitz
    from PIL import Image
    doc = fitz.open(pdf_path)
    pg = doc[page]
    page_size = (pg.rect.width,pg.rect.height)
    if target_px:
        # Sample the entire PDF, including the outermost fractional pixel.
        scale=fitz.Matrix(target_px[0]/page_size[0],target_px[1]/page_size[1])
        pix=pg.get_pixmap(matrix=scale,colorspace=fitz.csRGB,alpha=False)
    else:
        pix = pg.get_pixmap(dpi=dpi, colorspace=fitz.csRGB, alpha=False)
    raw = png_path + ".raw.png"
    pix.save(raw)
    doc.close()
    img = Image.open(raw).convert("RGB")
    # PDF page coordinates round to hundredths of a point. MuPDF rounds the
    # raster bounds outward. Remove only the rounding fringe of an exact canvas.
    if (target_px and all(abs(x-y)<=1 for x,y in zip(img.size,target_px)) and
            all(abs(x*dpi/72-y)<.5 for x,y in zip(page_size,target_px)) and
            tuple(target_px)!=img.size):
        edge = Image.new("RGB",tuple(target_px),"white")
        edge.paste(img,(0,0))
        img = edge
    img.save(png_path, format="PNG", dpi=(dpi, dpi), optimize=True)
    try:
        os.remove(raw)
    except OSError:
        pass
    return {"path": png_path, "width": img.width, "height": img.height, "dpi": dpi,
            "mode": "RGB", "renderer": "mupdf", "bytes": os.path.getsize(png_path)}


def from_pdf_page(pdf_path: str, png_path: str, dpi: int, page: int = 0) -> dict:
    return from_pdf(pdf_path, png_path, dpi, page=page)


def to_tiff(png_path: str, tiff_path: str, dpi: int) -> dict:
    from PIL import Image
    img = Image.open(png_path).convert("RGB")
    img.save(tiff_path, format="TIFF", compression="tiff_lzw", dpi=(dpi, dpi))
    return {"path": tiff_path, "width": img.width, "height": img.height, "dpi": dpi,
            "compression": "LZW", "mode": "RGB", "bytes": os.path.getsize(tiff_path)}


def _stroke(draw, pts, item, scale):
    import math
    opts=dict(fill=item.get("stroke","#333"),width=max(1,round(item.get("sw",.5)*scale)))
    pattern=[float(n)*scale for n in item.get("dash") or ()]
    if not pattern:
        draw.line(pts,**opts,joint="curve")
        return
    if any(not math.isfinite(n) or n<=0 for n in pattern):
        raise ValueError("Invalid dash length")
    if len(pattern)%2:
        pattern*=2
    index=0
    left=pattern[0]
    for (x,y),(u,v) in zip(pts,pts[1:]):
        distance=math.hypot(u-x,v-y)
        pos=0
        while pos<distance:
            end=min(pos+left,distance)
            if index%2==0:
                draw.line([(x+(u-x)*d/distance,y+(v-y)*d/distance) for d in (pos,end)],**opts)
            left-=end-pos
            pos=end
            if left<1e-8:
                index=(index+1)%len(pattern)
                left=pattern[index]


def fallback_png(scene: dict, png_path: str, dpi: int, fonts: dict) -> dict:
    """Draw the item list with Pillow. Coarser than the vector path but always works."""
    from PIL import Image, ImageDraw, ImageFont
    scale = dpi / 72.0
    w = int(round(scene["canvas"]["w"] * scale))
    h = int(round(scene["canvas"]["h"] * scale))
    img = Image.new("RGB", (w, h), scene["canvas"].get("bg", "#FFFFFF"))
    draw = ImageDraw.Draw(img)
    cache = {}

    def font_for(size, cjk):
        key = (round(size, 2), cjk)
        if key not in cache:
            path = fonts.get("cjk") if cjk else fonts.get("latin")
            try:
                cache[key] = ImageFont.truetype(path, max(1, int(round(size * scale))))
            except Exception:
                cache[key] = ImageFont.load_default()
        return cache[key]

    for item in scene["items"]:
        t = item["t"]
        if t == "rect":
            box = [item["x"] * scale, item["y"] * scale,
                   (item["x"] + item["w"]) * scale, (item["y"] + item["h"]) * scale]
            draw.rounded_rectangle(box, radius=(item.get("r") or 0) * scale,
                                   fill=item.get("fill"), outline=item.get("stroke"),
                                   width=max(1, int(round(item.get("sw", 0.5) * scale))))
        elif t == "line":
            _stroke(draw,[(item["x1"]*scale,item["y1"]*scale),(item["x2"]*scale,item["y2"]*scale)],item,scale)
        elif t == "poly":
            pts = [(x * scale, y * scale) for x, y in item["pts"]]
            if item.get("closed"):
                draw.polygon(pts, fill=item.get("fill"), outline=item.get("stroke"))
            else:
                _stroke(draw,pts,item,scale)
        elif t == "ellipse":
            box = [(item["cx"] - item["rx"]) * scale, (item["cy"] - item["ry"]) * scale,
                   (item["cx"] + item["rx"]) * scale, (item["cy"] + item["ry"]) * scale]
            draw.ellipse(box, fill=item.get("fill"), outline=item.get("stroke"))
        elif t == "text":
            has_cjk = any("\u3000" <= ch <= "\u9fff" or "\uff00" <= ch <= "\uffef" for ch in item["s"])
            fnt = font_for(item["size"], has_cjk)
            anchor = {"start": "ls", "middle": "ms", "end": "rs"}.get(item.get("anchor", "start"), "ls")
            draw.text((item["x"] * scale, item["y"] * scale), item["s"], font=fnt,
                      fill=item.get("fill", "#1A1A1A"), anchor=anchor)
    img.save(png_path, format="PNG", dpi=(dpi, dpi))
    return {"path": png_path, "width": w, "height": h, "dpi": dpi, "mode": "RGB",
            "renderer": "pil", "bytes": os.path.getsize(png_path)}


def contact_sheet(png_paths: list[str], out_path: str, cols: int = 4, thumb_w: int = 640) -> dict:
    """One image holding every slide preview - the thing a reviewer actually opens."""
    from PIL import Image
    if not png_paths:
        return {"path": None, "tiles": 0}
    thumbs = []
    for p in png_paths:
        img = Image.open(p).convert("RGB")
        ratio = thumb_w / img.width
        thumbs.append(img.resize((thumb_w, int(round(img.height * ratio))), Image.LANCZOS))
    rows = (len(thumbs) + cols - 1) // cols
    gap, pad = 12, 16
    tile_h = max(t.height for t in thumbs)
    sheet_w = cols * thumb_w + (cols + 1) * gap
    sheet_h = rows * tile_h + (rows + 1) * gap + pad
    sheet = Image.new("RGB", (sheet_w, sheet_h), "#E9ECF1")
    for i, t in enumerate(thumbs):
        r, c = divmod(i, cols)
        x = gap + c * (thumb_w + gap)
        y = gap + r * (tile_h + gap)
        sheet.paste(t, (x, y))
    sheet.save(out_path, format="PNG", optimize=True)
    return {"path": out_path, "tiles": len(thumbs), "width": sheet.width, "height": sheet.height,
            "bytes": os.path.getsize(out_path)}

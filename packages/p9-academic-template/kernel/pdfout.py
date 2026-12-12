"""PDF writer: the vector export that journals and reviewers actually open.

Text is inserted with the font *file* (so glyphs are embedded) and then the file
is subset; before returning, the writer extracts the text again - a PDF whose
labels copy out as mojibake is not "editable text", and the self-check will say so.
"""
from __future__ import annotations

import os
import re

import pymupdf as fitz

from .util import pt2mm


def _rgb(hex_color: str):
    h = (hex_color or "#000000").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        h = "000000"
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _dash(spec):
    if not spec:
        return None
    return "[%s] 0" % " ".join(str(v) for v in spec)


class _Fonts:
    def __init__(self, fonts: dict):
        self.cjk = fonts.get("cjk") or fonts.get("latin")
        self.latin = fonts.get("latin") or self.cjk
        self.cjk_bold = fonts.get("cjk_bold")
        self.latin_bold = fonts.get("latin_bold")
        self.aliases: dict[str, str] = {}

    def alias(self, path: str) -> str:
        if path not in self.aliases:
            self.aliases[path] = "F%d" % (len(self.aliases) + 1)
        return self.aliases[path]

    def pick(self, text: str, bold: bool) -> str:
        has_cjk = any("\u3000" <= ch <= "\u9fff" or "\uff00" <= ch <= "\uffef" for ch in text)
        if bold:
            path = self.cjk_bold if has_cjk else self.latin_bold
            if path:
                return path
        return self.cjk if has_cjk else self.latin


def _draw_items(page, items: list, fonts: _Fonts) -> None:
    for item in items:
        t = item["t"]
        if t == "rect":
            rect = fitz.Rect(item["x"], item["y"], item["x"] + item["w"], item["y"] + item["h"])
            radius = None
            if item.get("r"):
                radius = min(0.5, float(item["r"]) / max(1.0, min(item["w"], item["h"])))
            page.draw_rect(rect, color=_rgb(item["stroke"]) if item.get("stroke") else None,
                           fill=_rgb(item["fill"]) if item.get("fill") else None,
                           width=item.get("sw", 0) if item.get("stroke") else 0,
                           dashes=_dash(item.get("dash")), radius=radius)
        elif t == "image":
            page.insert_image(fitz.Rect(item["x"], item["y"], item["x"] + item["w"],
                                        item["y"] + item["h"]), filename=item["src"])
        elif t == "line":
            page.draw_line(fitz.Point(item["x1"], item["y1"]),
                           fitz.Point(item["x2"], item["y2"]),
                           color=_rgb(item.get("stroke", "#333333")),
                           width=item.get("sw", 0.5),
                           dashes=_dash(item.get("dash")), lineCap=1)
        elif t == "poly":
            pts = [fitz.Point(x, y) for x, y in item["pts"]]
            if len(pts) < 2:
                continue
            if item.get("closed"):
                page.draw_polyline(pts, color=_rgb(item.get("stroke")) if item.get("stroke") else None,
                                   fill=_rgb(item.get("fill")) if item.get("fill") else None,
                                   width=item.get("sw", 0.5), closePath=True,
                                   dashes=_dash(item.get("dash")))
            else:
                page.draw_polyline(pts, color=_rgb(item.get("stroke", "#333333")),
                                   fill=None, width=item.get("sw", 0.5),
                                   dashes=_dash(item.get("dash")), lineJoin=1)
        elif t == "ellipse":
            page.draw_circle(fitz.Point(item["cx"], item["cy"]),
                             max(float(item["rx"]), float(item["ry"])),
                             color=_rgb(item["stroke"]) if item.get("stroke") else None,
                             fill=_rgb(item["fill"]) if item.get("fill") else None,
                             width=item.get("sw", 0.5))
        elif t == "text":
            _draw_text(page, item, fonts)


def _draw_text(page, item: dict, fonts: _Fonts) -> None:
    text = item.get("s") or ""
    if not text:
        return
    path = fonts.pick(text, item.get("weight") == "bold")
    if not path:
        return
    size = float(item["size"])
    x, y = float(item["x"]), float(item["y"])
    width = 0.0
    try:
        width = fitz.Font(fontfile=path).text_length(text, fontsize=size)
    except Exception:
        width = len(text) * size * 0.5
    if item.get("anchor") == "middle":
        x -= width / 2
    elif item.get("anchor") == "end":
        x -= width
    page.insert_text(fitz.Point(x, y), text, fontsize=size, fontname=fonts.alias(path),
                     fontfile=path, color=_rgb(item.get("fill", "#1A1A1A")), render_mode=0)


def _fix_tounicode(path: str) -> None:
    """PyMuPDF maps '-' to U+00AD and ' ' to U+00A0 when it reverse-maps the subset font.

    The visible PDF is fine, but copy-paste yields "HIF1alpha" - which breaks the
    "text is extractable/editable" promise.  Rewrite the ToUnicode bfchar targets.
    """
    try:
        doc = fitz.open(path)
    except Exception:
        return
    changed = False
    for xref in range(1, doc.xref_length()):
        try:
            obj = doc.xref_object(xref)
        except Exception:
            continue
        m = re.search(r"/ToUnicode\s+(\d+)\s+0\s+R", obj or "")
        if not m:
            continue
        cmap_xref = int(m.group(1))
        try:
            data = doc.xref_stream(cmap_xref)
        except Exception:
            continue
        if not data:
            continue
        new = data
        for src_hex, dst_hex in ((b"00ad", b"002d"), (b"00a0", b"0020")):
            # the destination is always the LAST <xxxx> on a bfchar/bfrange line
            new = re.sub(rb"(<[0-9A-Fa-f]{4}>)\s*<" + src_hex + rb">\s*$",
                         lambda m: m.group(1) + b" <" + dst_hex + b">",
                         new, flags=re.I | re.M)
        if new != data:
            doc.update_stream(cmap_xref, new)
            changed = True
    if changed:
        tmp = path + ".tu"
        doc.save(tmp, garbage=3, deflate=True)
        doc.close()
        os.replace(tmp, path)
    else:
        doc.close()


def _finish(doc, path: str, title: str) -> dict:
    doc.set_metadata({"title": title or "scientific figure", "creator": "sci-core",
                      "producer": "sci-core (PyMuPDF)",
                      "subject": "vector export; fonts embedded and subset"})
    try:
        doc.subset_fonts()
    except Exception:
        pass
    doc.save(path, garbage=3, deflate=True)
    doc.close()
    _fix_tounicode(path)
    return inspect_pdf(path)


def inspect_pdf(path):
    """Measure the exact PDF being delivered, including fonts on later slides."""
    with fitz.open(path) as check:
        sizes = [[round(p.rect.width, 2), round(p.rect.height, 2)] for p in check]
        text = "\n".join(p.get_text() for p in check)
        fonts = {f[0]: {"ref": f[0], "ext": f[1], "type": f[2], "basefont": f[3]}
                 for page in check for f in page.get_fonts()}
    pdf_fonts = list(fonts.values())
    return {"path": str(path), "bytes": os.path.getsize(path), "pages": len(sizes),
            "page_pt": sizes[0] if sizes else [0, 0],
            "page_mm": [round(pt2mm(sizes[0][0]), 2), round(pt2mm(sizes[0][1]), 2)] if sizes else [0, 0],
            "page_sizes_pt": sizes, "fonts": pdf_fonts,
            "text_chars": len(text), "text_sample": text[:160].strip(), "text_all": text}


def write(scene: dict, path: str, fonts: dict, title: str = "") -> dict:
    canvas = scene["canvas"]
    doc = fitz.open()
    page = doc.new_page(width=canvas["w"], height=canvas["h"])
    page.draw_rect(fitz.Rect(0, 0, canvas["w"], canvas["h"]), color=None,
                   fill=_rgb(canvas.get("bg", "#FFFFFF")), width=0)
    _draw_items(page, scene["items"], _Fonts(fonts))
    return _finish(doc, path, title)


def write_pages(pages: list[dict], path: str, fonts: dict, title: str = "") -> dict:
    doc = fitz.open()
    fontset = _Fonts(fonts)
    for spec in pages:
        canvas = spec["canvas"]
        page = doc.new_page(width=canvas["w"], height=canvas["h"])
        page.draw_rect(fitz.Rect(0, 0, canvas["w"], canvas["h"]), color=None,
                       fill=_rgb(canvas.get("bg", "#FFFFFF")), width=0)
        _draw_items(page, spec["items"], fontset)
    return _finish(doc, path, title)

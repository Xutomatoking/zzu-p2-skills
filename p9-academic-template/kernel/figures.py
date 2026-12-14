"""Resolve a slide citation to a caption and a bounded graphic in the same PDF."""
from __future__ import annotations

import os
import re
from pathlib import Path

import pymupdf as fitz

REFERENCE = re.compile(r"\b(fig(?:ure)?\.?|table)\s*(\d+)[a-z]?\b", re.I)
CAPTION = re.compile(REFERENCE.pattern + r"\s*[.:：]", re.I)
VALUE = re.compile(r"(?<![\w-])\d+(?:\.\d+)?(?!\w)")
DPI = 216


def _key(match):
    return ("table" if match[1].lower() == "table" else "fig", match[2])


def _graphic(page, caption, kind, captions):
    """Require a nearby graphic in the caption's column, with no prose between."""
    images = [fitz.Rect(im["bbox"]) for im in page.get_image_info()]
    graphics = list(images)
    if kind == "table":
        graphics += [fitz.Rect(t.bbox) for t in page.find_tables().tables]
    else:
        graphics += page.cluster_drawings()
    text_blocks = [b for b in page.get_text("blocks") if b[6] == 0]
    centers = [fitz.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for b in text_blocks]
    candidates = []
    for rect in graphics:
        if rect.is_empty or rect.width < 24 or rect.height < 16 or rect.get_area() > .9 * page.rect.get_area():
            continue
        distances = []
        for cap in captions:
            left, right = max(rect.x0, cap.x0), min(rect.x1, cap.x1)
            if right - left < min(rect.width, cap.width) * .4:
                continue
            if rect.y1 <= cap.y0 + 2:
                start, end = rect.y1, cap.y0
            elif rect.y0 >= cap.y1 - 2:
                start, end = cap.y1, rect.y0
            else:
                continue
            if end - start > 80:
                continue
            gap = fitz.Rect(left, start, right, end)
            if any(gap.contains(point) for point in centers):
                continue
            distances.append((max(0, end-start), cap))
        if distances:
            nearest = min(d for d, _ in distances)
            owners = [c for d, c in distances if d == nearest]
            if owners == [caption]:
                candidates.append(rect)
    if not candidates:
        return None
    clip = fitz.Rect(candidates[0])
    for rect in candidates[1:]:
        clip |= rect
    # Multi-panel figures may have typeset labels just outside the raster images.
    # Only include a label if its wording is also present in the caption.
    legend = " ".join(b[4].lower() for b in text_blocks if fitz.Rect(b[:4]).intersects(caption))
    for b in text_blocks:
        rect = fitz.Rect(b[:4])
        labels = [line.strip().lower() for line in b[4].splitlines() if line.strip()]
        if (labels and all(label in legend for label in labels)
                and 0 <= clip.y0 - rect.y1 <= 16
                and rect.x1 > clip.x0 and rect.x0 < clip.x1 and not rect.intersects(caption)):
            clip |= rect
    return clip & page.rect


def unit_conflicts(src, refs):
    """Only compare a unique concentration on each side of an explicit reference."""
    dose = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(mM|[µμu]M|nM|pM|M)\b")
    def amounts(block):
        return {(v,u.replace("μ","µ").replace("u","µ")) for v,u in dose.findall(block["text"])}
    def record(block):
        return dict(locator=block["locator"],quote=block["text"])
    for key in refs:
        linked = [b for b in src["blocks"] if key in [_key(m) for m in REFERENCE.finditer(b["text"])]]
        for cap in linked:
            if not CAPTION.match(cap["text"]) or len(amounts(cap))!=1:
                continue
            for body in linked:
                if CAPTION.match(body["text"]) or len(amounts(body))!=1:
                    continue
                c,u=next(iter(amounts(cap)))
                b,v=next(iter(amounts(body)))
                if float(c)==float(b) and u!=v:
                    yield dict(reason="unit_conflict",reference="".join(key),body=record(body),caption=record(cap))


def source_images(page,clip):
    rows=[]
    for im in page.get_image_info():
        bbox=fitz.Rect(im["bbox"])
        if bbox.is_empty or not bbox.intersects(clip):
            continue
        a,b,c,d,_,_=im["transform"]
        width,height=(a*a+b*b)**.5,(c*c+d*d)**.5
        if min(width,height)<=0:
            continue
        rows.append(dict(pixels=[im["width"],im["height"]],bbox=list(bbox),
                         effective_dpi=round(72*min(im["width"]/width,im["height"]/height),2)))
    return rows


class PaperFigures:
    def __init__(self, materials, input_dir, work_dir, out_dir):
        self.blocks = {b["locator"]: (src, b) for src in materials["sources"] for b in src["blocks"]}
        self.input = Path(input_dir)
        self.folder = Path(work_dir) / "figures"
        self.out = out_dir
        self.multiple = sum(src.get("kind") == "pdf" for src in materials["sources"]) > 1
        self.cache = {}

    def for_slide(self, slide):
        ev = slide.get("evidence") or {}
        anchored = self.blocks.get(ev.get("locator"))
        if not anchored or not ev.get("checked"):
            return None
        src, block = anchored
        cited = " ".join([slide.get("claim", ""), ev.get("quote", ""),
                          *slide.get("bullets", []), str(ev.get("figure") or "")])
        refs = list(dict.fromkeys(_key(m) for m in REFERENCE.finditer(cited)))
        dense = len(VALUE.findall(block["text"])) >= 4
        if not refs and not dense:
            return None
        slide.pop("figure", None)
        problems=list(unit_conflicts(src,refs))
        if problems:
            slide.setdefault("evidence_issues",[]).extend(problems)
        # In a text-only outline a citation does not itself request an image.
        required = refs and (src.get("kind")=="pdf" or slide.get("kind")=="figure" or
                             slide.get("require_figure") or problems or any(
                             (m:=CAPTION.match(b["text"])) and _key(m) in refs for b in src["blocks"]))
        if required:
            slide["figure_issue"] = "no_matching_source_graphic"
        if src.get("kind") != "pdf":
            return None
        if not refs:
            refs = list(dict.fromkeys(_key(m) for m in REFERENCE.finditer(block["text"])))
        if not refs:
            # A number-rich paragraph alone cannot identify an unrelated plot.
            # Require the same ordered series in one caption on the evidence page.
            values = " " + " ".join(VALUE.findall(block["text"])) + " "
            refs = [_key(m) for b in src["blocks"] if b.get("page") == block.get("page")
                    and (m := CAPTION.match(b["text"]))
                    and values in " " + " ".join(VALUE.findall(b["text"][m.end():])) + " "]
            if len(refs) != 1:
                return None
        for key in refs:
            cached = (src["source_id"], key)
            if cached not in self.cache:
                try:
                    self.cache[cached] = self.extract(src, key)
                except (RuntimeError, OSError, ValueError, OverflowError, AttributeError):
                    self.cache[cached] = None
            figure = self.cache[cached]
            if figure:
                slide.pop("figure_issue",None)
                if any(im["effective_dpi"]<72 for im in figure.get("source_images",[])):
                    slide["figure_issue"]="low_resolution_source"
                slide["figure"] = {k: v for k, v in figure.items() if k != "src"}
                return figure
        return None

    def extract(self, src, key):
        captions = [(b, m) for b in src["blocks"] if (m := CAPTION.match(b["text"]))]
        matches = [b for b, m in captions if _key(m) == key]
        if len(matches) != 1:
            return None
        block = matches[0]
        with fitz.open(self.input / src["path"]) as doc:
            page = doc[block["page"] - 1]
            bounds = [fitz.Rect(b["bbox"]) for b, _ in captions if b["page"] == block["page"]]
            clip = _graphic(page, fitz.Rect(block["bbox"]), key[0], bounds)
            if not clip or clip.is_empty:
                return None
            pix = page.get_pixmap(clip=clip, dpi=DPI, alpha=False)
            folder = self.folder / src["source_id"] if self.multiple else self.folder
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / ("".join(key) + ".png")
            pix.save(path)
            return dict(src=str(path.resolve()), path=os.path.relpath(path, self.out).replace(os.sep, "/"),
                        source=src["path"], page=block["page"], caption=block["text"],
                        locator=block["locator"], clip=list(clip), dpi=DPI, source_images=source_images(page,clip),
                        width=pix.width, height=pix.height)

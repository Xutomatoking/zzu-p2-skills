"""Bind an outline to graphics in the cited paper, never to another paper's figure."""
from __future__ import annotations

import re

from kernel import figures


_CITE = re.compile(r"(?:(?<![地制])图|\bfig(?:ure)?\.?)\s*(\d+)(?![\d.]\d|\d)", re.I)
_SHOW = re.compile(r"必须|务必|带入|展示|呈现|放入|插入|配图|原图|include|display|show|embed", re.I)
_SKIP = re.compile(r"无需|不必|不要|不得|仅引用|do not|without|citation only", re.I)


def _numbers(text):
    return list(dict.fromkeys(m[1] for m in _CITE.finditer(text)))


def required(constraints, brief):
    """Explicit figure requests still count when no selected page cites the figure."""
    refs = []
    for line in re.split(r"[。！？；;\n]|(?<!Fig)(?<!fig)\.\s+", brief):
        if _SHOW.search(line) and not _SKIP.search(line):
            refs.extend(_numbers(line))
    values = constraints.get("required_figures") or []
    for value in values if isinstance(values, list) else [values]:
        text = str(value).strip()
        refs.extend([text] if text.isdecimal() else _numbers(text))
    return list(dict.fromkeys(refs))


def _caption(text):
    m = _CITE.match(text)
    if not m:
        return None
    tail = text[m.end():]
    if re.match(r"\s*(?:显示|给出|展示|表明|说明|中|所示|可见|shows?\b|illustrates?\b)", tail, re.I):
        return None
    if re.match(r"(?:\s+|[.:：、．])\s*\S", tail):
        return m
    return None


class OutlineFigures(figures.PaperFigures):
    def extract(self, src, key):
        # Normalise only the caption prefix for the shared same-column geometry
        # resolver. Keep original PDF text, block locations and image metadata.
        if key[0] != "fig":
            return super().extract(src, key)
        captions = []
        matches = []
        for block in src["blocks"]:
            text = block["text"]
            m = _caption(text)
            if m:
                captions.append(dict(block, text=f"Figure {m[1]}: {text[m.end():]}"))
                if m[1] == key[1]:
                    matches.append(block)
            elif figures.CAPTION.match(text) and text.lower().startswith("table"):
                captions.append(block)
        if len(matches) != 1:
            return None
        graphic = super().extract(dict(src, blocks=captions), key)
        if graphic:
            graphic.update(caption=matches[0]["text"], reference="Fig. " + key[1],
                           number=key[1], source_id=src["source_id"])
        return graphic

    def for_slide(self, slide):
        ev = slide.get("evidence") or {}
        source = self.blocks.get(ev.get("locator"))
        if not source or not ev.get("checked"):
            return None
        cited = " ".join([ev.get("quote", ""), *slide.get("bullets", [])])
        refs = _numbers(cited)
        if not refs:
            return super().for_slide(slide)
        if source[0]["kind"] != "pdf" and not slide.get("require_figure"):
            return super().for_slide(slide)
        if len(refs) > 1:
            slide["figure_issue"] = "ambiguous_figure_reference"
            return None
        # The shared reader recognises English references. Pass a temporary
        # alias, leaving the literal evidence and its character offsets intact.
        proxy = dict(slide, evidence=dict(ev, figure="Figure " + refs[0]))
        graphic = super().for_slide(proxy)
        for field in ("figure", "figure_issue", "evidence_issues"):
            if field in proxy:
                slide[field] = proxy[field]
        if not graphic:
            slide["notes"] += f"\n图{refs[0]}待复核，未找到同源唯一图注和相邻原图。"
        elif graphic.get("number"):
            slide["notes"] += f"\n原图依据 {graphic['locator']} · {graphic['caption']}"
        return graphic


def coverage(slides, requested):
    shown = [dict(number=g["number"], slide=i, locator=g["locator"], source=g["source"])
             for i, slide in enumerate(slides, 1)
             if (g := slide.get("figure") or {}).get("number")]
    missing = ["图" + n for n in requested if not any(s["number"] == n for s in shown)]
    return dict(ok=not missing, requested=["图" + n for n in requested],
                shown=shown, missing=missing)

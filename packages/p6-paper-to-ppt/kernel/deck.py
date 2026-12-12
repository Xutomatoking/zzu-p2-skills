"""Deck pipeline: paper -> slide specs -> vector pages -> PPTX + PDF + PNG.

The deck spec is authored by the agent (`work/deck.json`) from prompts/deck.md and
then *verified* here: every slide claim needs a quotable source, the notes must not
repeat the slide, the slide count and the time budget must match the case
constraints, and the PPTX has to reopen cleanly.
"""
from __future__ import annotations

import io
import os
import re
import math
import time

from . import figures
from . import evidence as ev_mod
from . import fonts as fonts_mod
from . import materials as mat_mod
from . import exportcheck, pdfout, pptxout, raster, scene as scene_mod
from .reliability import InputIssue, explain, load_case, material_issue, require_material
from .textfit import TextEngine
from .util import ensure_dir, now_iso, read_json, write_json, write_text

INK = "#1A1A1A"
MUTED = "#5B6472"
CARD = "#F2F5F9"
LINE = "#D7DEE8"


# --------------------------------------------------------------- deck spec
def load_spec(work_dir: str, materials: dict, constraints: dict, profile: dict,
              explicit: str | None = None, stage: str = "build") -> dict:
    if profile.get("spec_mode") == "rules":
        return rules_spec(materials, constraints, profile)
    path = explicit or os.path.join(work_dir, "deck.json")
    if os.path.exists(path):
        spec = read_json(path, None)
        if spec and spec.get("slides"):
            meta = dict(spec.get("meta") or {})
            if not explicit and stage == "auto" and meta.get("producer") == "rules":
                return rules_spec(materials, constraints, profile)
            if explicit or not meta.get("producer"):
                meta["producer"] = "agent"
            spec["meta"] = meta
            return spec
    return rules_spec(materials, constraints, profile)


def rules_spec(materials: dict, constraints: dict, profile: dict) -> dict:
    """Group source sentences by paragraph, then apply the slide budget."""
    use_evidence = profile["deck"].get("evidence", True)
    sents = []
    for src in materials.get("sources", []):
        for blk in src.get("blocks", []):
            if blk.get("kind") not in ("para", "heading", "caption"):
                continue
            body = blk["text"]
            if use_evidence and blk["kind"] == "caption":
                # Keep the figure/table identifier with its caption title, verbatim.
                title = re.match(r"(?:fig(?:ure)?\.?|table)\s+\d+[a-z]?\.\s+[^.!?]+[.!?]", body, re.I)
                if title:
                    sents.append({"text": title[0], "locator": blk["locator"]})
                    body = body[title.end():]
            for s in re.split(r"(?<=[.!?])\s+|(?<=[。！？])", body):
                s = s.strip()
                min_length = 8 if re.search(r"[\u3400-\u9fff]", s) else 22
                if min_length <= len(s) <= 240:
                    sents.append({"text": s, "locator": blk["locator"]})
    target = int(constraints.get("slide_count") or 10)
    if use_evidence:
        # Reserve space for reported observations, then restore the paper's order.
        # Headings and damaged text do not make independent scientific claims.
        sents = [s for s in sents if re.search(r"[^.!?。！？][.!?。！？]$", s["text"])
                 and re.search(r"[^\W\d_]", s["text"]) and "??" not in s["text"]]
        cited = re.compile(r"\b(?:fig(?:ure)?\.?|table)\s*\d|\b[np]\s*[=<>]\s*\d|\d+(?:\.\d+)?[- ]fold", re.I)
    # One slide carries a claim plus up to two following sentences from the SAME
    # paragraph. Sentences are never stitched across paragraphs and never rewritten.
    pages: list[list[dict]] = []
    i = 0
    while i < len(sents):
        group = [sents[i]]
        j = i + 1
        while (j < len(sents) and sents[j]["locator"] == sents[i]["locator"]
               and len(group) < 3):
            group.append(sents[j])
            j += 1
        pages.append(group)
        i = j
    while use_evidence and pages and len(pages) < target:
        widest = max(range(len(pages)), key=lambda index: len(pages[index]))
        if len(pages[widest]) < 2:
            break
        pages.insert(widest + 1, [pages[widest].pop()])
    audience = str(constraints.get("audience") or "")
    specialist = _technical_audience(audience)
    decision_maker = bool(re.search(r"manage|decision|committee|executive|管理|领导|决策|委员会", audience, re.I))
    if use_evidence and len(pages) > target:
        ranked = sorted(range(len(pages)), key=lambda i: not any(
            cited.search(s["text"]) for s in pages[i]))
        roles = {i: _talk_role(page[0]["text"]) for i, page in enumerate(pages)}
        order = ("result","decision","limit","context") if decision_maker else ("method","result","limit","context")
        selected = []
        if specialist or decision_maker:
            for role in order:
                matches = [i for i in ranked if roles[i] == role]
                if matches:
                    selected.append(matches[0])
        selected += [i for i in ranked if i not in selected]
        kept = selected[:target]
        pages = [pages[i] for i in (kept if decision_maker else sorted(kept))]
    else:
        pages = pages[:target]
    per = round(float(constraints.get("duration_min") or 12) / max(1, target), 2)
    slides = []
    for i, group in enumerate(pages):
        s = group[0]
        claim = s["text"] if use_evidence else s["text"][:110]
        locator = s["locator"]
        support = [g["text"] for g in group[1:]]
        # the note must add something the slide does not already say: where the claim
        # comes from, what boundary it has, and what the audience may ask.  Copying the
        # sentence would fail the note-vs-body check (and would be useless on stage).
        note = ("本页主张来自 %s 的这一句；讲的时候先给结论，再补一句它的边界——"
                "原文只在这里支持这个说法，超出这句的推断不要讲。可能被问：这句的证据"
                "在哪一段、有没有对照组。" % locator)
        note_evidence = None
        if use_evidence:
            same_block = [t for t in sents if t["locator"] == locator and t != s]
            if len(pages) == 1:
                # A one-slide summary needs its supporting observations on the slide.
                # Only use additional, undisplayed evidence in its speaker notes.
                same_block = [t for t in same_block if t["text"] not in support]
            focus = min(same_block, key=lambda t: (
                t["text"] in support,
                {"limit": 0, "method": 1, "result": 2}.get(_talk_role(t["text"]), 3)),
                default=None)
            role = _talk_role(focus["text"] if focus else claim)
            instruction = {"limit": "说明材料给出的适用范围，并指出尚未检验的条件。",
                           "method": "介绍观测或校准方式，再解释它如何限定本页比较。",
                           "result": "请听众核对原文的观测、数值及比较对象。",
                           "decision": "对照材料区分已经取得的结果与尚待决定的下一步。",
                           "context": "用原段落交代本页结论的背景。"}[role]
            question = ("在现有证据下可以作出哪项决定，哪些范围还需验证？" if decision_maker else
                        "如果重复这项观测，哪些方法或条件需要与原文一致？" if specialist else
                        "哪个观测支持本页结论，哪些条件限定它？")
            note = instruction + " 准备回答：" + question
            rec = {"quote": focus["text"], "locator": locator} if focus else {}
            checked = ev_mod.verify(rec, materials) if focus else {"ok": False}
            if checked["ok"]:
                note_evidence = dict(rec, checked=True, char_start=checked["char_start"],
                                     char_end=checked["char_end"])
                support = [b for b in support if b != focus["text"]]
                note += f"\n备注依据（{locator}）：{focus['text']}"
        slides.append({"no": i + 1, "kind": "claim", "claim": claim,
                       **({"note_evidence": note_evidence} if note_evidence else {}),
                       "bullets": support,
                       "evidence": {"quote": s["text"], "locator": locator},
                       "notes": note, "minutes": per})
    if use_evidence and slides and (specialist or decision_maker):
        main_role = "result" if decision_maker else "method"
        weights = [2 if _talk_role(s["claim"]) == main_role else 1 for s in slides]
        _allocate_minutes(slides, round(float(constraints.get("duration_min") or 12)*100), weights)
    return {"title": "Automatic deck", "slides": slides,
            "meta": {"producer": "rules", "minutes": constraints.get("duration_min")}}


# ------------------------------------------------------------------ layout
# Body geometry is shared by the editable deck and the vector preview.
MARGIN = 56
GUTTER = 16
STEP = 8
CLAUSE = re.compile(r"[,;，；](?!\d)")
_NUMBER = r"[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?"
_QUALIFIER = r"(?:[<>]=?|[≤≥≈~]|at (?:least|most)|(?:less|more) than|up to)"
_RANGE = r"(?:–|—|-|to\b|through\b|±|至|到)"
MEASURE = re.compile(
    r"(?<![A-Za-z0-9_.,])(?:" + _QUALIFIER + r"\s*)?" + _NUMBER
    + r"(?:\s*[%％]?\s*" + _RANGE + r"\s*" + _NUMBER + r")?"
    + r"(?:[-‑ ]fold\b|\s*[%％×倍])", re.I)
CONDITION = re.compile(
    r"\s*(?:(?:O2|CO2|oxygen|serum|FCS|FBS|air|CI|confidence|credible|prediction)\b"
    r"|置信|可信区间|预测区间)", re.I)
CAPTION = re.compile(r"^(?:figure|fig\.?|table)\s*\d+[a-z]?\.", re.I)


def _result_number(claim):
    for match in MEASURE.finditer(claim):
        if not CONDITION.match(claim[match.end():]):
            return match.group()
    return ""


def _parts(text):
    # Parenthetical statistics belong with their qualifiers, including their commas.
    start = depth = 0
    pieces = []
    for i, char in enumerate(text):
        if char in "(（[":
            depth += 1
        elif char in ")）]":
            depth = max(0, depth - 1)
        elif not depth and CLAUSE.match(text, i):
            if text[start:i].strip():
                pieces.append(text[start:i + 1].strip())
            start = i + 1
    if text[start:].strip():
        pieces.append(text[start:].strip())
    return pieces


def _figure_caption(slide, materials):
    """Use the actual panel legend when the cited caption contains paired panels."""
    ev = slide.get("evidence") or {}
    title = ev.get("quote") or ""
    if not CAPTION.match(title):
        return
    for _, block in mat_mod.all_blocks(materials):
        if block["kind"] != "caption" or not block["text"].startswith(title):
            continue
        if ev.get("locator") and block["locator"] != ev["locator"]:
            continue
        panels = re.match(r"\s*(\(A\)\s+.+?[.!?])\s+(\(B\)\s+.+?[.!?])(?=\s|$)",
                          block["text"][len(title):])
        if panels:
            slide["caption_heading"] = title
            slide["caption_panels"] = list(panels.groups())
            ev.update(quote=block["text"][:len(title) + panels.end()], locator=block["locator"])
            ev.pop("char_start", None)
            ev.pop("char_end", None)
        return


def _page_content(slide):
    ev = slide.get("evidence") or {}
    claim = slide.get("claim") or ""
    quote = ev.get("quote") or ""
    # A supplied paraphrase stays in the outline. Typeset the cited wording.
    if slide.get("caption_panels") and (slide.get("caption_heading") or "") in quote and all(
            panel in quote for panel in slide["caption_panels"]):
        return slide["caption_heading"], slide["caption_panels"]
    text = quote if quote and claim not in quote else claim
    body = [b for b in slide.get("bullets", []) if b and b != text]
    return text, body


def _choose_layout(slide, history, figure):
    if figure:
        left = slide.get("layout") == "figure_left" or history[-1:] == ["figure_right"]
        return ["figure_left" if left else "figure_right"]
    text, body = _page_content(slide)
    choices = []
    if any(_result_number(s) for s in [text, *body]):
        choices.append("number")
    if _talk_role(text) == "limit" or re.search(r"\bbut was not\b", text, re.I):
        choices.append("quote")
    if body or _parts(text)[1:] or _talk_role(text) == "method":
        choices.append("list")
    if body or (figures.REFERENCE.search(text) and _short_title(text, compact=True) != text):
        choices.append("two_col")
    choices.append("statement")
    requested = slide.get("layout")
    if requested in choices:
        choices.remove(requested)
        choices.insert(0, requested)
    return sorted(choices, key=lambda c: history[-1:] == [c])


class _DeckMetrics(TextEngine):
    """Use the actual embedded face and advance widths, including bold."""
    def __init__(self, engine):
        super().__init__(engine.fontset)
        self.faces = {}

    def face(self, text, weight):
        path = self.path_for(text)
        if weight == "bold":
            key = "cjk_bold" if re.search(r"[\u3000-\u9fff\uff00-\uffef]", text) else "latin_bold"
            path = self.fontset.get(key) or path
        if path not in self.faces:
            import pymupdf
            self.faces[path] = pymupdf.Font(fontfile=path)
        return self.faces[path]

    def width(self, text, size_pt, weight="regular"):
        return self.face(text, weight).text_length(text, fontsize=size_pt)

    def lines(self, text, size, width, weight):
        lines = []
        for paragraph in text.splitlines():
            line = ""
            for token in re.findall(r"[\u3000-\u9fff\uff00-\uffef]|[^\s\u3000-\u9fff\uff00-\uffef]+|[^\S\n]+", paragraph):
                if line.strip() and self.width((line + token).rstrip(), size, weight) > width:
                    lines.append(line.rstrip())
                    line = ""
                line += token if line else token.lstrip()
            if line.strip():
                lines.append(line.rstrip())
        return lines


def _short_title(claim: str, limit: int = 12, compact: bool = False) -> str:
    """Keep an exact prefix ending at punctuation or before a trailing modifier."""
    if not compact and len(claim.split()) <= limit:
        return claim
    # Parenthetical statistics, units and compound identifiers stay together.
    depth = 0
    cuts = []
    for match in re.finditer(r"[()（）\[\]]|[,;:，；：](?!\d)|\s+(?=(?:at|in|during|for|by|but|where|when)\s)", claim, re.I):
        token = match.group()
        if token in ("(", "（", "["):
            depth += 1
        elif token in (")", "）", "]"):
            depth = max(0, depth - 1)
        elif not depth:
            cut = match.start()
            prefix = claim[:cut]
            if 3 <= len(prefix.split()) <= limit and claim[cut:].strip():
                cuts.append((not token.isspace(), cut))
    if cuts:
        return claim[:max(cuts)[1]]
    # An indivisible clause stays intact. Its word count is reported in uncertainty.
    return claim


class _Page:
    def __init__(self, canvas, profile, metrics):
        self.w, self.h = canvas["w"], canvas["h"]
        self.pitch = (self.w - 2 * MARGIN + GUTTER) / 12
        self.top = 48
        self.bottom = STEP * math.floor((self.h - 56) / STEP)
        self.accent = profile["deck"].get("accent", "#12355B")
        self.min_pt = profile["deck"].get("min_pt", 9)
        self.base_pt = profile["deck"].get("body_pt", 20)
        self.metrics = metrics
        self.items = []
        self.omissions = []

    def box(self, col=0, span=12, top=None, bottom=None):
        y = self.top if top is None else top
        return (MARGIN + col * self.pitch, y, span * self.pitch - GUTTER,
                (self.bottom if bottom is None else bottom) - y)

    def rect(self, name, box, fill):
        self.items.append(scene_mod._rect_item(name, *box, fill=fill, sw=0))

    ROLE_CAP = {"claim": 28, "lead": 28, "heading": 28, "quote": 22, "measure": 28,
                "clause": 16, "detail": 16, "conditions": 16, "panel": 16,
                "reference": 16}

    def text(self, name, text, box, size, bold=False, color=INK, panel=None, inset=0,
             whole=False, min_size=0):
        if not text:
            return
        cap = next((v for k, v in self.ROLE_CAP.items() if name.startswith(k)), 16)
        size = min(size, cap)
        x, y, w, h = box
        weight = "bold" if bold else "regular"
        available = w - 2 * inset
        source = text
        minimum = max(self.min_pt, min_size, 16 if whole else 0)
        if whole:
            while size > minimum and any(self.metrics.width(line, size, weight) > available - 1
                                         for line in text.splitlines()):
                size -= 1
        face = self.metrics.face(text, weight)

        def measure(pt):
            lines = self.metrics.lines(text, pt, available - 1, weight)
            asc = math.ceil(face.ascender * pt / STEP) * STEP
            desc = math.ceil(-face.descender * pt / STEP) * STEP
            leading = max(1, round(1.04 * pt / STEP)) * STEP
            height = asc + desc + max(0, len(lines) - 1) * leading
            if lines and height <= h - 2 * inset and all(
                    self.metrics.width(line, pt, weight) <= available - 1 for line in lines):
                return lines, asc, leading, height
            return None

        while True:
            low, high = minimum, max(size, minimum)
            plan = measure(low)
            if plan:
                while high - low >= 1:
                    trial = math.ceil((low + high) / 2)
                    candidate = measure(trial)
                    if candidate:
                        low, plan = trial, candidate
                    else:
                        high = trial - 1
                lines, asc, leading, height = plan
                pt = low
                break
            clauses = _parts(text)
            if whole or min_size or len(clauses) < 2:
                raise InputIssue("constraint_conflict", "完整分句在最小字号下仍放不进文本框。", text=source)
            text = text[:text.rfind(clauses[-1])].rstrip(" ,;，；")
        if not whole and text != source:
            self.omissions.append(source[len(text):])
        start = y + STEP * math.floor((h - height) / (2 * STEP))
        if panel:
            # The coloured cell hugs its contents (one baseline of padding per side).
            pad = min(start - y, inset)
            self.rect(name + "_panel", (x, start - pad, w, height + 2 * pad), panel)
        for j, line in enumerate(lines):
            item = scene_mod._text_item(name + "_" + str(j), x + inset,
                                        start + asc + leading * j, line, pt,
                                        fill=color, weight=weight)
            family = "cjk_family" if re.search(r"[\u3000-\u9fff\uff00-\uffef]", line) else "latin_family"
            item.update(w=available, font_name=self.metrics.fontset[family], box=list(box))
            if whole and j == 0:
                # PDF uses measured baselines; PowerPoint wraps the same source in one frame.
                item.update(frame_text=text, frame_leading=leading,
                            frame_height=(len(lines) - 1) * leading + pt * 1.6)
            elif whole:
                item["frame_continuation"] = True
            self.items.append(item)

    def compose(self, layout, text, body, figure):
        x, y, w, h = self.box()
        def rows(contents, left, top, width, bottom, bullets=False, panel=None, min_size=0):
            if not contents:
                return
            height = STEP * math.floor((bottom - top) / (STEP * len(contents)))
            for i, clause in enumerate(contents):
                row_y = top + i * height
                indent = 24 if bullets else 0
                self.text("detail%d" % i, clause, (left + indent, row_y, width - indent, height),
                          16, panel=panel, inset=8 if panel else 0, min_size=min_size)
                if bullets:
                    first = next(it for it in self.items if it["id"] == "detail%d_0" % i)
                    self.rect("bullet%d" % i, (left + 8, first["y"] - 8, 4, 4), self.accent)

        if layout.startswith("figure_"):
            caption = figure["caption"]
            prose = [s for s in [text, *body] if s not in caption]
            # Keep short supporting sentences beside their nearest paragraph.
            # If the caption is the only paragraph, attach them to it.
            paragraphs = []
            for sentence in prose:
                if len(sentence.split()) < 6:
                    if paragraphs:
                        paragraphs[-1] += " " + sentence
                    else:
                        caption += " " + sentence
                else:
                    paragraphs.append(sentence)
            if len(caption.split()) < 6 and paragraphs:
                caption += " " + paragraphs.pop(0)
            fw = STEP * round(w * (.5 if paragraphs else .75) / STEP)
            left = layout == "figure_left"
            tx, tw = (x + fw + GUTTER if left else x), w - fw - GUTTER
            fx = x if left else x + tw + GUTTER
            # Measure the entire legend before allocating the rest of the column to art.
            lines = self.metrics.lines(caption, 16, fw - 1, "regular")
            face = self.metrics.face(caption, "regular")
            caption_h = STEP * (math.ceil(face.ascender * 16 / STEP)
                                + math.ceil(-face.descender * 16 / STEP)) + 16 * (len(lines) - 1)
            art_h = h - caption_h - GUTTER
            if art_h <= 0:
                raise InputIssue("constraint_conflict", "完整图注与图片无法在同一栏放下。")
            scale = min(fw / figure["width"], art_h / figure["height"])
            iw = scale * figure["width"]
            ih = iw * figure["height"] / figure["width"]
            self.items.append(dict(t="image", id="figure", src=figure["src"],
                                   x=fx + (fw-iw)/2, y=y + art_h-ih, w=iw, h=ih))
            if paragraphs:
                height = h / len(paragraphs)
                for i, paragraph in enumerate(paragraphs):
                    self.text("claim" if i == 0 else "detail%d" % i, paragraph,
                              (tx, y + i * height, tw, height), 16, whole=True)
            self.text("caption", caption, (fx, self.bottom-caption_h, fw, caption_h),
                      16, whole=True)
            return
        if layout == "number":
            sentences = [text, *body]
            measured = next(i for i, sentence in enumerate(sentences) if _result_number(sentence))
            height = STEP * math.floor((h - 80) / (STEP * len(sentences)))
            for i, sentence in enumerate(sentences):
                if i == measured:
                    # A result in a supporting observation belongs beside that observation.
                    self.text("measure", _result_number(sentence), (x, y, w, 72), 28, True,
                              self.accent, panel=CARD, inset=8)
                    y += 80
                name = "claim" if i == 0 else "detail%d" % (i - 1)
                self.text(name, sentence, (x, y, w, height), 16 if body else self.base_pt,
                          whole=i == 0, min_size=16)
                y += height
            return

        title = _short_title(text, compact=not body and layout in ("quote", "two_col", "list"))
        remainder = text[len(title):].lstrip(" ,;:，；：")
        support = ([text if body else remainder] if remainder else []) + list(body)
        if layout == "quote":
            if not body and not remainder:
                raise InputIssue("constraint_conflict", "引文缺少可独立展示的限定条件。")
            self.text("claim", title, (x, y, w, 128), 28, True)
            self.rect("quote_rule", (x, y + 152, 4, self.bottom - y - 184), self.accent)
            rows(support if body else [text], x + 16, y + 144, w - 16, self.bottom, panel=CARD)
        elif layout == "two_col":
            if not support:
                raise InputIssue("constraint_conflict", "双栏缺少第二栏内容。")
            lw = STEP * round(.46 * w / STEP)
            self.text("claim", title, (x, y + 48, lw, 144), 28, True)
            rows(support, x + lw + GUTTER, y + 48, w - lw - GUTTER,
                 self.bottom - 48, panel=CARD)
        elif layout == "list":
            if not support:
                raise InputIssue("constraint_conflict", "列表缺少条目。")
            self.text("claim", title, (x, y, w, 96), 28, True)
            rows(support, x, y + 104, w, self.bottom, bullets=True, panel=CARD)
        else:
            height = 112 if support else h
            self.text("claim", title, (x, y, w, height), 28, True, panel=CARD, inset=16)
            rows(support, x, y + height, w, self.bottom)

    def locate(self, locator):
        if locator:
            item = scene_mod._text_item("locator", MARGIN, self.bottom + 32, locator, 9, fill=MUTED)
            width = self.w - 2 * MARGIN
            if self.metrics.width(locator, 9) > width:
                raise InputIssue("constraint_conflict", "证据定位超出页脚宽度。", locator=locator)
            item.update(w=width, box=[MARGIN, self.bottom + 16, width, 24])
            self.items.append(item)


def _ink_area(page):
    """Union of painted content bounds. Empty text frame area is never counted."""
    boxes = []
    for item in page.items:
        if item["t"] == "text":
            face = page.metrics.face(item["s"], item["weight"])
            width = page.metrics.width(item["s"], item["size"], item["weight"])
            boxes.append((item["x"], item["y"] - item["size"] * face.ascender,
                          item["x"] + width, item["y"] - item["size"] * face.descender))
        elif item["t"] == "image" or (item["t"] == "rect" and item.get("fill")):
            boxes.append((item["x"], item["y"], item["x"] + item["w"], item["y"] + item["h"]))
    xs = sorted({x for left, _, right, _ in boxes for x in (left, right)})
    area = 0
    for left, right in zip(xs, xs[1:]):
        last = page.top
        for top, bottom in sorted((t, b) for x, t, end, b in boxes if x < right and end > left):
            area += (right - left) * max(0, bottom - max(top, last))
            last = max(last, bottom)
    return area / ((page.w - 2 * MARGIN) * (page.bottom - page.top))


def _slide_items(slide, idx, profile, metrics, canvas, figure, history):
    ev = slide.get("evidence") or {}
    if ev.get("checked") is False:
        raise InputIssue("missing_input:evidence", "页内主张缺少可逐字定位的引文。",
                         slide=idx, claim=slide.get("claim"))
    text, body = _page_content(slide)
    best = None
    for choice in _choose_layout(slide, history, figure):
        candidate = _Page(canvas, profile, metrics)
        try:
            candidate.compose(choice, text, body, figure)
        except InputIssue:
            continue
        score = (not candidate.omissions, _ink_area(candidate))
        if best is None or score > best[0]:
            best = score, choice, candidate
        if not candidate.omissions:
            break
    if best is None:
        raise InputIssue("constraint_conflict", "完整分句在最小字号下仍放不进可用版式。", slide=idx)
    (_, coverage), layout, page = best
    slide["body_coverage"] = round(coverage, 4)
    page.locate(ev.get("locator"))
    title = " ".join(it["s"] for it in page.items if it["id"].startswith("claim_") and it["t"] == "text")
    if layout != "number" and len(title.split()) > 12:
        slide["long_title"] = title
    slide["shortened"] = page.omissions
    if page.omissions:
        slide["notes"] += "\n最小字号仍超出文本框，省略完整分句：" + " ".join(page.omissions)
    return {"layout": layout, "items": page.items, "notes": slide.get("notes", ""),
            "claim": slide.get("claim"), "source": slide}


def _speaker_notes(slide):
    ev = slide.get("evidence") or {}
    note = slide.get("notes") or ""
    question = slide.get("question") or "原文的哪些条件限定了这项结论？"
    locator = ev.get("locator") or ""
    lines = [note, locator, "适用边界以所引原文的研究对象和观察条件为限。"]
    if question not in note:
        lines.append("可能提问：" + question)
    return "\n".join(line for line in lines if line)


# -------------------------------------------------------------------- run
def run(profile: dict, input_dir: str, out_dir: str, work_dir: str, stage: str = "auto",
        cim_path: str | None = None, quiet: bool = False) -> dict:
    """Never raises: a deck that cannot be built still writes an honest result."""
    from . import runner as runner_mod
    return runner_mod.guard(_run, profile, input_dir, out_dir, work_dir, stage, cim_path, quiet)


def _run(profile, input_dir, out_dir, work_dir, stage, cim_path, quiet):
    t0 = time.time()
    ensure_dir(out_dir)
    ensure_dir(work_dir)
    case = load_case(input_dir)
    constraints = case.get("constraints") or {}
    mode = profile.get("deck_mode")
    cached = os.path.isfile(os.path.join(work_dir, "deck.json")) and profile.get("spec_mode") != "rules"
    text_only = not (mode or cim_path or cached) and stage == "auto"
    selected_files = case.get("materials") or None
    materials = mat_mod.load(input_dir, quiet=quiet, pdf_tables=not text_only,
                             filenames=selected_files)
    require_material(materials)
    issue = material_issue(materials)
    try:
        count = float(constraints.get("slide_count", 1))
        minutes = float(constraints.get("duration_min", 1))
        if not count.is_integer() or count < 1 or not math.isfinite(minutes) or minutes <= 0:
            raise ValueError
        if "slide_count" in constraints:
            constraints["slide_count"] = int(count)
    except (ValueError, TypeError, OverflowError) as exc:
        raise InputIssue("constraint_conflict", "页数必须是正整数，时长必须为有限正数。") from exc
    fontset = fonts_mod.discover(quiet=quiet)
    engine = TextEngine(fontset, quiet=quiet)
    pptx_path = os.path.join(out_dir, "deck.pptx")
    reports, native = {}, None
    metrics = _DeckMetrics(engine)
    designed = []
    edited_pages = {}
    edit_replay = None
    paper = figures.PaperFigures(materials, input_dir, work_dir, out_dir)

    def source_page(slide, idx, theme, canvas, history):
        ev = slide.get("evidence") or {}
        anchored = paper.blocks.get(ev.get("locator"))
        if anchored and ev.get("checked"):
            paragraph = anchored[1]["text"]
            if (slide.get("claim") or "") not in ev["quote"]:
                slide["supplied_claim"] = slide["claim"]
                slide["claim"] = slide.get("caption_heading") or ev["quote"]
            bullets = slide.get("bullets") or []
            rejected = [b for b in bullets if b not in paragraph]
            if rejected:
                slide["unsupported_bullets"] = rejected
            slide["bullets"] = [b for b in bullets if b in paragraph]
        slide.pop("figure", None)
        slide.pop("figure_issue", None)
        return _slide_items(slide, idx, theme, metrics, canvas, paper.for_slide(slide), history)

    authored = read_json(cim_path) if mode and cim_path else None
    source = os.path.join(input_dir, constraints.get("source_deck") or "deck.pptx")
    if mode == "edit" and os.path.isfile(source):
        if os.path.realpath(source) == os.path.realpath(pptx_path):
            raise InputIssue("constraint_conflict", "输出文件与原始幻灯片路径冲突。")
        edits = (authored or case).get("edits")
        if not edits:
            raise InputIssue("missing_input:edits", "编辑现有幻灯片需要编辑指令。")
        if not isinstance(edits, list) or not all(isinstance(edit, dict) for edit in edits):
            raise InputIssue("parse_error:json", "编辑指令必须是对象列表。")
        for edit in edits:
            op = edit.get("op")
            if op == "reorder":
                order = edit.get("order")
                if not isinstance(order, list) or not all(isinstance(i, int) for i in order):
                    raise InputIssue("constraint_conflict", "重排指令需要幻灯片编号列表。")
            elif not isinstance(edit.get("slide_id"), int):
                raise InputIssue("constraint_conflict", "编辑指令需要目标页编号。")
            elif op == "replace_figure" and "image" in edit and "text" not in edit:
                if "replacement" in edit:
                    raise InputIssue("constraint_conflict", "同时更新图号时需要指定原图号 text。")
                continue
            elif not isinstance(edit.get("text"), str):
                raise InputIssue("constraint_conflict", "编辑指令需要目标页编号和原始文字。")
            if op in ("replace_figure", "shorten") and not isinstance(edit.get("replacement"), str):
                raise InputIssue("constraint_conflict", "替换指令需要有效的替换文字。")
            if op == "replace_figure" and "image" not in edit:
                ref = edit["replacement"]
                if not ref or not any(ref in b["text"] for _, b in mat_mod.all_blocks(materials)):
                    raise InputIssue("missing_input:figure", "替换操作引用的图未在材料中找到。")
            elif op == "replace_figure" and not edit["replacement"].strip():
                raise InputIssue("constraint_conflict", "更新图号需要提供新图号。")
        def format_edits(prs, touched):
            if not constraints.get("reflow", False):
                return {}
            source_specs = _edited_specs(prs, case, materials, edits)
            pages = {}
            canvas = {"w": prs.slide_width.pt, "h": prs.slide_height.pt}
            for original, spec_slide in zip(prs.slides, source_specs):
                if original.slide_id not in touched:
                    continue
                try:
                    page = _edited_page(original, spec_slide, canvas, profile, metrics)
                except InputIssue:
                    # An optional reflow must not swallow the requested native edit.
                    page = None
                if page:
                    edited_pages[original.slide_id] = page
                    pages[original.slide_id] = page["layout"]
            return pages

        native, reports["edit_log"] = pptxout.edit_deck(source, pptx_path, edits, format_edits, input_dir)
        with io.BytesIO() as replay_file:
            _, replay = pptxout.edit_deck(source, replay_file, edits, format_edits, input_dir)
        saved_rows = reports["edit_log"]["slides"]
        edit_replay = {"scope": reports["edit_log"]["hash_scope"] + ", slide order",
                       "first": [r["after"] for r in saved_rows],
                       "replay": [r["after"] for r in replay["slides"]]}
        edit_replay["ok"] = saved_rows == replay["slides"]
        spec = {"slides": _edited_specs(native, case, materials, edits)}
        for spec_slide, row in zip(spec["slides"], saved_rows):
            spec_slide["rendered_layout"] = row.get("composition", "original")
    elif mode == "outline":
        from .runner import _read_text
        spec = _outline_spec(materials, constraints, authored, _read_text(os.path.join(input_dir,"task.md")))
        reports["outline"] = spec
        if len({s["claim"] for s in _candidates(materials, include_heading_fallback=False)}) < 2:
            issue = InputIssue("missing_input:claims", "材料不足以支持多条独立主张，已生成简要提纲。")
    elif mode in ("edit", "template"):
        template_path = os.path.join(input_dir, constraints.get("template") or "template.pptx")
        template = template_path if mode == "template" and os.path.isfile(template_path) else None
        if authored and mode == "template":
            spec = authored
        else:
            candidates = _candidates(materials)
            default_count = len(candidates) if template else min(10, len(candidates))
            count = int(constraints.get("slide_count") or default_count)
            spec = {"slides": candidates[:count]}
        if not spec["slides"]:
            raise InputIssue("missing_input:claims", "模板填充需要至少一条主张。")
        for i, s in enumerate(spec["slides"], 1):
            s["no"] = i
            if not authored or mode == "edit":
                s["minutes"] = float(constraints.get("duration_min", 0)) / len(spec["slides"])
                s["notes"] = "展示原文后，请听众根据页内定位核对这一主张的适用条件。"
            _anchor(s, materials)
        if template and os.path.realpath(template) == os.path.realpath(pptx_path):
            raise InputIssue("constraint_conflict", "输出文件与模板路径冲突。")
        def template_page(slide):
            nonlocal issue
            ev = slide.get("evidence") or {}
            if ev.get("checked") is False:
                raise InputIssue("missing_input:evidence", "模板页的主张缺少可定位的引文。")
            block = paper.blocks.get(ev.get("locator"))
            title = slide.get("claim") or ""
            quote = ev.get("quote") or ""
            support = pptxout.template_title_support(title, quote, block[1]["text"] if block else quote)
            slide["title_support"] = support
            if support == "unverified":
                slide["supplied_claim"] = title
                slide["claim"] = title = quote
                issue = issue or InputIssue("missing_input:evidence", "所给标题未能从引文核实，已使用可定位原句。",
                                            slide=slide["no"])
            slide["notes"] = _speaker_notes(slide)
            body = [line for line in slide.get("bullets", []) if line and line != title]
            if block:
                slide["unsupported_bullets"] = [line for line in body if line not in block[1]["text"]]
                body = [line for line in body if line in block[1]["text"]]
            figure = paper.for_slide(slide)
            if figure:
                body = list(dict.fromkeys([*body, figure["caption"]]))
            return title, body, figure

        native, template_report = pptxout.adapt_template(
            template, pptx_path, spec["slides"], constraints.get("layouts", []), template_page)
        if mode == "edit":
            issue = InputIssue("missing_input:starting_deck", "缺少原稿，已根据材料生成基础幻灯片。",
                               starting_deck="generated")
            reports["edit_log"] = {"starting_deck": "generated", "operations": []}
        else:
            reports["template_report"] = template_report
            if template is None:
                template_report["fallback"] = "builtin"
                issue = InputIssue("missing_input:template", "缺少模板，已使用内置宽屏母版。")
    else:
        spec = load_spec(work_dir, materials, constraints, profile, explicit=cim_path, stage=stage)
        if not spec.get("slides"):
            spec["slides"] = _candidates(materials)[:1]
            issue = InputIssue("missing_input:claims", "材料仅支持简要摘录，已生成单页幻灯片。")
    if profile["deck"].get("evidence", True) is False:
        for slide in spec.get("slides", []):
            slide["evidence"] = {}
            slide.setdefault("notes", slide.get("claim"))
    else:
        for slide in spec.get("slides", []):
            if slide.get("kind") == "figure":
                _figure_caption(slide, materials)
            _anchor(slide, materials)

    slides = spec.get("slides") or []
    if not mode and constraints.get("slide_count") and len(slides) > int(constraints["slide_count"]):
        slides = slides[:int(constraints["slide_count"])]
    deck = {"canvas": {"w": 960.0, "h": 540.0},
            "slides": [], "title": spec.get("title") or case.get("title") or ""}
    pdf_path = os.path.join(out_dir, "deck.pdf")
    pdf_info, native_render = None, None
    if designed:
        deck.update(canvas={"w": native.slide_width.pt, "h": native.slide_height.pt}, slides=designed)
    elif native is not None:
        from . import office_pdf
        size = (native.slide_width.pt, native.slide_height.pt)
        pdf_info, native_render = office_pdf.render(pptx_path, pdf_path, len(native.slides), size)
        deck.update(canvas=dict(zip(("w", "h"), size)), slides=[{"items": []} for _ in native.slides])
        if pdf_info is None:
            deck.update(_native_scene(native, engine, os.path.join(work_dir, "preview-media")))
            for i, original in enumerate(native.slides):
                page = edited_pages.get(original.slide_id) or deck["slides"][i]
                deck["slides"][i] = page
                page["items"].append(scene_mod._text_item("preview_warning", size[0] - 8,
                    size[1] - 5, "简化预览 · 母版和字体请以 PPTX 为准", 9, anchor="end"))
            issue = issue or InputIssue("missing_input:office_renderer", native_render["detail"])
    else:
        for i, s in enumerate(slides, 1):
            if profile["deck"].get("evidence", True):
                original = s.setdefault("speaker_guidance", s.get("notes") or "")
                s["notes"] = _speaker_notes(dict(s, notes=original))
            built = source_page(s, i, profile, deck["canvas"],
                                 [p["layout"] for p in deck["slides"]])
            deck["slides"].append(built)

    for source_slide, page in zip(slides, deck["slides"]):
        if page.get("layout"):
            source_slide["rendered_layout"] = page["layout"]
            if native is None:
                source_slide["layout"] = page["layout"]
    write_json(os.path.join(work_dir, "deck.json"), spec)

    # ---- render
    if pdf_info is None:
        pdf_info = pdfout.write_pages([{"canvas": deck["canvas"], "items": s["items"]}
                                       for s in deck["slides"]], pdf_path, fontset,
                                      title=deck["title"])
    png_dir = ensure_dir(os.path.join(out_dir, "previews"))
    pngs = []
    for i in range(pdf_info["pages"]):
        png_path = os.path.join(png_dir, "slide-%02d.png" % (i + 1))
        raster.from_pdf_page(pdf_path, png_path, 150, page=i)
        pngs.append(png_path)
    sheet = raster.contact_sheet(pngs, os.path.join(out_dir, "contact-sheet.png"), cols=3)

    template = None
    tpl = constraints.get("template")
    if tpl:
        cand = tpl if os.path.isabs(tpl) else os.path.join(input_dir, tpl)
        if os.path.exists(cand):
            template = cand
    pptx_info = ({"bytes": os.path.getsize(pptx_path)} if native is not None else
                 pptxout.write_deck(deck, pptx_path, png_dir=None, template=template))
    reopened = pptxout.reopen_report(pptx_path)
    if native is None:
        reports["template_report"] = {"source": os.path.basename(template) if template else "builtin",
                                      "slide_size_pt": reopened["slide_size_pt"],
                                      "layouts_found": reopened["layouts_found"],
                                      "slides": reopened["slides"]}

    # ---- checks
    checks = _checks(spec, slides, deck, materials, pdf_info, reopened, constraints,
                     profile, engine)
    checks["pptx"] = {"file": os.path.basename(pptx_path), "bytes": pptx_info["bytes"],
                      "slides": reopened["slide_count"], "shapes": reopened["shape_count"],
                      "notes_chars": reopened["notes_chars"],
                      "checks": {"reopens": reopened["reopened"],
                                 "slide_count_matches": reopened["slide_count"] == len(deck["slides"]),
                                 "has_text_shapes": reopened["text_shapes"] >= len(deck["slides"]) * 2,
                                 "has_notes": reopened["notes_chars"] > 0}}
    checks["pdf"] = {"file": os.path.basename(pdf_path), "bytes": pdf_info["bytes"],
                     "pages": pdf_info["pages"], "fonts": pdf_info["fonts"],
                     "text_chars": pdf_info["text_chars"],
                     "checks": {"page_size_16_9": abs(pdf_info["page_mm"][0] - 338.7) < 1.0,
                                "fonts_embedded": all((f.get("ext") or "n/a") not in ("n/a", "")
                                                      for f in pdf_info["fonts"]),
                                "text_extractable": pdf_info["text_chars"] > 200,
                                "pages_match_slides": pdf_info["pages"] == len(deck["slides"])}}
    checks["png"] = {"files": len(pngs), "dpi": 150,
                     "checks": {"one_per_slide": len(pngs) == len(deck["slides"])}}

    if profile.get("id") == "p6":
        import pymupdf
        with pymupdf.open(pdf_path) as delivered:
            matched = []
            for spec_page, page in zip(deck["slides"], delivered):
                visible = ["".join(it["s"].split()) for it in spec_page["items"]
                           if it.get("t") == "text" and it.get("s", "").strip() and it["id"] != "locator"]
                actual = "".join(page.get_text().split())
                matched.append(bool(visible) and all(text in actual for text in visible))
        checks["pdf"]["pages_with_expected_text"] = matched
        checks["pdf"]["checks"]["text_extractable"] = len(matched) == len(slides) and all(matched)

    if mode:
        if mode == "outline":
            import pymupdf
            def normalized_content(text):
                return re.sub(r"[\W_]+", "", text.casefold())
            with pymupdf.open(pdf_path) as delivered:
                matched = [bool(normalized_content(s["claim"])) and
                           normalized_content(s["claim"]) in normalized_content(page.get_text())
                           for s, page in zip(slides, delivered)]
            checks["pdf"]["pages_with_expected_claim"] = matched
            checks["pdf"]["checks"]["text_extractable"] = len(matched)==len(slides) and all(matched)
            checks["evidence"]["backup_failed"] = [s["question"] for s in spec["qa_backup"]
                                                  if not s["evidence"]["checked"]]
            checks["evidence"]["ok"] &= not checks["evidence"]["backup_failed"]
        if native is not None:
            checks["pdf"]["checks"].pop("page_size_16_9")
            checks["pdf"]["checks"]["matches_pptx_size"] = all(
                abs(v - actual) < 0.1 for v, actual in zip(pdf_info["page_pt"], reopened["slide_size_pt"]))
            checks["pdf"].update(native_render or {"renderer": "vector scene"})
            if native_render:
                checks["pdf"]["checks"]["rendered_from_pptx"] = native_render["fidelity"] == "native"
                checks["png"]["source"] = "deck.pdf"
            checks["pdf"]["checks"]["text_extractable"] = pdf_info["text_chars"] > 0
            checks["pptx"]["checks"]["has_text_shapes"] = all(s["texts"] for s in reopened["slides"])
            if mode == "edit" and not any(s["notes"] for s in slides):
                del checks["pptx"]["checks"]["has_notes"]
    checks["summary"] = exportcheck.summarize(checks)
    checks["export_ok"] = checks["summary"]["ok"]

    status = _status(materials, slides, checks, constraints)
    if issue:
        status = "partial"
    artifacts = {"editable": "deck.pptx", "pdf": "deck.pdf",
                 "exports": [{"format": "pptx", "path": "deck.pptx", "bytes": pptx_info["bytes"]},
                             {"format": "pdf", "path": "deck.pdf", "bytes": pdf_info["bytes"],
                              "pages": pdf_info["pages"]}],
                 "previews": []}
    for path in [sheet["path"], *pngs]:
        if path:
            relative = os.path.relpath(path, out_dir).replace(os.sep, "/")
            artifacts["exports"].append({"format": "png", "path": relative,
                                         "bytes": os.path.getsize(path)})
            artifacts["previews"].append(relative)

    total_min = sum(float(s.get("minutes") or 0) for s in slides)
    for key, report in reports.items():
        artifacts[key] = key + ".json"
        write_json(os.path.join(out_dir, artifacts[key]), report)
    outline = [{"no": i, "kind": s.get("kind"), "claim": s.get("claim"),
                "minutes": s.get("minutes"), "layout": s.get("rendered_layout"),
                "shortened": s.get("shortened", []), "evidence": (s.get("evidence") or {}).get("locator"),
                "figure": s.get("figure"), "figure_reference": (s.get("evidence") or {}).get("figure")}
               for i, s in enumerate(slides, 1)]
    claims = []
    for i, s in enumerate(slides, 1):
        ev = dict(s.get("evidence") or {})
        claims.append({"slide": i, "claim": s.get("claim"), "evidence": ev,
                       **({"note_evidence": s["note_evidence"]} if s.get("note_evidence") else {})})
    notes = {"total_chars": sum(len(s.get("notes") or "") for s in slides),
             "per_slide": [{"slide": i, "chars": len(s.get("notes") or ""),
                            "notes": s.get("notes")} for i, s in enumerate(slides, 1)]}

    from . import contract as contract_mod
    result = contract_mod.build(
        case, {"entities": [], "relations": [], "numerics": [], "unknown": [],
               "legend": [], "zones": []}, None, artifacts, checks,
        {"deck": {"slides": len(slides), "minutes": total_min,
                  "minutes_budget": constraints.get("duration_min"),
                  **({"qa_minutes": spec["qa_minutes"], "talk_minutes": spec["talk_minutes"]} if mode == "outline" else {})},
         "checks": {k: v.get("checks") for k, v in checks.items() if isinstance(v, dict)}},
        materials, status, _uncertainty(materials, checks, constraints, slides),
        [{"what": "built %d slides from the deck spec" % len(slides),
          "why": "one claim per slide, each with a source anchor"},
         {"what": "rendered PPTX + PDF + %d slide previews" % len(pngs),
          "why": "reviewers must be able to see the real output"}],
        extra={"figure": [s["figure"] | {"slide": i} for i, s in enumerate(slides, 1) if s.get("figure")],
               "outline": outline, "claims": claims, "notes": notes, **reports,
               "slides": {"count": len(slides), "size_pt": deck["canvas"],
                          "preview_files": len(pngs)}})

    sc = {"profile": profile.get("id"), "case_id": result.get("case_id"),
          "status": status,
          "checks": [{"name": "contract",
                      "ok": result["_contract_report"]["covered"] == result["_contract_report"]["fields"],
                      "blocking": True,
                      "detail": result["_contract_report"]},
                     {"name": "evidence", "ok": checks["evidence"]["ok"],
                      "blocking": True, "detail": checks["evidence"]},
                     {"name": "structure", "ok": checks["structure"]["ok"],
                      "blocking": True, "detail": checks["structure"]},
                     {"name": "export", "ok": checks["export_ok"],
                      "blocking": True, "detail": {k: v.get("checks") for k, v in checks.items()
                                                   if isinstance(v, dict) and "checks" in v}},
                     {"name": "notes", "ok": checks["notes"]["ok"],
                      "blocking": False, "detail": checks["notes"]}],
          "ok": None, "summary": ""}
    if edit_replay is not None:
        sc["checks"].append({"name": "determinism", "blocking": True,
                             "ok": edit_replay["ok"], "detail": edit_replay})
    sc["failed"] = [c["name"] for c in sc["checks"] if not c["ok"]]
    sc["would_block_release"] = [c["name"] for c in sc["checks"]
                                 if not c["ok"] and c.get("blocking")]
    sc["ok"] = not sc["would_block_release"]
    sc["summary"] = "%d/%d blocks passed" % (len(sc["checks"]) - len(sc["failed"]),
                                            len(sc["checks"]))
    if not sc["ok"] and status == "success":
        status = "partial"
        result["status"] = status
        sc["status"] = status

    if mode == "edit" and reports["edit_log"].get("starting_deck") == "generated":
        result["starting_deck"] = "generated"
    explain(result, issue)
    write_json(os.path.join(out_dir, "slide_evidence.json"),
               {"case_id": case.get("case_id"), "slides": claims})
    write_text(os.path.join(out_dir, "speakers_notes.md"), _notes_md(slides))
    write_text(os.path.join(out_dir, "outline.md"), _outline_md(slides, total_min,
               constraints.get("duration_min"), spec.get("qa_window"),
               spec.get("qa_backup") if mode == "outline" else None))
    write_json(os.path.join(out_dir, "selfcheck.json"), sc)
    write_text(os.path.join(out_dir, "selfcheck.md"), _selfcheck_md(sc))
    result["qa"]["seconds"] = round(time.time() - t0, 3)
    write_json(os.path.join(out_dir, "result.json"), result)
    write_json(os.path.join(work_dir, "run.json"),
               {"profile": profile.get("id"), "elapsed_s": result["qa"]["seconds"],
                "finished": now_iso()})
    return result


def _figure_profile(profile: dict) -> dict:
    base = dict(profile.get("figure_base") or {})
    fig = {
        "id": "p6-strip", "kind": "figure",
        "canvas": base.get("canvas", {"w_mm": 150, "h_mm": 62, "dpi": 300, "margin_mm": 4}),
        "type": base.get("type", {"title": 0.1, "entity": 5.6, "note": 4.8, "panel": 6,
                                  "zone_label": 4.6, "leading": 1.2, "min_pt": 4.2}),
        "stroke": base.get("stroke", {"box": 0.6, "flow": 0.8, "hair": 0.3, "zone": 0.4}),
        "palette": profile.get("palette") or ["#0072B2"],
        "layout": {"grammar": "lanes", "gap_x": 8, "gap_y": 4, "node_pad_x": 3, "node_pad_y": 2,
                   "max_node_pt": 60, "feedback_offset": 6, "title": False, "legend": False,
                   "footnote": False, "auto_panels": False, "zones": "off", "kind_order": [],
                   "fit_canvas": True, "crop_pad": 5},
        "cim": profile.get("cim") or {"max_entities": 9, "default_zone": "main",
                                      "kind_rules": [], "zone_rules": [], "zone_labels": {}},
        "exports": {"formats": ["png"], "dpi": 300},
        "qa": {"min_font_pt": 4.0, "max_overlaps": 0, "max_text_overflow": 0,
               "max_offcanvas": 0, "max_edge_crossings": 6},
    }
    return fig


def _checks(spec, slides, deck, materials, pdf_info, reopened, constraints, profile, engine):
    # evidence per slide
    ev_ok, ev_rows = 0, []
    for s in slides:
        ev = s.get("evidence") or {}
        quote = ev.get("quote")
        rec = ev
        res = ev_mod.verify(rec, materials) if quote and rec else {"ok": False, "reason": "no_quote"}
        ev_ok += 1 if res["ok"] else 0
        ev_rows.append({"slide": s.get("no"), "quote": (quote or "")[:80],
                        "locator": (rec or {}).get("locator"), "ok": res["ok"],
                        "reason": res.get("reason")})
    evidence = {"checked": len(slides), "passed": ev_ok,
                "pass_rate": round(ev_ok / max(1, len(slides)), 3),
                "rows": ev_rows, "ok": ev_ok == len(slides)}

    # structure: constraints + one claim per slide
    problems = []
    want = constraints.get("slide_count")
    if want and len(slides) != int(want):
        problems.append("slide_count %d != %s" % (len(slides), want))
    no_claim = [i for i, s in enumerate(slides, 1) if not (s.get("claim") or "").strip()]
    if no_claim:
        problems.append("slides without claim: %s" % no_claim)
    budget = constraints.get("duration_min")
    if spec.get("qa_minutes"):
        budget = spec["talk_minutes"]
    total = sum(float(s.get("minutes") or 0) for s in slides)
    if budget and abs(total - float(budget)) > 0.05 * float(budget):
        problems.append("minutes %.1f != budget %s" % (total, budget))
    structure = {"problems": problems, "total_minutes": round(total, 2),
                 "budget": budget, "ok": not problems}

    # notes must add information, not echo the slide
    notes_rows, bad = [], []
    for s in slides:
        body = " ".join([s.get("claim") or ""] + list(s.get("bullets") or []))
        note = s.get("notes") or ""
        j = _jaccard(body, note)
        notes_rows.append({"slide": s.get("no"), "jaccard": round(j, 2)})
        if note and j >= 0.5:
            bad.append(s.get("no"))
    notes = {"rows": notes_rows, "echoing_slides": bad, "ok": not bad}

    return {"evidence": evidence, "structure": structure, "notes": notes}


def _jaccard(a: str, b: str) -> float:
    ta = set(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]{2,}", (a or "").lower()))
    tb = set(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]{2,}", (b or "").lower()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _status(materials, slides, checks, constraints) -> str:
    if not materials.get("sources"):
        return "failed"
    if not slides:
        return "failed"
    if not checks["evidence"]["ok"] or not checks["structure"]["ok"] or not checks["export_ok"]:
        return "partial"
    return "success"


def _uncertainty(materials, checks, constraints, slides) -> list:
    out = []
    for w in materials.get("warnings", []):
        out.append({"item": w.get("file"), "reason": w.get("issue"), "detail": w.get("detail")})
    for row in checks["evidence"]["rows"]:
        if not row["ok"]:
            out.append({"item": "slide %s" % row["slide"], "reason": "evidence_" + str(row["reason"]),
                        "detail": row["quote"]})
    for slide in slides:
        item = "slide %s" % slide.get("no")
        if slide.get("figure_issue"):
            out.append({"item": item, "reason": slide["figure_issue"],
                        "locator": (slide.get("evidence") or {}).get("locator")})
        if slide.get("body_coverage", 1) < .08:
            out.append({"item": item, "reason": "sparse_source_layout", "coverage": slide["body_coverage"]})
        if slide.get("supplied_claim"):
            out.append({"item": item, "reason": "supplied_claim_replaced_by_quote",
                        "detail": slide["supplied_claim"]})
        if slide.get("long_title"):
            out.append({"item": item, "reason": "no_short_clause_boundary", "detail": slide["long_title"]})
        for bullet in slide.get("unsupported_bullets", []):
            out.append({"item": item, "reason": "bullet_without_verbatim_source", "detail": bullet})
    for p in checks["structure"]["problems"]:
        out.append({"item": "structure", "reason": "constraint_mismatch", "detail": p})
    if constraints.get("template") is None and not constraints.get("source_deck"):
        out.append({"item": "template", "reason": "no_template_supplied",
                    "detail": "built-in 16:9 master used; if the case supplies a .pptx master "
                              "it is opened and inherited instead"})
    return out


def _notes_md(slides) -> str:
    lines = ["# Speaker notes", ""]
    for i, s in enumerate(slides, 1):
        lines.append("## Slide %d — %s" % (i, (s.get("claim") or "")))
        lines.append("")
        lines.append(s.get("notes") or "_no notes_")
        quote = (s.get("evidence") or {}).get("quote")
        if quote:
            lines.extend(["", quote])
        lines.append("")
    return "\n".join(lines)


def _outline_md(slides, total, budget, qa_window=None, qa_backup=None) -> str:
    lines = ["# Outline", "", "Total: %.1f min (budget %s)" % (total, budget), "",
             "| # | claim | min | evidence |", "|---|---|---|---|"]
    for i, s in enumerate(slides, 1):
        ev = s.get("evidence") or {}
        lines.append("| %d | %s | %s | %s |" % (
            i, (s.get("claim") or "").replace("|", "\\|"), s.get("minutes"),
            ev.get("locator") or ev.get("figure") or "-"))
    if qa_window:
        lines.extend(["", "## 时间安排", ""])
        lines.extend(f"- 第 {s['no']} 页：{s['start_min']:g}–{s['end_min']:g} 分钟" for s in slides)
        lines.append(f"- 问答：{qa_window['start_min']:g}–{qa_window['end_min']:g} 分钟")
    if qa_backup:
        lines.extend(["", "## 主讲提示", ""])
        for slide in slides:
            lines.append(f"- 第 {slide['no']} 页：{slide['why']}。预计提问：{slide['question']}")
        lines.extend(["", "## 独立备答", ""])
        for row in qa_backup:
            evidence = row["evidence"]
            lines.extend([f"### {row['question']}", "", row["claim"], ""])
            if evidence.get("quote") and evidence["quote"] != row["claim"]:
                lines.extend([evidence["quote"], ""])
            lines.extend([f"依据：{evidence.get('locator') or '待核查'}", ""])
            if row.get("scope"):
                lines.extend([row["scope"], ""])
    return "\n".join(lines) + "\n"


def _selfcheck_md(sc) -> str:
    lines = ["# Self-check report", "", "| block | verdict | detail |", "|---|---|---|"]
    for c in sc["checks"]:
        d = c["detail"]
        if c["name"] == "evidence":
            detail = "%d/%d slide quotes re-sliced" % (d.get("passed", 0), d.get("checked", 0))
        elif c["name"] == "structure":
            detail = "problems: %s" % (d.get("problems") or "none")
        elif c["name"] == "notes":
            detail = "slides echoing body: %s" % (d.get("echoing_slides") or "none")
        else:
            detail = str(d)[:120]
        lines.append("| %s | %s | %s |" % (c["name"], "PASS" if c["ok"] else "FAIL", detail))
    ok = not sc["would_block_release"]
    if ok and sc["failed"]:
        verdict = "PASS (non-blocking: %s)" % ", ".join(sc["failed"])
    else:
        verdict = "PASS" if ok else "BLOCKED"
    lines += ["", "**Verdict**: %s — %s" % (verdict, sc["summary"]), ""]
    return "\n".join(lines)

def _anchor(slide, materials):
    ev = slide.setdefault("evidence", {})
    quote = ev.get("quote") or ""
    if quote and not ev.get("locator"):
        found = ev_mod.find(quote, materials)
        if found and found["quote"] == quote:
            ev.update(found)
    check = ev_mod.verify(ev, materials) if quote else {"ok": False}
    if check["ok"] and "char_start" in check:
        ev.update(char_start=check["char_start"], char_end=check["char_end"])
        if not ev.get("figure"):
            ref = re.search(r"\b(?:Fig(?:ure)?\.?|Table)\s+\d+[a-z]?\b", quote, re.I)
            if ref:
                ev["figure"] = ref.group()
    ev["checked"] = check["ok"]


def _technical_audience(audience):
    if re.search(r"non[- ]?technical|non[- ]?specialist|非技术|非专业", audience, re.I):
        return False
    return bool(re.search(r"specialist|technical|lab meeting|engineer|专家|工程|技术|课题组", audience, re.I))


def _allocate_minutes(slides, budget, weights):
    elapsed = cumulative = 0
    for i, (slide, weight) in enumerate(zip(slides, weights), 1):
        cumulative += weight
        until = i + round((budget - len(slides)) * cumulative / sum(weights))
        slide.update(no=i, minutes=(until-elapsed)/100, start_min=elapsed/100, end_min=until/100)
        elapsed = until


def _talk_role(sentence):
    for role, pattern in (
            ("limit", r"limited|limitation|\bonly\b|uncertain|unknown|not (?:tested|evaluated)|no .{1,45} was tested|局限|仅(?:限|覆盖|适用|观察)|(?:尚未|未经|未)(?:验证|测试|评估)|尚不清楚"),
            ("decision", r"recommend|propos(?:e|al)|(?:may|will|should|could) (?:fund|approve|adopt|invest|expand|deploy)|建议|拟推广|决定|试点预算"),
            ("result", r"\bno (?:statistically )?(?:significant |detectable |measurable )?(?:difference|change|effect|improvement)\b|\bdid not (?:differ|change|improve)\b|(?:未见|未发现|未观察到|无)(?:统计学)?(?:显著|明显)?(?:差异|变化|改善)|差异(?:无统计学意义|不显著)"),
            ("result", r"\b(?:fell|rose|higher|lower|improved|reduced|decreased|increased|declined|dropped|outperformed)\b|from\s+\d.{0,24}\s+to\s+\d|降低|升高|下降|提高|缩短|[升降增减]至|(?:从|由)\s*[-+]?\d[^。！？]{0,28}(?:变为|变成|至|到)\s*[-+]?\d"),
            ("method", r"measured|sampled|calibrat|protocol|compared|测量|采样|校准|对照实验"),
            ("result", r"\b(?:figure|table)\s*\d|图\s*\d")):
        if re.search(pattern, sentence, re.I):
            return role
    return "context"


def _candidates(materials, include_heading_fallback=True):
    pool = []
    for _, block in mat_mod.all_blocks(materials):
        if block["kind"] == "heading":
            continue
        # A numbered source reference (e.g. "Fig. 2") belongs to its claim.
        boundary = r"(?<=[.!?])(?<!\bFig\.)(?<!\bFigs\.)(?<!\bEq\.)(?<!\bEqs\.)(?<!\bTab\.)\s+|(?<=[。！？])"
        for sentence in re.split(boundary, block["text"], flags=re.I):
            sentence = sentence.strip()
            if sentence:
                pool.append({"claim": sentence, "evidence": {"quote": sentence,
                                                             "locator": block["locator"]}})
    if not pool and include_heading_fallback:
        for _, block in mat_mod.all_blocks(materials):
            pool.append({"claim": block["text"], "evidence": {"quote": block["text"],
                                                               "locator": block["locator"]}})
    return pool


def _brief_terms(text):
    words = set(re.findall(r"[a-z][a-z0-9-]{2,}", text.casefold()))
    for phrase in re.findall(r"[\u3400-\u9fff]+", text):
        words.update(phrase[i:i+2] for i in range(len(phrase)-1))
    return words


def _outline_spec(materials, constraints, authored=None, brief=""):
    # Abstracts and conclusions often repeat a result. Reserve one slot per
    # distinct sentence and retain the first material locator for each.
    source_claims = {}
    for candidate in _candidates(materials):
        key = " ".join(candidate["claim"].split())
        source_claims.setdefault(key, candidate)
    pool = authored["slides"] if authored else list(source_claims.values())
    if not pool:
        raise InputIssue("missing_input:claims", "提纲需要至少一条可引用的主张。")
    audience = constraints.get("audience", "一般学术听众")
    count = int(constraints.get("slide_count", min(4, len(pool))))
    total = round(float(constraints.get("duration_min", count)) * 100)
    try:
        duration = float(constraints.get("qa_minutes", 0))
        if not math.isfinite(duration) or duration < 0:
            raise ValueError
        reserved = round(duration * 100)
    except (ValueError, TypeError, OverflowError) as exc:
        raise InputIssue("constraint_conflict", "问答时间须为有效的非负分钟数。") from exc
    budget = total - reserved
    if not isinstance(audience, str) or not audience.strip() or budget < count:
        raise InputIssue("constraint_conflict", "提纲需要有效的听众描述和足以分配给各页的时长。")
    specialist = _technical_audience(audience)
    order = ("method","result","limit","context","decision") if specialist else ("result","decision","limit","context","method")
    requested = _brief_terms(brief)
    ranked = pool if authored else sorted(pool, key=lambda s: (
        order.index(_talk_role(s["claim"])), -len(requested & _brief_terms(s["claim"]))))
    # Cover distinct roles before spending spare slides on another detail of the same kind.
    chosen = list(ranked[:count])
    if not authored:
        first = {}
        for s in ranked:
            first.setdefault(_talk_role(s["claim"]), s)
        chosen = (list(first.values()) + [s for s in ranked if s not in first.values()])[:count]
    prompts = {
        "context": ("界定这项研究要回答的问题", "这项观察适用于什么场景？"),
        "method": ("说明比较的测量依据", "采样方式会怎样影响可比性？"),
        "decision": ("区分材料支持的下一步和仍待批准的事项", "作出决定前还需要哪些证据？"),
        "result": ("用原始数据支撑主要结论", "哪个数值或图表支持这项判断？"),
        "limit": ("交代结论的适用范围", "换一个场景还需要补充哪些证据？")}
    weights = []
    for s in chosen:
        role = _talk_role(s["claim"])
        why, question = prompts[role]
        s.setdefault("why", why)
        s.setdefault("question", question)
        s["notes"] = f"面向{audience}，本页要{s['why']}。预计提问：{s['question']}" + (
            "\n" + s["notes"] if s.get("notes") else "")
        weights.append(2 if role == ("method" if specialist else "result") else 1)
    _allocate_minutes(chosen, budget, weights)
    for s in chosen:
        _anchor(s, materials)
    main_quotes = {" ".join(s["evidence"]["quote"].split()) for s in chosen}
    reserve = (authored or {}).get("qa_backup") or [
        row for key, row in source_claims.items() if key not in main_quotes]
    if not reserve:
        reserve = [dict(chosen[-1], question="哪些进一步推论仍需要新材料？",
                        scope="该引文仅支持主讲中已经陈述的结论。")]
    backup = []
    for s in reserve:
        row = {"question": s.get("question") or prompts[_talk_role(s["claim"])][1],
               "claim": s["claim"], "evidence": dict(s.get("evidence") or {}),
               **({"scope": s["scope"]} if s.get("scope") else {})}
        _anchor(row, materials)
        backup.append(row)
    return {"slides": chosen, "audience": audience, "duration_min": total / 100,
            "talk_minutes": budget / 100, "qa_minutes": reserved / 100,
            "qa_window": {"start_min": budget / 100, "end_min": total / 100} if reserved else None,
            "slide_budget": count, "qa_backup": backup}


def _edited_specs(prs, case, materials, edits):
    constraints = case.get("constraints") or {}
    slides = []
    for i, slide in enumerate(prs.slides, 1):
        meta = case.get("slide_evidence", {}).get(str(slide.slide_id), {})
        texts = [frame.text for _, _, frame in pptxout.native_text_frames(slide.shapes) if frame.text.strip()]
        title = slide.shapes.title
        claim = title.text if title is not None else next(iter(texts), "")
        ev = dict(meta)
        for edit in edits:
            if edit["op"] == "replace_figure" and edit["slide_id"] == slide.slide_id and "replacement" in edit:
                ev["figure"] = edit["replacement"]
        if not ev.get("quote"):
            for text in [claim] + texts:
                found = ev_mod.find(text, materials) if text else None
                if found and found["quote"] == text:
                    ev["quote"] = text
                    break
        notes = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
        s = {"no": i, "slide_id": slide.slide_id, "claim": claim, "evidence": ev,
             "notes": notes.text if notes is not None else "",
             "minutes": float(constraints.get("duration_min", 0)) / len(prs.slides)}
        _anchor(s, materials)
        slides.append(s)
    return slides


def _edited_page(slide, spec, canvas, profile, metrics):
    # Imported visual objects and untouched pages retain the author's geometry.
    title = slide.shapes.title
    if title is None or len(slide.shapes) != 2:
        return None
    body = next((s for s in slide.shapes if s.shape_id != title.shape_id), None)
    if body is None or not body.has_text_frame or not title.text or not body.text:
        return None
    measure = _result_number(body.text)
    best = None
    for fraction in (.45, .55, .35, .62):
        page = _Page(canvas, profile, metrics)
        middle = page.top + STEP * round((page.bottom - page.top) * fraction / STEP)
        title_slot = page.box(bottom=middle)
        body_slot = page.box(5, 7, top=middle + STEP) if measure else page.box(top=middle + STEP)
        page.text("title", title.text, title_slot, 120, True)
        page.text("body", body.text, body_slot, 100)
        if page.omissions:
            continue
        if measure:
            page.text("measure", measure, page.box(0, 5, top=middle + STEP), 160, True, page.accent)
        else:
            page.rect("rule", (MARGIN, middle, canvas["w"] - 2 * MARGIN, 2), page.accent)
        score = _ink_area(page)
        if best is None or score > best[0]:
            best = score, page
        if score >= .655:
            break
    if best is None:
        return None
    score, page = best
    page.locate((spec.get("evidence") or {}).get("locator"))
    for shape, name in ((title, "title_"), (body, "body_")):
        lines = [item for item in page.items if item["id"].startswith(name)]
        pptxout.position_text(shape, lines, shape is title)
    pptxout.add_page_items(slide, [item for item in page.items
                                  if not item["id"].startswith(("title_", "body_"))])
    pptxout.write_notes(slide, _speaker_notes(spec), spec)
    return {"layout": "number" if measure else "section", "items": page.items,
            "body_coverage": score}



def _native_scene(prs, engine, image_dir):
    """Text-position review pages. The original PPTX remains the visual authority."""
    pages = []
    for slide in prs.slides:
        items = []
        title = slide.shapes.title
        for shape in slide.shapes:
            picture = pptxout.preview_picture(shape, image_dir)
            if picture:
                items.append(picture)
                continue
            if not shape.has_text_frame or not shape.text.strip():
                continue
            if any(v is None for v in (shape.left, shape.top, shape.width, shape.height)):
                continue
            title_shape = title is not None and shape.shape_id == title.shape_id
            size = 28 if title_shape else 18
            x, y = shape.left.pt + 7, shape.top.pt + 4
            for p in shape.text_frame.paragraphs:
                runs = p.runs
                font = runs[0].font if runs else None
                pt = font.size.pt if font and font.size else size
                for line in engine.wrap(p.text, pt, max(1, shape.width.pt - 14)):
                    items.append(scene_mod._text_item(shape.name, x, y + pt, line, pt,
                                 weight="bold" if title_shape or (font and font.bold) else "regular"))
                    y += pt * 1.25
        pages.append({"items": items})
    return {"canvas": {"w": prs.slide_width.pt, "h": prs.slide_height.pt}, "slides": pages}















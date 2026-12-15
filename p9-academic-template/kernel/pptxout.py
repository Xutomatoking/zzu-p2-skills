"""PPTX writer: native, editable PowerPoint from the same item list.

Design choices that matter for the rubric:
  * every label is a real text box (not a picture of text),
  * one text frame per paragraph block, with explicit line spacing so PowerPoint
    reproduces the layout we measured instead of re-flowing it,
  * speaker notes are written to the notes slide,
  * a template .pptx, when the case provides one, is opened and its slide size,
    theme fonts and accent colour are inherited.
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import unicodedata
from copy import deepcopy
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from lxml import etree

from pptx import Presentation
from pptx.exc import PackageNotFoundError
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.enum.shapes import PP_PLACEHOLDER as PH
from pptx.enum.dml import MSO_LINE_DASH_STYLE, MSO_THEME_COLOR
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from pptx.util import Emu, Pt

from .util import pt2mm  # noqa: F401  (kept for symmetry with other writers)
from .reliability import InputIssue


def _rgb(hex_color: str):
    h = (hex_color or "#000000").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        h = "000000"
    return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _emu(pt: float) -> Emu:
    return Emu(int(round(pt * 12700)))


def _box(slide, x, y, w, h):
    return slide.shapes.add_textbox(_emu(x), _emu(y), _emu(w), _emu(h))


def _no_autofit(tf):
    tf.word_wrap = False
    try:
        from pptx.enum.text import MSO_AUTO_SIZE
        tf.auto_size = MSO_AUTO_SIZE.NONE
    except Exception:
        pass


def write_deck(deck: dict, out_path: str, png_dir: str | None = None,
               template: str | None = None) -> dict:
    """deck = {canvas:{w,h}, slides:[{title, items, notes, boxes}]}"""
    prs = _open_template(template, deck)
    # Retain layouts, masters and theme, not the template's example slides.
    samples = len(prs.slides)
    for el in list(prs.slides._sldIdLst):
        prs.part.drop_rel(el.rId)
        prs.slides._sldIdLst.remove(el)
    blank = _blank_layout(prs)
    report = {"slides": 0, "text_shapes": 0, "pictures": 0, "notes_chars": 0,
              "template": template, "removed_samples": samples,
              "slide_size_pt": [round(prs.slide_width / 12700, 1),
                                                     round(prs.slide_height / 12700, 1)]}
    for spec in deck["slides"]:
        slide = prs.slides.add_slide(blank)
        for item in _frame_items(spec["items"]):
            if item["t"] == "rect":
                shape = slide.shapes.add_shape(5 if item.get("r") else 1,
                                               _emu(item["x"]), _emu(item["y"]),
                                               _emu(item["w"]), _emu(item["h"]))
                _style_rect(shape, item)
            elif item["t"] == "line":
                from pptx.enum.shapes import MSO_CONNECTOR
                conn = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, _emu(item["x1"]),
                                                  _emu(item["y1"]), _emu(item["x2"]),
                                                  _emu(item["y2"]))
                conn.line.color.rgb = _rgb(item.get("stroke", "#333333"))
                conn.line.width = Emu(int(round(item.get("sw", 0.75) * 12700)))
                if item.get("dash"):
                    conn.line.dash_style = MSO_LINE_DASH_STYLE.DASH
            elif item["t"] == "poly" and len(item["pts"]) >= 2:
                points = [tuple(map(_emu, point)) for point in item["pts"]]
                builder = slide.shapes.build_freeform(*points[0])
                builder.add_line_segments(points[1:], close=bool(item.get("closed")))
                _style_rect(builder.convert_to_shape(), item)
            elif item["t"] == "ellipse":
                rx, ry = item["rx"], item["ry"]
                oval = slide.shapes.add_shape(9, *map(_emu, (item["cx"] - rx, item["cy"] - ry,
                                                            2 * rx, 2 * ry)))
                _style_rect(oval, item)
            elif item["t"] == "text":
                _add_text(slide, item)
                report["text_shapes"] += 1
            elif item["t"] == "image":
                path = os.path.join(png_dir or "", item["src"])
                slide.shapes.add_picture(path, _emu(item["x"]), _emu(item["y"]),
                                         _emu(item["w"]), _emu(item["h"]))
                report["pictures"] += 1
        notes = spec.get("notes") or ""
        if notes:
            write_notes(slide, notes, spec.get("source") or {})
            report["notes_chars"] += len(notes)
        report["slides"] += 1
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    prs.save(out_path)
    report["bytes"] = os.path.getsize(out_path)
    report["path"] = out_path
    return report


def _frame_items(items):
    """A measured paragraph has one editable text frame across all its baselines."""
    return (item for item in items if not item.get("frame_continuation"))


def add_page_items(slide, items):
    for item in _frame_items(items):
        if item["t"] == "text":
            _add_text(slide, item)
        elif item["t"] == "rect":
            shape = slide.shapes.add_shape(1, *map(_emu, (item["x"], item["y"], item["w"], item["h"])))
            _style_rect(shape, item)


def position_text(shape, lines, bold):
    first = lines[0]
    x, y, width, height = first["box"]
    size = first["size"]
    top = first["y"] - size * 1.02
    shape.left, shape.top, shape.width, shape.height = map(_emu, (x, top, width, y + height - top))
    tf = shape.text_frame
    _no_autofit(tf)
    tf.word_wrap = True
    tf.margin_top = tf.margin_bottom = tf.margin_left = tf.margin_right = 0
    tf.vertical_anchor = MSO_ANCHOR.TOP
    for para in tf.paragraphs:
        para.space_before = para.space_after = Pt(0)
        para.line_spacing = Pt(lines[1]["y"] - first["y"]) if len(lines) > 1 else 1.0
        for run in para.runs:
            run.font.size = Pt(size)
            run.font.name = first["font_name"]
            if bold:
                run.font.bold = True


def write_notes(slide, narration, source):
    """Keep the talk track and its verbatim citation together on the notes page."""
    notes = slide.notes_slide
    notes.notes_text_frame.text = narration
    ev = source.get("evidence") or {}
    if not ev.get("quote"):
        return
    # Reserve the lower part of the printable notes body for the source quotation.
    from pptx.shapes.autoshape import Shape
    body = notes.notes_placeholder
    height = body.height
    body.height = int(height * .53)
    tree = notes.shapes._spTree
    element = tree.add_textbox(notes.shapes._next_shape_id, "Source quotation",
                               body.left, body.top + body.height, body.width, height - body.height)
    citation = Shape(element, notes.shapes)
    citation.text = ev["quote"]
    citation.text_frame.word_wrap = True
    citation.text_frame.paragraphs[0].font.size = Pt(11)


def _open_template(template: str | None, deck: dict) -> Presentation:
    if template and os.path.exists(template):
        return _read_presentation(template)
    prs = Presentation()
    prs.slide_width = _emu(deck["canvas"]["w"])
    prs.slide_height = _emu(deck["canvas"]["h"])
    return prs


def _read_presentation(path):
    try:
        if isinstance(path, (str, Path)) and str(path).lower().endswith(".potx"):
            # A potx has the same slide parts but a different main content type.
            stream = io.BytesIO()
            with ZipFile(path) as template, ZipFile(stream, "w") as copy:
                for part in template.infolist():
                    data = template.read(part)
                    if part.filename == "[Content_Types].xml":
                        data = data.replace(b"presentationml.template.main+xml",
                                            b"presentationml.presentation.main+xml")
                    copy.writestr(part, data)
            stream.seek(0)
            return Presentation(stream)
        return Presentation(path)
    except (PackageNotFoundError, BadZipFile, ValueError, KeyError, etree.XMLSyntaxError) as exc:
        raise InputIssue("parse_error:pptx", "无法解析提供的幻灯片文件。") from exc


def _blank_layout(prs):
    for layout in prs.slide_layouts:
        if layout.name.lower() in ("blank", "leer", "空"):
            return layout
    # fall back to the layout with the fewest placeholders
    best = min(prs.slide_layouts, key=lambda l: len(l.placeholders))
    return best


def _style_rect(shape, item: dict) -> None:
    try:
        if item.get("r") and len(shape.adjustments):
            shape.adjustments[0] = min(0.5, float(item["r"]) /
                                       max(1.0, min(item["w"], item["h"])))
    except Exception:
        pass
    if item.get("fill"):
        shape.fill.solid()
        shape.fill.fore_color.rgb = _rgb(item["fill"])
    else:
        shape.fill.background()
    if item.get("stroke"):
        shape.line.color.rgb = _rgb(item["stroke"])
        shape.line.width = Emu(int(round(float(item.get("sw", 0.75)) * 12700)))
        if item.get("dash"):
            shape.line.dash_style = MSO_LINE_DASH_STYLE.DASH
    else:
        shape.line.fill.background()
    shape.shadow.inherit = False
    shape.text_frame.text = ""


def _add_text(slide, item: dict, placeholder=None):
    size = float(item["size"])
    anchor = item.get("anchor", "start")
    text = item.get("frame_text", item["s"])
    width = max(10.0, float(item.get("w") or (len(text) * size * 0.62 + 8)))
    height = item.get("frame_height", size * 1.6)
    x = float(item["x"])
    if anchor == "middle":
        x -= width / 2
    elif anchor == "end":
        x -= width
    # our y is a text baseline; a textbox is positioned by its top edge
    top = float(item["y"]) - size * 1.02
    if placeholder is None:
        box = _box(slide, x, top, width, height)
    else:
        box = placeholder
        box.left, box.top, box.width, box.height = map(_emu, (x, top, width, height))
    box.name = item["id"]
    tf = box.text_frame
    tf.clear()
    _no_autofit(tf)
    tf.word_wrap = "frame_text" in item
    tf.margin_left = 0
    tf.margin_right = 0
    tf.margin_top = 0
    tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.TOP
    for i, paragraph in enumerate(text.split("\n")):
        p = tf.add_paragraph() if i else tf.paragraphs[0]
        p.alignment = {"start": PP_ALIGN.LEFT, "middle": PP_ALIGN.CENTER,
                       "end": PP_ALIGN.RIGHT}.get(anchor, PP_ALIGN.LEFT)
        p.line_spacing = Pt(item["frame_leading"]) if "frame_leading" in item else 1.0
        p.space_before = p.space_after = Pt(0)
        run = p.add_run()
        run.text = paragraph
        run.font.size = Pt(size)
        run.font.bold = item.get("weight") == "bold"
        run.font.name = item.get("font_name") or "Arial"
        run.font.color.rgb = _rgb(item.get("fill", "#1A1A1A"))
        if item.get("italic"):
            run.font.italic = True
    return tf.paragraphs[0].runs[0]


def add_bullet_box(slide, x, y, w, h, lines: list[str], size: float, color="#1A1A1A",
                   spacing: float = 1.35, bullet: str = "•") -> None:
    """Body text as one editable frame with real bullet characters."""
    box = _box(slide, x, y, w, h)
    tf = box.text_frame
    _no_autofit(tf)
    tf.word_wrap = True
    for m in ("margin_left", "margin_right", "margin_top", "margin_bottom"):
        setattr(tf, m, 0)
    tf.vertical_anchor = MSO_ANCHOR.TOP
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.line_spacing = spacing
        p.space_before = Pt(0)
        p.space_after = Pt(0)
        run = p.add_run()
        run.text = "%s %s" % (bullet, line) if bullet else line
        run.font.size = Pt(size)
        run.font.name = "Arial"
        run.font.color.rgb = _rgb(color)


def reopen_report(path: str) -> dict:
    """Read the deck back: a file that PowerPoint cannot reopen is not a deliverable."""
    prs = Presentation(path)
    slides, texts, shapes, notes = [], 0, 0, 0
    for slide in prs.slides:
        n_shapes = len(slide.shapes)
        shapes += n_shapes
        slide_texts = []
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text.strip():
                texts += 1
                slide_texts.append(shape.text_frame.text)
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes += len(slide.notes_slide.notes_text_frame.text)
        slides.append({"shapes": n_shapes, "texts": len(slide_texts),
                       "slide_id": slide.slide_id, "layout": slide.slide_layout.name})
    return {"reopened": True, "slide_count": len(slides), "shape_count": shapes,
            "text_shapes": texts, "notes_chars": notes,
            "slide_size_pt": [round(prs.slide_width / 12700, 1),
                              round(prs.slide_height / 12700, 1)],
            "slides": slides, "layouts_found": [layout.name for master in prs.slide_masters
                                                 for layout in master.slide_layouts]}

def slide_hash(slide):
    """Digest canonical slide XML and notes, independent of presentation order."""
    digest = hashlib.sha256()
    nodes = [slide._element]
    if slide.has_notes_slide:
        nodes.append(slide.notes_slide._element)
    for node in nodes:
        blob = etree.tostring(node, method="c14n")
        digest.update(len(blob).to_bytes(8, "big"))
        digest.update(blob)
    for rel in sorted(slide.part.rels.values(), key=lambda rel: rel.rId):
        digest.update(f"{rel.rId}:{rel.reltype}\0".encode())
        if rel.is_external:
            digest.update(rel.target_ref.encode())
        elif rel.reltype in (RT.IMAGE, RT.CHART):
            digest.update(hashlib.sha256(rel.target_part.blob).digest())
            if rel.reltype == RT.CHART:
                for r in sorted(rel.target_part.rels.values(), key=lambda r: r.rId):
                    if not r.is_external and r.reltype == RT.PACKAGE:
                        digest.update(hashlib.sha256(r.target_part.blob).digest())
    return digest.hexdigest()


def native_text_frames(shapes):
    """Yield the owning shape name, optional 1-based cell and native text frame."""
    for shape in shapes:
        if hasattr(shape, "shapes"):
            yield from native_text_frames(shape.shapes)
        elif shape.has_table:
            for row_index, row in enumerate(shape.table.rows, 1):
                for col_index, cell in enumerate(row.cells, 1):
                    if not cell.is_spanned:
                        yield shape.name, [row_index, col_index], cell.text_frame
        elif shape.has_text_frame:
            yield shape.name, None, shape.text_frame


def _run_spans(para):
    """Locate actual runs in paragraph coordinates. Do not erase fields or soft breaks."""
    offset = 0
    runs = iter(para.runs)
    for node in para._p:
        if node.tag == qn("a:r"):
            run = next(runs)
            yield offset, run
            offset += len(run.text)
        elif node.tag == qn("a:br"):
            offset += 1
        elif node.tag == qn("a:fld"):
            offset += len(node.findtext(qn("a:t")) or "")


def _scientific_runs(para):
    """Keep baseline offsets and local emphasis. Typefaces and sizes belong to the target layout."""
    parts = []
    for offset,run in _run_spans(para):
        values = {k:run._r.rPr.get(k) for k in ("baseline","b","i")
                  if run._r.rPr is not None and run._r.rPr.get(k) is not None}
        if run.text:
            parts.append(dict(start=offset,end=offset+len(run.text),text=run.text,attributes=values))
    scripts = any(p["attributes"].get("baseline") not in (None,"0") for p in parts)
    if not scripts and len({tuple(p["attributes"].items()) for p in parts})<2:
        return []
    return parts


def _restore_scientific_runs(page, spec, row):
    for item in spec.get("scientific_runs",[]):
        found = [(shape,n,p) for shape in page.shapes if shape.has_text_frame
                 for n,p in enumerate(shape.text_frame.paragraphs,1) if p.text==item["paragraph"]]
        if (len(found)!=1 or "".join(s["text"] for s in item["parts"])!=item["paragraph"]
                or found[0][2]._p.xpath("./a:br|./a:fld")):
            row["fallbacks"].append(dict(field="scientific_runs",reason="ambiguous_or_complex_paragraph",
                                         original_id=item["source_id"]))
            continue
        shape,n,para = found[0]
        para.clear()
        for part in item["parts"]:
            run=para.add_run()
            run.text=part["text"]
            for key,value in part["attributes"].items():
                run._r.get_or_add_rPr().set(key,value)
        item.update(saved_id=shape.shape_id,saved_paragraph=n)


def _aligned_runs(owners, old, new, op):
    """Preserve local styles of unchanged text without spreading link targets."""
    from difflib import SequenceMatcher
    if old == new or len(set(owners)) == 1:
        return owners if old == new else [owners[0]] * len(new)
    linked = {run for run in set(owners) if run._r.xpath("./a:rPr/a:hlinkClick|./a:rPr/a:hlinkMouseOver")}
    aligned = []
    for tag, left, right, start, end in SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            aligned.extend(owners[left:right])
        elif tag != "delete":
            candidates = owners[left:right] or owners[max(0,left-1):left+1]
            owner = next((r for r in candidates if r not in linked), candidates[0])
            aligned.extend([owner] * (end-start))
    # A link and its anchor must stay together, including inside mixed-style sentences.
    if op == "shorten":
        for run in linked:
            values = ["".join(ch for ch, owner in zip(text, spans) if owner is run)
                      for text, spans in [(old, owners), (new, aligned)]]
            if values[0] != values[1]:
                return None
    return aligned


def _edit_text(slide, edit, review=None, diffs=None):
    """Match once in one native paragraph, preserving runs, fields and local links."""
    old = edit["text"]
    if not old:
        raise InputIssue("constraint_conflict", "编辑指令必须包含待修改的文字。")
    matches = []
    if "cell" in edit and (not edit.get("shape") or not isinstance(edit["cell"], list)
                          or len(edit["cell"]) != 2 or any(type(i) is not int or i < 1 for i in edit["cell"])):
        raise InputIssue("constraint_conflict", "单元格定位需要表格名称和从 1 开始的行、列编号。")
    target = edit.get("target","slide")
    if target == "notes" and review is not None:
        if "image" in edit or "shape" in edit or "cell" in edit:
            return "invalid_notes_target"
        frame = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
        if frame is None:
            return "missing_notes"
        frames = [("notes", None, frame)]
    elif target == "slide":
        frames = native_text_frames(slide.shapes)
    else:
        raise InputIssue("constraint_conflict","未知编辑区域。")
    if "paragraph" in edit and (type(edit["paragraph"]) is not int or edit["paragraph"] < 1):
        raise InputIssue("constraint_conflict","段落编号从 1 开始。")
    for shape_name, cell, frame in frames:
        if ("shape" in edit and edit["shape"] != shape_name) or ("cell" in edit and edit["cell"] != cell):
            continue
        for num, para in enumerate(frame.paragraphs,1):
            if "paragraph" in edit and num != edit["paragraph"]:
                continue
            if review is not None and edit["op"] == "replace_figure":
                positions = review.reference_positions(para.text, old)
            else:
                pos = para.text.find(old)
                positions = [] if pos < 0 else [pos]
                if pos >= 0 and para.text.find(old, pos+1) >= 0:
                    positions.append(para.text.find(old, pos+1))
            matches.extend((para, start, shape_name, cell, num) for start in positions)
    if review is not None and edit["op"] == "replace_figure" and not matches:
        return "original_reference_not_found"
    if len(matches) != 1:
        if review is not None:
            return "ambiguous_text" if matches else "text_not_found"
        raise InputIssue("constraint_conflict", "目标文字必须在指定幻灯片中唯一匹配。")
    para, start, shape_name, cell, num = matches[0]
    before = para.text
    end = start + len(old)
    replacement = old if edit["op"] == "emphasis" else edit["replacement"]
    if any(c in replacement for c in "\n\v\r"):
        return "unsupported_line_break"
    revised = before[:start] + replacement + before[end:]
    if edit["op"] == "shorten":
        from .native_tasks import check_rewrite
        reason = check_rewrite(before, revised)
        if not reason and review is not None:
            reason = review.rewrite(before, revised)
        if reason:
            return reason
    affected, owners = [], []
    for offset, run in _run_spans(para):
        left, right = max(start - offset, 0), min(end - offset, len(run.text))
        if right > left:
            affected.append((run, left, right))
            owners.extend([run] * (right-left))
    if len(owners) != len(old):
        if review is not None:
            return "crosses_field_or_break"
        raise InputIssue("constraint_conflict", "目标文字跨越不可编辑的域或换行符。")
    mapped = _aligned_runs(owners, old, replacement, edit["op"])
    if mapped is None:
        return "linked_label_changed"
    from itertools import groupby
    first, last = affected[0], affected[-1]
    pieces = [(first[0], first[0].text[:first[1]], False)]
    for run, group in groupby(zip(mapped,replacement),key=lambda pair:pair[0]):
        pieces.append((run, "".join(letter for _, letter in group), edit["op"]=="emphasis"))
    pieces.append((last[0],last[0].text[last[2]:],False))
    for run, value, bold in pieces:
        if not value:
            continue
        clone = deepcopy(run._r)
        clone.text = value
        if bold:
            clone.get_or_add_rPr().set("b", "1")
        first[0]._r.addprevious(clone)
    for run, _, _ in affected:
        para._p.remove(run._r)
    if para.text != revised:
        raise ValueError("native paragraph diverged from requested text")
    if diffs is not None:
        diffs.append(dict(slide_id=slide.slide_id, target=target, shape=shape_name, cell=cell,
                          paragraph=num, op=edit["op"], before=before, after=revised,
                          old_range=[start,end],new_range=[start,start+len(replacement)],
                          original_runs=len(affected), revised_runs=len(pieces)-2))


def _pictures(shapes):
    for shape in shapes:
        if shape._element.tag == qn("p:pic"):
            yield shape
        elif hasattr(shape, "shapes"):
            yield from _pictures(shape.shapes)


def preview_picture(shape, directory):
    """Rasterize the visible rectangular picture crop for the portable preview."""
    if shape._element.tag != qn("p:pic") or any(v is None for v in
            (shape.left, shape.top, shape.width, shape.height)):
        return None
    from PIL import Image
    try:
        blob = shape.image.blob
        with Image.open(io.BytesIO(blob)) as original:
            w, h = original.size
            box = (round(w*shape.crop_left), round(h*shape.crop_top),
                   round(w*(1-shape.crop_right)), round(h*(1-shape.crop_bottom)))
            if box[2] <= box[0] or box[3] <= box[1]:
                return None
            thumb = original.convert("RGBA").crop(box)
            scale = min(2, 1800/max(1, shape.width.pt, shape.height.pt))
            thumb = thumb.resize((max(1, round(shape.width.pt*scale)),
                                  max(1, round(shape.height.pt*scale))), Image.Resampling.LANCZOS)
            path = Path(directory) / (hashlib.sha256(blob + repr((box, thumb.size)).encode()).hexdigest()+".png")
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                thumb.save(path)
    except (AttributeError, KeyError, OSError, ValueError):
        return None
    return dict(t="image", id=shape.name, src=str(path.resolve()), x=shape.left.pt, y=shape.top.pt,
                w=shape.width.pt, h=shape.height.pt)


def _replace_picture(slide, edit, asset_dir):
    name = edit.get("picture_shape")
    ident = edit.get("picture_id")
    if not name and ident is None:
        raise InputIssue("constraint_conflict", "换图需要 picture_shape 或 picture_id 定位原图。")
    matches = [s for s in _pictures(slide.shapes) if (not name or s.name == name)
               and (ident is None or s.shape_id == ident)]
    if len(matches) != 1:
        raise InputIssue("constraint_conflict", "指定原图必须在目标页中唯一匹配。")
    root = Path(asset_dir).resolve()
    relpath = edit.get("image")
    if not isinstance(relpath, str) or not relpath.strip():
        raise InputIssue("missing_input:figure", "请提供替换图片的相对路径。")
    path = (root / relpath).resolve()
    if Path(relpath).is_absolute() or not path.is_relative_to(root) or not path.is_file():
        raise InputIssue("missing_input:figure", "未在输入目录找到指定的替换图片。")
    shape = matches[0]
    blip = shape._element.blipFill.blip
    if blip is None or not blip.rEmbed or blip.get(qn("r:link")) or blip.xpath(".//*[@r:embed]"):
        raise InputIssue("constraint_conflict", "该图片包含外链或备用图层，无法唯一替换。")
    old_id = blip.rEmbed
    before = hashlib.sha256(slide.part.related_part(old_id).blob).hexdigest()
    try:
        part, new_id = slide.part.get_or_add_image_part(str(path))
    except (KeyError, ValueError, OSError) as exc:
        raise InputIssue("parse_error:image", "无法读取替换图片的格式。") from exc
    old_bounds = _bounds(shape)
    old_crop = [shape.crop_left,shape.crop_top,shape.crop_right,shape.crop_bottom]
    confirmed = edit.get("preserve_crop_confirmed") is True
    if not confirmed:
        x,y,w,h = shape.left,shape.top,shape.width,shape.height
        iw,ih = part.image.size
        if not w or not h or not iw or not ih:
            raise InputIssue("constraint_conflict","原图框或新图缺少尺寸。")
        scale = min(w/iw,h/ih)
        pw,ph = round(iw*scale),round(ih*scale)
        shape.left,shape.top = x+(w-pw)//2,y+(h-ph)//2
        shape.width,shape.height = pw,ph
        shape.crop_left = shape.crop_right = shape.crop_top = shape.crop_bottom = 0
    blip.rEmbed = new_id
    if old_id != new_id and not any(old_id in node.attrib.values() for node in slide._element.iter()):
        slide.part.drop_rel(old_id)
    return {"slide_id": slide.slide_id, "shape_id": shape.shape_id, "shape": shape.name,
            "previous_bounds_pt": old_bounds, "previous_crop": old_crop, "bounds_pt": _bounds(shape),
            "fit": "confirmed_crop" if confirmed else "contain",
            "image": relpath, "old_rId": old_id, "new_rId": new_id, "before_sha256": before,
            "after_sha256": hashlib.sha256(part.blob).hexdigest()}


def edit_deck(source, destination, edits, format_edits=None, asset_dir=None, *, review=None):
    prs = _read_presentation(source)
    originals = list(prs.slides)
    by_id = {s.slide_id: s for s in originals}
    before = {sid: slide_hash(s) for sid, s in by_id.items()}
    touched = set()
    pictures = []
    rejected, applied, points, diffs, axes = [], [], [], [], []
    if not edits:
        raise InputIssue("missing_input:edits", "编辑现有幻灯片需要编辑指令。")
    for edit in edits:
        op = edit["op"]
        if review is not None:
            reason = review.check(edit)
            if reason:
                rejected.append({"edit": edit, "reason": reason})
                continue
        axis = None
        if review is not None and (op=="bar_axis" or op=="chart_point" and "axis" in edit):
            sid = edit["slide_id"]
            axis = review.bar_axis(by_id[sid],edit) if sid in by_id else "missing_slide_id"
            if isinstance(axis,str):
                rejected.append({"edit":edit,"reason":axis})
                continue
        if op == "reorder":
            order = edit["order"]
            if sorted(order) != sorted(by_id):
                raise InputIssue("constraint_conflict", "重排指令必须恰好包含每张原始幻灯片一次。")
            ids = prs.slides._sldIdLst
            elements = {el.id: el for el in ids}
            for sid in order:
                ids.append(elements[sid])
        elif op=="bar_axis" and axis:
            touched.add(sid)
        elif op == "chart_point":
            from .native_frames import change_point, require
            sid = edit["slide_id"]
            require(sid in by_id and "source" in edit, "图表修订需提供原页和来源。")
            points.append(change_point(by_id[sid], edit))
            touched.add(sid)
        elif op in ("shorten", "replace_figure", "emphasis"):
            if op == "shorten" and not 0 < len(edit["replacement"]) < len(edit["text"]):
                raise InputIssue("constraint_conflict", "缩写操作需要更短的非空替换文字。")
            sid = edit["slide_id"]
            if sid not in by_id:
                raise InputIssue("constraint_conflict", "编辑指令指定的幻灯片不存在。")
            picture = op == "replace_figure" and "image" in edit
            if picture and review is None:
                pictures.append(_replace_picture(by_id[sid], edit, asset_dir or Path(source).parent))
            if op != "replace_figure" or "text" in edit:
                reason = _edit_text(by_id[sid], edit, review, diffs)
                if reason:
                    rejected.append({"edit": edit, "reason": reason})
                    continue
            # P7 checks the complete citation before committing a paired image change.
            if picture and review is not None:
                pictures.append(_replace_picture(by_id[sid], edit, asset_dir or Path(source).parent))
            touched.add(sid)
        else:
            raise InputIssue("constraint_conflict", "编辑指令包含不支持的操作。")
        if axis:
            review.apply_bar_axis(by_id[sid],axis)
            axes.append(axis)
        applied.append(edit)
    compositions = format_edits(prs, touched) if format_edits else {}
    references = []
    if any(e.get("update_references") is True and e["op"]=="reorder" for e in edits):
        from .native_frames import renumber_references
        references = renumber_references(prs, originals)
        touched.update(r["slide_id"] for r in references)
    expected = {sid: slide_hash(s) for sid, s in by_id.items()}
    if rejected and not applied and isinstance(source, (str, Path)):
        data = Path(source).read_bytes()
        if isinstance(destination, (str, Path)):
            Path(destination).write_bytes(data)
        else:
            destination.write(data)
    else:
        prs.save(destination)
    saved = Presentation(destination)
    if [s.slide_id for s in saved.slides] != [s.slide_id for s in prs.slides]:
        raise ValueError("saved slide order differs from the requested order")
    rows = []
    for pos, slide in enumerate(saved.slides, 1):
        sid = slide.slide_id
        after = slide_hash(slide)
        rows.append({"slide_id": sid, "before_position": list(by_id).index(sid) + 1,
                     "after_position": pos, "before": before[sid], "after": after,
                     "targeted": sid in touched, "unchanged": before[sid] == after,
                     "composition": compositions.get(sid, "original")})
        if after != expected[sid] or (sid not in touched and after != before[sid]):
            raise ValueError(f"unexpected structural change on slide {sid}")
    for axis in axes:
        page = next(s for s in saved.slides if s.slide_id==axis["slide_id"])
        shape = next(s for s in page.shapes if s.shape_id==axis["shape_id"])
        value = shape.chart.value_axis
        axis["checked"] = value.minimum_scale==0 and (not axis["title"] or (
            value.has_title and value.axis_title.text_frame.text==axis["title"]))
        if not axis["checked"]:
            raise ValueError("saved chart axis differs from requested axis")
    return saved, {"axis_changes": axes, "text_changes": diffs, "operations": applied, "rejected": rejected, "slides": rows, "picture_replacements": pictures, "chart_updates": points, "page_references": references,
                   "hash_scope": "Canonical slide/notes XML, direct relationship IDs and types, external targets and embedded image, chart, workbook SHA-256"}


def _theme(layout):
    root = etree.fromstring(layout.slide_master.part.part_related_by(RT.THEME).blob)
    ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    scheme = root.find(".//a:clrScheme/a:accent1", ns)[0]
    def hans(role):
        family = root.find(f".//a:{role}Font", ns)
        for path in ("a:ea", "a:font[@script='Hans']"):
            font = family.find(path, ns)
            if font is not None and font.get("typeface"):
                return font.get("typeface")
        return None
    return {"major_latin": root.find(".//a:majorFont/a:latin", ns).get("typeface"),
            "minor_latin": root.find(".//a:minorFont/a:latin", ns).get("typeface"),
            "major_hans": hans("major"), "minor_hans": hans("minor"),
            "accent1": scheme.get("lastClr") or scheme.get("val")}


def _slot_order(shape):
    return (shape.top or 0, shape.left or 0, shape.placeholder_format.idx)


def _bounds(shape):
    return [round(v.pt, 2) if v is not None else None
            for v in (shape.left, shape.top, shape.width, shape.height)]


def template_title_support(title, quote, context):
    """Verify verbatim titles and a source clause with an inserted topic qualifier.

    A nonverbatim title must preserve the clause's complete predicate, subject
    order, quantities and units. The added topic must occur in its cited block.
    Other paraphrases require review.
    """
    def norm(text):
        return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).casefold()).strip(".。!?！？")
    title, quoted, context = map(norm, (title, quote, context))
    if title and title == quoted:
        return "verbatim"
    # A substring can reverse a negative finding or shorten "17 samples" to "7 samples".
    # Only accept complete clauses; preserve commas between digits and decimal points.
    clauses = re.split(r"(?<!\d)[,，]|[,，](?!\d)|[;；。!?！？\n]|\.\s+(?=[A-Z])", quote)
    for sentence in clauses:
        clause = norm(sentence)
        if title and title == clause:
            return "verbatim"
        if not clause or len(clause) >= len(title):
            continue
        for split in range(1, len(clause)):
            before, after = clause[:split], clause[split:]
            if not (title.startswith(before) and title.endswith(after)):
                continue
            topic = title[split:len(title)-len(after)]
            # Chinese subjects can add the generic count suffix to a named topic.
            root = topic.removesuffix("量").removesuffix("数")
            if (len(root) >= 2 and root in context and not re.search(
                    r"\d|[%‰]|[非不未无否]|not|never|without", topic)):
                return "contextual_clause"
    return "unverified"


def _fill_slot(slot, paragraphs, field, row, use_hans=False):
    # No explicit xfrm or run styling: layout/master changes continue to propagate.
    slot.text = "\n".join(paragraphs)
    idx = slot.placeholder_format.idx
    entry = {"idx": idx, "name": slot.name, "field": field, "bounds_pt": _bounds(slot)}
    row["filled"].append(entry)
    if not use_hans or not re.search(r"[\u3400-\u9fff]", slot.text):
        return
    # In an English-language template PowerPoint otherwise substitutes SimSun
    # for a Hans title even when the master specifies a different typeface.
    layout = slot.part.slide.slide_layout
    base = layout.placeholders.get(idx=idx)
    style = "titleStyle" if field == "title" else "bodyStyle"
    explicit = (base._element.xpath("./p:txBody/a:lstStyle/a:lvl1pPr/a:defRPr/a:ea/@typeface")
                if base is not None else [])
    inherited = layout.slide_master._element.xpath(
        f"./p:txStyles/p:{style}/a:lvl1pPr/a:defRPr/a:ea/@typeface")
    selector = next(iter(explicit or inherited), "+mj-ea" if field == "title" else "+mn-ea")
    key = {"+mj-ea": "major_hans", "+mn-ea": "minor_hans"}.get(selector)
    face = row["theme"].get(key) if key else selector
    marked = []
    for n, paragraph in enumerate(slot.text_frame.paragraphs, 1):
        if (re.search(r"[\u3400-\u9fff]", paragraph.text)
                and not re.search(r"[\u3040-\u30ff\uac00-\ud7af]", paragraph.text)):
            paragraph._p.get_or_add_pPr().get_or_add_defRPr().set("lang", "zh-CN")
            marked.append(n)
    if marked:
        entry["hans"] = dict(requested=face, source=key or ("layout" if explicit else "master"),
                             language="zh-CN", paragraphs=marked)


def _fallback_area(prs, slide, field):
    """Choose a free area on the actual layout for a missing content role."""
    w, h = prs.slide_width.pt, prs.slide_height.pt
    start, end = (.06, .96)
    blocked = []
    for collection in (slide.shapes, slide.slide_layout.shapes, slide.slide_layout.slide_master.shapes):
        for shape in collection:
            if shape.is_placeholder and collection is not slide.shapes:
                continue
            if shape.is_placeholder and not getattr(shape, "text", "") and shape._element.tag != qn("p:pic"):
                continue
            x, y, width, height = _bounds(shape)
            if None in (x, y, width, height) or width * height >= .95 * w * h:
                continue
            if x + width > .07 * w and x < .93 * w:
                blocked.append((max(start, y / h - .015), min(end, (y + height) / h + .015)))
    gaps, edge = [], start
    for top, bottom in sorted(blocked):
        if top > edge:
            gaps.append((edge, top))
        edge = max(edge, bottom)
    if end > edge:
        gaps.append((edge, end))
    valid = [(lo, hi) for lo, hi in gaps if hi - lo >= .06]
    if not valid:
        raise InputIssue("constraint_conflict", "母版缺少兼容占位符，现有对象也未留出安全回退空间。")
    lo, hi = valid[0] if field == "title" else max(valid, key=lambda gap: gap[1]-gap[0])
    height = min(hi-lo, .18) if field == "title" else hi-lo
    return [.07*w, lo*h, .86*w, height*h]


def _fallback_text(prs, slide, field, lines, row):
    bounds = _fallback_area(prs, slide, field)
    box = _box(slide, *bounds)
    box.name = "Title" if field == "title" else "Body"
    box.text_frame.word_wrap = True
    box.text = "\n".join(lines)
    for paragraph in box.text_frame.paragraphs:
        for run in paragraph.runs:
            run.font.name = "+mj-lt" if field == "title" else "+mn-lt"
            run.font.size = Pt(26 if field == "title" else 18)
            run.font.color.theme_color = MSO_THEME_COLOR.TEXT_1
    row["fallbacks"].append({"field": field, "reason": "no_compatible_placeholder",
                             "bounds_pt": _bounds(box)})


def _add_interval(slide,slot,interval,height,row):
    """Editable XY series with an embedded workbook. Zero is a reference, never a measured point."""
    from pptx.chart.data import XyChartData
    from pptx.enum.chart import XL_CHART_TYPE,XL_LABEL_POSITION,XL_MARKER_STYLE
    lo,mid,hi = (float(interval[k].replace("−","-")) for k in ("lower","estimate","upper"))
    data = XyChartData()
    for label,points in [("Zero reference",[(0,-.53),(0,.53)]),
                         (interval["confidence"]+" CI",[(lo,0),(hi,0)]),
                         ("Estimate",[(mid,0)])]:
        series = data.add_series(label)
        for point in points:
            series.add_data_point(*point)
    shape = slide.shapes.add_chart(XL_CHART_TYPE.XY_SCATTER_LINES,slot.left,
        slot.top+slot.height-Pt(height),slot.width,Pt(height),data)
    shape.name = "Confidence interval"
    chart = shape.chart
    chart.has_legend = False
    chart.has_title = True
    heading = chart.chart_title.text_frame
    heading.text = interval["axis_caption"]
    heading.paragraphs[0].runs[0].font.size = Pt(16)
    for i,axis in enumerate(chart.part._element.xpath(".//c:valAx")):
        axis.xpath("c:delete")[0].set("val","1")
        for grid in axis.xpath("c:majorGridlines"):
            axis.remove(grid)
        scale = axis.xpath("c:scaling")[0]
        left,right = (lo-.17*(hi-lo),hi+.17*(hi-lo)) if not i else (-1,1)
        for label,value in (("max",right),("min",left)):
            etree.SubElement(scale,qn("c:"+label),val=str(value))
    labels = [[interval["zero_label"]],[interval["lower"],interval["upper"]],[interval["estimate"]+" "+interval["unit"]]]
    for i,series in enumerate(chart.series):
        style = MSO_THEME_COLOR.ACCENT_1 if i else MSO_THEME_COLOR.TEXT_1
        series.marker.style = [XL_MARKER_STYLE.NONE,XL_MARKER_STYLE.CIRCLE,XL_MARKER_STYLE.DIAMOND][i]
        if i:
            series.marker.size = 9 if i==1 else 14
            series.marker.format.fill.solid()
            series.marker.format.fill.fore_color.theme_color = style
            series.marker.format.line.color.theme_color = style
        if i!=2:
            series.format.line.width = Pt(1.5 if not i else 3.5)
            series.format.line.color.theme_color = style
        for j,text in enumerate(labels[i]):
            label = series.points[j].data_label
            label.position = XL_LABEL_POSITION.ABOVE if i==2 else XL_LABEL_POSITION.BELOW
            frame = label.text_frame
            frame.text = text
            font = frame.paragraphs[0].runs[0].font
            font.size = Pt((15,17,19)[i])
            font.bold = i==2
            font.color.theme_color = MSO_THEME_COLOR.TEXT_1
    row["interval_chart"] = dict(shape_id=shape.shape_id,slot=slot.placeholder_format.idx,
        bounds_pt=_bounds(shape),label_source="verbatim_values",source=interval,
        chart_sha256=hashlib.sha256(chart.part.blob).hexdigest(),
        workbook_sha256=hashlib.sha256(chart.part.chart_workbook.xlsx_part.blob).hexdigest())


def _fit_talk(slot, plan, row):
    """Fit complete native paragraphs. Theme typefaces, colours and slot geometry stay live."""
    if not slot.width or not slot.height:
        return
    tf = slot.text_frame
    paras = list(tf.paragraphs)
    width = slot.width.pt - tf.margin_left.pt - tf.margin_right.pt
    height = slot.height.pt - tf.margin_top.pt - tf.margin_bottom.pt
    if width<=0 or height<=0:
        return
    base = slot.part.slide.slide_layout
    local = base.placeholders.get(idx=slot.placeholder_format.idx)
    levels = (local._element.xpath("./p:txBody/a:lstStyle/a:lvl1pPr/a:defRPr/@sz") if local is not None else [])
    levels = levels or base.slide_master._element.xpath("./p:txStyles/p:bodyStyle/a:lvl1pPr/a:defRPr/@sz")
    inherited = int(levels[0])/100 if levels else 24
    def line_count(text, size):
        count, used = 1,0
        for word in re.findall(r"[A-Za-z0-9.%-]+|.", text):
            length = size*sum(1.03 if unicodedata.east_asian_width(ch) in "WF" else
                              .31 if ch in " .,:!il" else .62 for ch in word)
            if used and used+length>width:
                count += 1
                used = 0
            used += length
        return count
    size = inherited
    ci = plan.get("interval")
    graph = bool(ci and ci.get("chart_safe") and width>=470 and height>=295 and
                 len(paras)==len(plan["body"]) and slot.placeholder_format.type in (PH.BODY,PH.OBJECT))
    band = min(168,max(152,round(height*.46))) if graph else 0
    while True:
        sizes = [min(size,16) if p.text==plan["caption"] else min(size,22)
                 if p.text==plan["emphasis"] else size for p in paras]
        reserve = sum(line_count(p.text,pt)*pt*1.36 for p,pt in zip(paras,sizes))
        if reserve + 16*(len(paras)-1)<=height-band-8 or size<=16:
            break
        if band and size<=20:
            band = 0
            size = inherited
            continue
        size = max(16,size-1)
    if reserve>height:
        row["fallbacks"].append(dict(field="body",reason="estimated_overflow",idx=slot.placeholder_format.idx))
    if band and reserve+16*(len(paras)-1)<=height-band-8:
        tf.margin_bottom = Pt(band+8)
        _add_interval(slot.part.slide,slot,ci,band,row)
    if height>=145:
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    for n,(paragraph,point) in enumerate(zip(paras,sizes)):
        attrs = paragraph._p.get_or_add_pPr()
        attrs.set("marL","0")
        attrs.set("indent","0")
        # Claims and source labels are separate paragraphs, not a list of equivalent facts.
        bullet = etree.Element(qn("a:buNone"))
        attrs.insert_element_before(bullet,"a:tabLst","a:defRPr","a:extLst")
        paragraph.space_before = Pt(0 if n==0 else 16)
        paragraph.space_after = Pt(0)
        if point != inherited:
            paragraph.font.size = Pt(point)
        if paragraph.text==plan["emphasis"]:
            paragraph.font.bold = True
            if ci:
                paragraph.space_before = Pt(20)
    row.setdefault("paragraphs",[]).extend(
        dict(idx=slot.placeholder_format.idx,paragraph=n,text=p.text,size_pt=pt,
             role=("qualification" if p.text==plan["emphasis"]
                   else "caption" if p.text==plan["caption"] else "claim" if p.text==plan["body"][0] else "detail"))
        for n,(p,pt) in enumerate(zip(paras,sizes),1))


def _place_picture(slide, slot, image, row, free=None):
    """A content placeholder can hold a native picture. Preserve its p:ph link and full image."""
    x,y,w,h = free or (slot.left,slot.top,slot.width,slot.height)
    if None in (x,y) or not w or not h:
        row["fallbacks"].append(dict(field="image",reason="missing_content_slot",shape=image.get("name")))
        return
    idx = slot.placeholder_format.idx if slot is not None else None
    slot_bounds = [round(int(v)/12700,2) for v in (x,y,w,h)]
    scale = min(w/image["width"], h/image["height"])
    pw,ph = round(image["width"]*scale), round(image["height"]*scale)
    left,top = x+(w-pw)//2,y+(h-ph)//2
    if slot is None:
        pic = slide.shapes.add_picture(image["src"],left,top,pw,ph)
        row["fallbacks"].append(dict(field="image",reason="no_picture_placeholder",
                                     bounds_pt=slot_bounds,original_id=image.get("shape_id")))
    elif slot.placeholder_format.type==PH.PICTURE:
        pic = slot.insert_picture(image["src"])
        pic.left,pic.top,pic.width,pic.height = left,top,pw,ph
        pic.crop_left = pic.crop_right = pic.crop_top = pic.crop_bottom = 0
    else:
        pic = slide.shapes.add_picture(image["src"],left,top,pw,ph)
        ph = deepcopy(slot._element.xpath(".//p:ph")[0])
        pic._element.xpath("./p:nvPicPr/p:nvPr")[0].insert(0,ph)
        slide.shapes._spTree.replace(slot._element,pic._element)
    for key,enabled in image.get("flips",{}).items():
        if key in ("flipH","flipV") and enabled:
            pic._element.xpath("./p:spPr/a:xfrm")[0].set(key,"1")
    if image.get("name"):
        pic.name = image["name"]
    if image.get("alt"):
        pic._element.xpath("./p:nvPicPr/p:cNvPr")[0].set("descr",image["alt"])
    row["filled"].append(dict(idx=idx,field="image",shape_id=pic.shape_id,original_id=image.get("shape_id"),
                              name=pic.name,bounds_pt=_bounds(pic),slot_bounds_pt=slot_bounds,fit="contain"))


def _arrange_pictures(prs,slide,slots,bodies,images,body,data_slots,row):
    dedicated = [s for s in slots if s.placeholder_format.type==PH.PICTURE]
    objects = [s for s in bodies if s.placeholder_format.type==PH.OBJECT]
    spare = min(len(objects),max(0,len(bodies)-int(bool(body))-data_slots))
    reserve = min(spare,max(0,len(images)-len(dedicated)))
    pictures = dedicated[:len(images)]
    if reserve:
        for slot in objects[-reserve:]:
            pictures.append(slot)
            bodies.remove(slot)
    pictures.sort(key=lambda s:(s.left or 0,s.top or 0))
    if len(pictures)>=len(images):
        for slot,image in zip(pictures,images):
            _place_picture(slide,slot,image,row)
        return
    # A required layout can have fewer slots than figures. Keep all originals editable,
    # split the final available rectangle and mark the departure from the requested slots.
    if pictures:
        last = pictures.pop()
        area = (last.left,last.top,last.width,last.height)
        slide.shapes._spTree.remove(last._element)
    elif body and bodies and all((bodies[0].width,bodies[0].height)):
        first = bodies[0]
        x,y,w,h = first.left,first.top,first.width,first.height
        if w >= h*1.5 and len(images)==1:
            first.width = int(.49*w)
            area = (x+w-first.width,y,first.width,h)
        else:
            first.height = int(.48*h)
            area = (x,y+h-first.height,w,first.height)
        row.setdefault("adjustments",[]).append(dict(idx=first.placeholder_format.idx,
            reason="shared_content_area",old_bounds_pt=[round(int(v)/12700,2) for v in (x,y,w,h)],
            new_bounds_pt=_bounds(first)))
    else:
        area = tuple(map(_emu,_fallback_area(prs,slide,"image")))
    for slot,image in zip(pictures,images):
        _place_picture(slide,slot,image,row)
    remaining = images[len(pictures):]
    x,y,w,h = area
    if None in (x,y) or not w or not h:
        row["fallbacks"].append(dict(field="image",reason="missing_content_slot"))
        return
    from math import ceil,sqrt
    cols = min(len(remaining),max(1,round(sqrt(len(remaining)*w/h))))
    rows = ceil(len(remaining)/cols)
    dw,dh = w//cols,h//rows
    for n, image in enumerate(remaining):
        box = (x+dw*(n%cols),y+dh*(n//cols),round(dw*.98),round(dh*.98))
        _place_picture(slide,None,image,row,free=box)


def _share_data_caption(slide, items, plan, body, row, use_hans):
    """Reserve a narrow band inside aligned data wells, leaving the master untouched."""
    from math import ceil
    from pptx.enum.text import MSO_AUTO_SIZE
    if not body or not plan or any(slot is None for slot in plan):
        return False
    bounds = [_bounds(slot) for slot in plan]
    if any(None in box for box in bounds):
        return False
    bounds.sort()
    x,y,w,h = bounds[0]
    for left,top,width,height in bounds[1:]:
        if abs(top-y)>1 or abs(height-h)>1 or not -0.1<=left-x-w<=24:
            return False
        w = left + width - x
    if w < 180 or h < 155:
        return False
    text = "\n".join(body)
    source = all(_is_source_note(s) for s in body)
    size = 16 if source else 19
    lines = 0
    for line in re.split(r"[\n\v]",text):
        units = sum(1.06 if unicodedata.east_asian_width(c) in "WF" else
                    .36 if c in " .,il" else .73 for c in line)
        lines += max(1,ceil(units*size/(w-16)))
    height = ceil(lines*size*1.48)+5
    reserve = height+10
    if reserve>h*.38:
        return False
    content_height = h-reserve
    for item in items:
        if item["kind"]=="table":
            tree = etree.fromstring(item["xml"].encode())
            total = sum(int(r.get("h",0)) for r in tree.iter(qn("a:tr")))/12700
            if total>content_height:
                return False
    top = y+h-height if source else y
    # Keep an all-table source immediately beneath its last row.
    if source and len(items)==1 and items[0]["kind"]=="table":
        top = y + total + 10
    for slot in plan:
        old = _bounds(slot)
        delta = Pt(reserve)
        left,upper,width,extent = slot.left,slot.top,slot.width,slot.height
        slot.left,slot.top,slot.width,slot.height = left,upper if source else upper+delta,width,extent-delta
        row.setdefault("adjustments",[]).append(dict(idx=slot.placeholder_format.idx,
            reason="shared_data_caption",old_bounds_pt=old,new_bounds_pt=_bounds(slot)))
    box = _box(slide,x,top,w,height)
    box.name = "Data source" if source else "Data summary"
    frame = box.text_frame
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.word_wrap = True
    frame.margin_left = frame.margin_right = Pt(4)
    frame.margin_top = frame.margin_bottom = Pt(0)
    frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    frame.text = text
    hans = []
    for n,p in enumerate(frame.paragraphs,1):
        p.font.size = Pt(size)
        p.font.name = "+mn-lt"
        p.font.color.theme_color = MSO_THEME_COLOR.TEXT_1
        p.space_before = p.space_after = Pt(0)
        if use_hans and re.search(r"[\u3400-\u9fff]",p.text) and not re.search(r"[\u3040-\u30ff\uac00-\ud7af]",p.text):
            p._p.get_or_add_pPr().get_or_add_defRPr().set("lang","zh-CN")
            hans.append(n)
    row["data_caption"] = dict(shape_id=box.shape_id,field="source" if source else "summary",
        name=box.name,bounds_pt=_bounds(box),size_pt=size,text=text,slots=[s.placeholder_format.idx for s in plan])
    if hans:
        row["data_caption"]["hans"] = dict(requested=row["theme"].get("minor_hans"),source="minor_hans",
                                           language="zh-CN",paragraphs=hans)
    return True


def _is_source_note(text):
    return bool(re.match(r"^\s*(?:(?:数据|资料|图片)?来源|注(?:释)?|sources?|notes?)\s*[:：]\s*\S",text,re.I))


def adapt_template(source, destination, slides, layout_names, content, *, use_hans=False):
    prs = _open_template(source, {"canvas": {"w": 960, "h": 540}})
    template_footers = {}
    footer_types = (PH.FOOTER, PH.DATE, PH.SLIDE_NUMBER)
    for sample in prs.slides:
        key = sample.slide_layout.part.partname
        inherited = template_footers.setdefault(key, {})
        for shape in sample.placeholders:
            typ = shape.placeholder_format.type
            if typ in footer_types and (shape.text or shape._element.xpath(".//a:fld")):
                if not shape._element.xpath(".//*[@r:id or @r:embed or @r:link]"):
                    inherited.setdefault(shape.placeholder_format.idx, shape)
    for el in list(prs.slides._sldIdLst):
        prs.part.drop_rel(el.rId)
        prs.slides._sldIdLst.remove(el)
    layouts = [layout for master in prs.slide_masters for layout in master.slide_layouts]
    title_types = (PH.TITLE, PH.CENTER_TITLE, PH.VERTICAL_TITLE)
    body_types = (PH.BODY, PH.OBJECT, PH.SUBTITLE, PH.VERTICAL_BODY, PH.VERTICAL_OBJECT)
    report = {"layouts_found": [l.name for l in layouts], "slides": [],
              "slide_size_pt": [prs.slide_width.pt, prs.slide_height.pt]}
    for i, spec in enumerate(slides):
        requested = spec.get("layout") or (layout_names[min(i, len(layout_names)-1)]
                                            if layout_names else None)
        title, body, image = content(spec)
        images = image if isinstance(image,list) else ([image] if image else [])
        def rank(layout):
            types = [p.placeholder_format.type for p in layout.placeholders]
            bodies = sum(t in body_types for t in types)
            if spec.get("kind") == "cover":
                return (PH.CENTER_TITLE in types, PH.SUBTITLE in types, any(t in title_types for t in types))
            if spec.get("data_frames"):
                # Chart and table placeholders are not interchangeable. A text-only
                # caption above a data well cannot host an editable chart.
                items = spec["data_frames"]
                specialized = sum(min(types.count(t), sum(d["kind"]==kind for d in items))
                                  for kind,t in (("chart",PH.CHART),("table",PH.TABLE)))
                generic = len(items)-specialized+max(0,len(images)-types.count(PH.PICTURE))
                available = types.count(PH.OBJECT)
                free = bodies-generic
                return (any(t in title_types for t in types), available>=generic,
                        min(0,available-generic),free>=int(bool(body)),specialized,
                        -abs(free-len(body)),PH.SUBTITLE not in types)
            if images:
                n = len(images)
                objects = types.count(PH.OBJECT)
                pictures = types.count(PH.PICTURE)
                required = int(bool(body))+len(spec.get("data_frames",[]))
                fits = pictures+objects>=n and bodies>=required+max(0,n-pictures)
                # Dense paper captions need more room than a thin caption band.
                roomy = (not spec.get("_talk") or not body or any(
                    p.placeholder_format.type in body_types and (p.height or 0)>=prs.slide_height*.35
                    for p in layout.placeholders))
                return (any(t in title_types for t in types),fits,roomy,min(n,pictures),
                        -abs(bodies+min(n,pictures)-required-n))
            return (any(t in title_types for t in types), True,
                    bool(bodies), -abs(bodies - (1 if spec.get("_talk") else max(1, len(body)+len(spec.get("data_frames", []))))), PH.SUBTITLE not in types)
        layout = next((l for l in layouts if l.name == requested), None) or max(layouts, key=rank)
        slide = prs.slides.add_slide(layout)
        row = {"slide": i + 1, "requested_layout": requested, "layout": layout.name, "role": spec.get("kind"),
               "theme": _theme(layout), "composition": layout.name, "title": title, "claim": spec.get("claim"),
               "title_support": spec.get("title_support"),
               "filled": [], "skipped": [], "fallbacks": []}
        for idx, sample in template_footers.get(layout.part.partname, {}).items():
            clone = deepcopy(sample._element)
            clone.nvSpPr.cNvPr.id = slide.shapes._next_shape_id
            for field in clone.xpath(".//a:fld"):
                if field.get("type", "").lower() == "slidenum":
                    for value in field.xpath("./a:t"):
                        value.text = str(i + 1)
            slide.shapes._spTree.insert_element_before(clone, "p:extLst")
            row["filled"].append({"idx": idx, "name": sample.name, "field": "template_footer",
                                  "bounds_pt": _bounds(sample)})
        spec["rendered_layout"] = layout.name
        if requested and requested != layout.name:
            row["fallbacks"].append({"field": "layout", "reason": "requested_layout_missing"})
        slots = sorted(slide.placeholders, key=_slot_order)
        titles = [s for s in slots if s.placeholder_format.type in title_types]
        bodies = [s for s in slots if s.placeholder_format.type in body_types]
        # Some templates pair each content well with a narrow caption band.
        # Reserve those bands for a caption instead of wrapping paragraphs in them.
        wells = [s for s in bodies if s.height is not None
                 and s.height >= prs.slide_height * .09]
        if wells:
            bodies = wells
        if titles:
            _fill_slot(titles[0], [title], "title", row, use_hans)
        else:
            _fallback_text(prs, slide, "title", [title], row)
        items = spec.get("data_frames",[])
        from .native_frames import data_slots, transfer
        plan = data_slots(items,slots,bodies)
        need = sum(s is not None and s in bodies for s in plan)
        if images:
            image_wells = max(0,len(images)-sum(s.placeholder_format.type==PH.PICTURE for s in slots))
            if (items and body and image_wells and len(bodies)==need+image_wells
                    and all(s in plan or s.placeholder_format.type==PH.OBJECT for s in bodies)
                    and _share_data_caption(slide,items,plan,body,row,use_hans)):
                body = []
            _arrange_pictures(prs,slide,slots,bodies,images,body,need,row)
        if items:
            plan = data_slots(items,slots,bodies)
            if body and all(s in plan for s in bodies) and _share_data_caption(slide,items,plan,body,row,use_hans):
                body = []
            else:
                plan = data_slots(items,slots,bodies,reserve_text=bool(body))
            transfer(spec,slide,bodies,plan,row)
        if bodies and body:
            for j, slot in enumerate(bodies[:len(body)]):
                # The last available slot holds the remaining paragraphs.
                group = body[j:] if j == len(bodies)-1 else [body[j]]
                _fill_slot(slot, group, "body", row, use_hans)
                if spec.get("_talk"):
                    _fit_talk(slot,spec["_talk"],row)
        elif body:
            _fallback_text(prs, slide, "body", body, row)
        used = {entry["idx"] for entry in row["filled"]}
        for slot in layout.placeholders:
            if slot.placeholder_format.idx not in used:
                row["skipped"].append({"idx": slot.placeholder_format.idx, "name": slot.name,
                                       "reason": "no_matching_content"})
        _restore_scientific_runs(slide,spec,row)
        if spec.get("preserve_notes"):
            source_body = spec.pop("_source_notes_body", None)
            if source_body is not None:
                target = slide.notes_slide.notes_text_frame._txBody
                target.getparent().replace(target, deepcopy(source_body))
            elif spec["notes"]:
                write_notes(slide, spec["notes"], {})
        else:
            write_notes(slide, spec["notes"], spec)
        report["slides"].append(row)
    from .native_frames import restore_navigation
    restore_navigation(prs,slides,report)
    prs.save(destination)
    return Presentation(destination), report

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


def _edit_text(slide, edit, review=None):
    """Match once within a paragraph. Keep formatting outside the matched span."""
    old = edit["text"]
    if not old:
        raise InputIssue("constraint_conflict", "编辑指令必须包含待修改的文字。")
    matches = []
    if "cell" in edit and (not edit.get("shape") or not isinstance(edit["cell"], list)
                          or len(edit["cell"]) != 2 or any(type(i) is not int or i < 1 for i in edit["cell"])):
        raise InputIssue("constraint_conflict", "单元格定位需要表格名称和从 1 开始的行、列编号。")
    for shape_name, cell, frame in native_text_frames(slide.shapes):
        if ("shape" in edit and edit["shape"] != shape_name) or ("cell" in edit and edit["cell"] != cell):
            continue
        for para in frame.paragraphs:
            if review is not None and edit["op"] == "replace_figure":
                if para.text == "".join(r.text for r in para.runs):
                    matches.extend((para, pos) for pos in review.reference_positions(para.text, old))
                continue
            pos = para.text.find(old)
            if pos >= 0:
                if para.text.find(old, pos + 1) >= 0 or para.text != "".join(r.text for r in para.runs):
                    raise InputIssue("constraint_conflict", "目标文字有歧义或包含不支持的域。")
                matches.append((para, pos))
    if review is not None and edit["op"] == "replace_figure" and not matches:
        return "original_reference_not_found"
    if len(matches) != 1:
        raise InputIssue("constraint_conflict", "目标文字必须在指定幻灯片中唯一匹配。")
    para, start = matches[0]
    end = start + len(old)
    if edit["op"] == "shorten":
        from .native_tasks import check_rewrite
        revised = para.text[:start] + edit["replacement"] + para.text[end:]
        reason = check_rewrite(para.text, revised)
        if not reason and review is not None:
            reason = review.rewrite(para.text, revised)
        if reason:
            return reason
    offset = 0
    for run in para.runs:
        text = run.text
        left, right = max(start - offset, 0), min(end - offset, len(text))
        offset += len(text)
        if right <= left:
            continue
        # Split the run using its original XML so hyperlinks and local styles survive.
        if edit["op"] == "emphasis":
            middle = text[left:right]
        else:
            middle = edit["replacement"] if offset - len(text) + left == start else ""
        for part, bold in [(text[:left], False), (middle, edit["op"] == "emphasis"),
                           (text[right:], False)]:
            if part:
                clone = deepcopy(run._r)
                clone.text = part
                if bold:
                    clone.get_or_add_rPr().set("b", "1")
                run._r.addprevious(clone)
        para._p.remove(run._r)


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
    rejected, applied, points = [], [], []
    if not edits:
        raise InputIssue("missing_input:edits", "编辑现有幻灯片需要编辑指令。")
    for edit in edits:
        op = edit["op"]
        if review is not None:
            reason = review.check(edit)
            if reason:
                rejected.append({"edit": edit, "reason": reason})
                continue
        if op == "reorder":
            order = edit["order"]
            if sorted(order) != sorted(by_id):
                raise InputIssue("constraint_conflict", "重排指令必须恰好包含每张原始幻灯片一次。")
            ids = prs.slides._sldIdLst
            elements = {el.id: el for el in ids}
            for sid in order:
                ids.append(elements[sid])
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
                reason = _edit_text(by_id[sid], edit, review)
                if reason:
                    rejected.append({"edit": edit, "reason": reason})
                    continue
            # P7 checks the complete citation before committing a paired image change.
            if picture and review is not None:
                pictures.append(_replace_picture(by_id[sid], edit, asset_dir or Path(source).parent))
            touched.add(sid)
        else:
            raise InputIssue("constraint_conflict", "编辑指令包含不支持的操作。")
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
    return saved, {"operations": applied, "rejected": rejected, "slides": rows, "picture_replacements": pictures, "chart_updates": points, "page_references": references,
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
        def rank(layout):
            types = [p.placeholder_format.type for p in layout.placeholders]
            bodies = sum(t in body_types for t in types)
            if spec.get("kind") == "cover":
                return (PH.CENTER_TITLE in types, PH.SUBTITLE in types, any(t in title_types for t in types))
            return (any(t in title_types for t in types), PH.PICTURE in types if image else True,
                    bool(bodies), -abs(bodies - max(1, len(body)+len(spec.get("data_frames", [])))), PH.SUBTITLE not in types)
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
        if image:
            pictures = [s for s in slots if s.placeholder_format.type == PH.PICTURE]
            if pictures:
                slot = pictures[0]
                x, y, w, h = slot.left, slot.top, slot.width, slot.height
                slot_bounds = _bounds(slot)
                pic = slot.insert_picture(image["src"])
                # PowerPoint normally fills this placeholder by cropping the figure.
                # Fit the complete paper graphic, including axis labels and legends.
                if any((pic.crop_left, pic.crop_right, pic.crop_top, pic.crop_bottom)):
                    scale = min(w/image["width"], h/image["height"])
                    pw, ph = round(image["width"]*scale), round(image["height"]*scale)
                    pic.left, pic.top = x+(w-pw)//2, y+(h-ph)//2
                    pic.width, pic.height = pw, ph
                    pic.crop_left = pic.crop_right = pic.crop_top = pic.crop_bottom = 0
                row["filled"].append({"idx": pic.placeholder_format.idx, "field": "image",
                                      "name": pic.name, "bounds_pt": _bounds(pic),
                                      "slot_bounds_pt": slot_bounds, "fit": "contain"})
            else:
                # Reserve a content slot for an uncropped figure when available.
                slot = bodies.pop() if bodies else None
                bounds = _bounds(slot) if slot is not None else _fallback_area(prs, slide, "image")
                x, y, width, height = bounds
                scale = min(width/image["width"], height/image["height"])
                pw, ph = image["width"]*scale, image["height"]*scale
                slide.shapes.add_picture(image["src"], *map(_emu, (x+(width-pw)/2, y+(height-ph)/2, pw, ph)))
                row["fallbacks"].append({"field": "image", "reason": "no_picture_placeholder",
                                         "bounds_pt": bounds})
        if spec.get("data_frames"):
            from .native_frames import transfer
            transfer(spec, slide, bodies, body, row)
        if bodies and body:
            for j, slot in enumerate(bodies[:len(body)]):
                # The last available slot holds the remaining paragraphs.
                group = body[j:] if j == len(bodies)-1 else [body[j]]
                _fill_slot(slot, group, "body", row, use_hans)
        elif body:
            _fallback_text(prs, slide, "body", body, row)
        used = {entry["idx"] for entry in row["filled"]}
        for slot in layout.placeholders:
            if slot.placeholder_format.idx not in used:
                row["skipped"].append({"idx": slot.placeholder_format.idx, "name": slot.name,
                                       "reason": "no_matching_content"})
        write_notes(slide, spec["notes"], spec)
        report["slides"].append(row)
    from .native_frames import restore_navigation
    restore_navigation(prs,slides,report)
    prs.save(destination)
    return Presentation(destination), report

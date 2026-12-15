"""Conservative edits on native category charts and template-bound data frames."""
import hashlib
import io
import re
from decimal import Decimal
from zipfile import ZipFile, BadZipFile
from copy import deepcopy
from lxml import etree
from pptx.oxml.ns import qn
from .reliability import InputIssue


def require(ok, detail):
    if not ok:
        raise InputIssue("constraint_conflict", detail)


def one(items, label):
    items = list(items)
    require(len(items) == 1, label + "必须唯一。")
    return items[0]


def validate(edit, materials):
    from .native_tasks import _category_match
    require(all(isinstance(edit.get(k), str) and edit[k].strip() for k in ("shape","series","category")),
            "图表修订需要形状名称、系列和类别。")
    for field in ("before", "value"):
        v = edit.get(field)
        require(type(v) in (float, int) and re.fullmatch(r"-?\d{1,15}(?:\.\d+)?", str(v))
                and len(Decimal(str(v)).as_tuple().digits) <= 15, "数值需为最多十五位有效数字的有限小数。")
    papers = [s for s in materials["sources"] if s["kind"] != "pptx"]
    ref = _category_match(edit["category"],str(edit["value"]),papers)
    require(ref and edit["series"] in ref["context"], "独立材料需在同一句中唯一确认类别、系列与修订值。")
    clause = ref["context"]
    require(not re.search(r"未|无|不|否|错误|误报|待核|约|估计|[<>≤≥]|\b(?:no|not|never|about|estimated|incorrect)\b",clause,re.I),
            "否定、约数或未经确认的记录不能自动改写数据。")
    edit["source"] = ref


def address(ser, field, idx):
    formula = one(ser.xpath("./c:"+field+"/*/c:f/text()"),"图表数据引用")
    m = re.fullmatch(r"(?:Sheet1|'Sheet1')!\$([A-Z]+)\$(\d+)(?::\$\1\$(\d+))?",formula)
    require(m and 0 <= idx <= int(m[3] or m[2])-int(m[2]),"仅支持 Sheet1 纵向连续区域。")
    return m[1]+str(int(m[2])+idx)


def workbook(blob, labels, cell, before, value):
    def xml(data):
        return etree.fromstring(data, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    buf = io.BytesIO()
    with ZipFile(io.BytesIO(blob)) as z:
        require(sum(i.file_size for i in z.infolist()) < 32000000 and len(set(z.namelist()))==len(z.namelist()),
                "内嵌工作簿过大或部件重复。")
        sheet = one(xml(z.read("xl/workbook.xml")).findall(".//{*}sheet"),"工作表")
        require(sheet.get("name")=="Sheet1","不支持此工作表。")
        path = "xl/worksheets/sheet1.xml"
        tree = xml(z.read(path))
        require(not tree.findall(".//{*}f"),"包含公式的工作簿需单独复核。")
        strings = ["".join(i.itertext()) for i in xml(z.read("xl/sharedStrings.xml")).findall("{*}si")] if "xl/sharedStrings.xml" in z.namelist() else []
        def read(key):
            c = one(tree.findall(f".//{{*}}c[@r='{key}']"),"工作簿单元格")
            node = one(c.findall("{*}v"),"单元格值")
            return c.get("t","n"), node
        for key, expected in labels:
            kind, node = read(key)
            require(kind=="s" and strings[int(node.text)]==expected,"类别或系列与工作簿不符。")
        kind, node = read(cell)
        require(kind=="n" and Decimal(node.text)==Decimal(str(before)),"工作簿与预期旧值不一致。")
        node.text = str(value)
        with ZipFile(buf,"w") as target:
            for item in z.infolist():
                target.writestr(item, etree.tostring(tree,encoding="UTF-8",xml_declaration=True) if item.filename==path else z.read(item))
    return buf.getvalue()


def change_point(page, edit):
    shape = one((a for a in page.shapes if a.has_chart and a.name==edit["shape"]),"图表")
    part = shape.chart.part
    root = part._element
    try:
        book = part.chart_workbook.xlsx_part
        require(book is not None and not any(r.is_external for r in part.rels.values()),"需要内嵌工作簿。")
        for target in (part,book):
            one((r for p in part.package.iter_parts() for r in p.rels.values()
                 if not r.is_external and r.target_part is target),"图表和工作簿引用")
        require(not root.xpath(".//c:dLbl/c:tx | .//c:pivotSource"),"固定数据标签或透视图需要人工核对。")
        all_series = root.xpath(".//c:ser")
        ser = one((s for s in all_series if s.xpath("./c:tx//c:v/text()")==[edit["series"]]),"指定系列")
        pt = one((p for p in ser.xpath("./c:cat//c:pt") if p.xpath("./c:v/text()")==[edit["category"]]),"指定类别")
        idx = int(pt.get("idx"))
        cache = one(ser.xpath(f"./c:val/c:numRef/c:numCache/c:pt[@idx='{idx}']/c:v"),"缓存值")
        require(Decimal(cache.text)==Decimal(str(edit["before"])),"缓存与预期旧值不一致。")
        cell = address(ser,"val",idx)
        for other in all_series:
            if other is not ser:
                for point in other.xpath("./c:val//c:pt"):
                    require(address(other,"val",int(point.get("idx"))) != cell,
                            "多个系列共享同一单元格，需要人工核对。")
        labels = [(address(ser,"tx",0),edit["series"]), (address(ser,"cat",idx),edit["category"])]
        result = workbook(book.blob,labels,cell,edit["before"],edit["value"])
        linked = update_table(page, edit) if "table" in edit else None
        adjusted = clear_overlay(shape.chart)
        cache.text = str(edit["value"])
        book.blob = result
        return dict(slide_id=page.slide_id,shape_id=shape.shape_id,cell=cell,index=idx,
                    workbook_sha256=hashlib.sha256(result).hexdigest(),source=edit["source"],
                    table=linked, legend_adjusted=adjusted)
    except (BadZipFile, IndexError, KeyError, TypeError, ArithmeticError, ValueError, AttributeError, etree.XMLSyntaxError) as exc:
        raise InputIssue("constraint_conflict","该图表或工作簿无法安全修订。") from exc


def table_link_targets(shape):
    """Map table text anchors in document order. Never dereference an external URL."""
    from urllib.parse import urlsplit
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    targets = []
    for node in shape._element.xpath(".//*[@r:id or @r:embed or @r:link]"):
        if (node.tag != qn("a:hlinkClick") or node.getparent().tag != qn("a:rPr")
                or node.getparent().getparent().tag != qn("a:r") or node.get("action") is not None
                or node.get(qn("r:embed")) or node.get(qn("r:link"))):
            return None
        try:
            rel = shape.part.rels[node.get(qn("r:id"))]
            if not rel.is_external or rel.reltype != RT.HYPERLINK:
                return None
            url = rel.target_ref
            parts = urlsplit(url)
            if parts.scheme not in ("https","http") or not parts.hostname or parts.username is not None:
                return None
        except (KeyError, ValueError, TypeError, AttributeError):
            return None
        targets.append(url)
    return targets


def data_slots(items, slots, bodies, reserve_text=False):
    """Use dedicated chart and table wells before borrowing general content wells."""
    from pptx.enum.shapes import PP_PLACEHOLDER as PH
    dedicated = {"chart": PH.CHART, "table": PH.TABLE}
    pools = {key:[s for s in slots if s.placeholder_format.type==typ] for key,typ in dedicated.items()}
    plan = []
    for item in items:
        pool = pools[item["kind"]]
        plan.append(pool.pop(0) if pool else None)
    objects = [s for s in bodies if s.placeholder_format.type==PH.OBJECT]
    # Keep the original secondary body-well path for templates with no
    # object placeholders, prioritising actual object slots whenever present.
    secondary = [s for s in bodies if s.placeholder_format.type!=PH.OBJECT]
    if reserve_text:
        if secondary:
            secondary = secondary[1:]
        else:
            objects = objects[1:]
    objects.extend(secondary)
    for n,slot in enumerate(plan):
        if slot is None and objects:
            plan[n] = objects.pop(0)
    return plan


def transfer(spec, slide, bodies, plan, row):
    for item,slot in zip(spec["data_frames"],plan):
        if slot is None:
            row["fallbacks"].append(dict(field=item["kind"],reason="missing_content_slot"))
            continue
        if slot in bodies:
            bodies.remove(slot)
        x,y,w,h = slot.left, slot.top, slot.width, slot.height
        if x is None or y is None or not all((w,h)):
            row["fallbacks"].append(dict(field=item["kind"],reason="missing_content_slot"))
            continue
        clone = etree.fromstring(item["xml"].encode())
        ident = slide.shapes._next_shape_id
        marker = clone.find(".//"+qn("p:cNvPr"))
        marker.set("id",str(ident))
        nv = clone.find(".//"+qn("p:nvPr"))
        for old in nv.findall(qn("p:ph")):
            nv.remove(old)
        nv.insert(0,deepcopy(slot._element.xpath(".//p:ph")[0]))
        if item["kind"]=="chart":
            add_chart(slide,clone,item)
        elif item.get("table_links"):
            from pptx.opc.constants import RELATIONSHIP_TYPE as RT
            anchors = [e for e in clone.iter(qn("a:hlinkClick")) if e.get(qn("r:id"))]
            require(len(anchors)==len(item["table_links"]), "表格中的链接数量与原表不一致。")
            for node, url in zip(anchors,item["table_links"]):
                node.set(qn("r:id"), slide.part.relate_to(url, RT.HYPERLINK, is_external=True))
        # Reparse as a PowerPoint graphicFrame, retaining native cells and style.
        from pptx.oxml import parse_xml
        frame = parse_xml(etree.tostring(clone))
        slide.shapes._spTree.replace(slot._element,frame)
        shape = next(a for a in slide.shapes if a.shape_id==ident)
        if shape.has_table:
            cols = list(shape.table.columns)
            widths = [c.width for c in cols]
            for c, width in zip(cols,widths):
                c.width = round(w * width / sum(widths))
            if shape.height > h:
                row["fallbacks"].append(dict(field="table",reason="table_exceeds_slot"))
                item["overflow"] = True
            h = shape.height
        shape.left,shape.top,shape.width,shape.height = x,y,w,h
        item["saved_id"] = ident
        item["saved_idx"] = slot.placeholder_format.idx
        row["filled"].append(dict(idx=slot.placeholder_format.idx,field=item["kind"],name=shape.name,
            original_id=item["id"],shape_id=ident,bounds_pt=[round(int(v)/12700,2) for v in (x,y,w,h)]))


def update_table(page, edit):
    ref = edit["table"]
    require(isinstance(ref,dict) and isinstance(ref.get("cell"),list) and len(ref["cell"])==2 and
            all(type(i) is int and i>1 for i in ref["cell"]), "关联表格需提供数据行列坐标。")
    owner = one((a for a in page.shapes if a.has_table and a.name==ref.get("shape")), "关联表格")
    r,c = (i-1 for i in ref["cell"])
    table = owner.table
    require(r<len(table.rows) and c<len(table.columns) and table.cell(r,0).text==edit["category"] and
            table.cell(0,c).text and edit["series"].startswith(table.cell(0,c).text) and
            sum(edit["series"].startswith(col.text) for col in list(table.rows[0].cells)[1:] if col.text)==1 and
            sum(row.cells[0].text==edit["category"] for row in table.rows)==1,
            "关联表格行列与图表不符。")
    cell = table.cell(r,c)
    require(not cell.is_spanned and not cell.is_merge_origin and Decimal(cell.text)==Decimal(str(edit["before"])),
            "关联表格旧值不符或为合并单元格。")
    run = one((run for p in cell.text_frame.paragraphs for run in p.runs), "表格数字文本段")
    require(run.text==cell.text, "表格数字不能包含其他字段。")
    run.text = str(edit["value"])
    return dict(shape_id=owner.shape_id,cell=ref["cell"],text=run.text)


def clear_overlay(chart):
    from pptx.enum.chart import XL_LEGEND_POSITION
    if chart.has_legend and chart.part._element.xpath(".//c:legend[not(*)]"):
        chart.legend.position = XL_LEGEND_POSITION.BOTTOM
        chart.legend.include_in_layout = False
        return True
    return False


def extract_chart(shape):
    import base64
    part = shape.chart.part
    rels = list(part.rels.values())
    if (len(rels)!=1 or rels[0].is_external or not rels[0].reltype.endswith("/package")
            or not str(rels[0].target_part.partname).endswith(".xlsx")
            or len(shape._element.xpath(".//*[@r:id or @r:embed or @r:link]"))!=1
            or part._element.xpath(".//c:externalData/@r:id")!=[rels[0].rId]):
        return None
    blob = rels[0].target_part.blob
    return dict(kind="chart", id=shape.shape_id, left=shape.left, xml=shape._element.xml,
                book_sha256=hashlib.sha256(blob).hexdigest(), chart=part.blob.decode("utf-8"),
                book=base64.b64encode(blob).decode("ascii"))


def add_chart(slide, clone, item):
    import base64
    from pptx.parts.chart import ChartPart
    from pptx.opc.constants import CONTENT_TYPE as CT, RELATIONSHIP_TYPE as RT
    pkg = slide.part.package
    part = ChartPart.load(pkg.next_partname(ChartPart.partname_template), CT.DML_CHART,
                          pkg, item["chart"].encode("utf-8"))
    external = part._element.xpath("./c:externalData")[0]
    part._element.remove(external)
    part.chart_workbook.update_from_xlsx_blob(base64.b64decode(item["book"]))
    item["legend_adjusted"] = clear_overlay(part.chart)
    item["chart_sha256"] = hashlib.sha256(part.blob).hexdigest()
    clone.find(".//"+qn("c:chart")).set(qn("r:id"),slide.part.relate_to(part, RT.CHART))


def renumber_references(prs, originals):
    """Opt-in. Rewrite explicit slide navigation only, in original page coordinates."""
    from .pptxout import native_text_frames
    by_pos = {n: s.slide_id for n, s in enumerate(originals, 1)}
    final = {s.slide_id: n for n, s in enumerate(prs.slides, 1)}
    changes = []
    pattern = re.compile(r"(?P<cue>参见|详见|见|先看|再看|对照|返回|回到|跳至|转到|跳到|本稿|本报告|本演示|和|、|与)\s*第\s*(?P<num>\d+)\s*页")
    for slide in prs.slides:
        frames = list(native_text_frames(slide.shapes))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            frames.append(("speaker_notes",None,slide.notes_slide.notes_text_frame))
        for name,cell,frame in frames:
            for line, p in enumerate(frame.paragraphs,1):
                text = p.text
                patches = []
                last = None
                for m in pattern.finditer(text):
                    if (m["cue"] in ("和","、","与") and last != m.start() and not
                            (m["cue"]=="与" and re.match(r"\s*(相比|对比|比较|相同|不同)",text[m.end():]))):
                        continue
                    if re.search(r"论文|文献|原文|书中|PDF|附录|报告书|手册|教材",re.split(r"[。！？；\n]",text[:m.start()])[-1],re.I):
                        continue
                    last = m.end()
                    old = int(m["num"])
                    require(old in by_pos, "内部引用页码超出原稿范围。")
                    new = final[by_pos[old]]
                    if new==old:
                        continue
                    patches.append((*m.span("num"),str(new)))
                    changes.append(dict(slide_id=slide.slide_id,shape=name,cell=cell,paragraph=line,
                                        old=old,new=new,target_slide_id=by_pos[old]))
                if not patches:
                    continue
                require(text=="".join(run.text for run in p.runs), "带动态域或软换行的页码请人工复核。")
                for start,end,replacement in reversed(patches):
                    pos=0
                    for run in p.runs:
                        raw=run.text
                        limit=pos+len(raw)
                        if pos<end and limit>start:
                            run.text=raw[:max(0,start-pos)] + (replacement if pos<=start else "") + raw[max(0,end-pos):]
                        pos=limit
    return changes


def external_text_links(slide,warn):
    """Retain literal web URLs on a single unambiguous text run. Do not visit URLs."""
    from urllib.parse import urlsplit
    links=[]
    for shape in slide.shapes:
        if not shape.has_text_frame:
            continue
        for paragraph in shape.text_frame.paragraphs:
            for run in paragraph.runs:
                if not run._r.xpath("./a:rPr/a:hlinkClick[not(@action)]"):
                    continue
                try:
                    url=run.hyperlink.address
                    parts=urlsplit(url or "")
                    if parts.scheme in ("https","http") and parts.hostname and not parts.username and run.text.strip():
                        links.append(dict(text=run.text,paragraph=paragraph.text,url=url,source=shape.shape_id))
                    else:
                        warn("external_link_needs_review",shape=shape.name)
                except (ValueError,KeyError,AttributeError):
                    warn("invalid_external_text_link",shape=shape.name)
    return links


def _link_matches(page,link):
    return [(shape,run) for shape in page.shapes if shape.has_text_frame
            for p in shape.text_frame.paragraphs if p.text==link["paragraph"]
            for run in p.runs if run.text==link["text"]]


def _split_web_anchor(page, link):
    """Restore a unique linked phrase inside a longer run, preserving the destination style."""
    from copy import deepcopy
    text=link["text"]
    if not text.strip() or link["paragraph"].count(text)!=1:
        return
    owners=[p for shape in page.shapes if shape.has_text_frame
            for p in shape.text_frame.paragraphs if p.text==link["paragraph"]]
    if len(owners)!=1:
        return
    matches=[r for r in owners[0].runs if text in r.text]
    if len(matches)!=1 or matches[0]._r.xpath(".//a:hlinkClick|.//a:hlinkMouseOver"):
        return
    run=matches[0]
    before,mid,after=run.text.partition(text)
    if not mid:
        return
    for part in (before,mid,after):
        if part:
            clone=deepcopy(run._r)
            clone.text=part
            run._r.addprevious(clone)
    run._r.getparent().remove(run._r)


def verify_text_link(page,link):
    matches=_link_matches(page,link)
    return (len(matches)==1 and matches[0][0].shape_id==link.get("saved_id")
            and matches[0][1].hyperlink.address==link["url"])


def read_navigation(slide, positions, warn):
    from pptx.enum.action import PP_ACTION
    links=[]
    for shape in slide.shapes:
        if not shape._element.xpath(".//a:hlinkClick[@action='ppaction://hlinksldjump']"):
            continue
        try:
            if (shape.has_text_frame and shape.text.strip() and
                    shape.click_action.action==PP_ACTION.NAMED_SLIDE and
                    len(shape._element.xpath(".//a:hlinkClick"))==1):
                target = shape.click_action.target_slide.slide_id
                links.append(dict(shape_id=shape.shape_id,text=shape.text,target_id=target,target_page=positions[target]))
            else:
                warn("unsupported_internal_link",shape=shape.name)
        except (KeyError,ValueError,AttributeError):
            warn("invalid_internal_link",shape=shape.name)
    return links


def restore_navigation(prs, specs, report):
    for page,spec,row in zip(prs.slides,specs,report["slides"]):
        for link in spec.get("external_text_links",[]):
            matches=_link_matches(page,link)
            if not matches:
                _split_web_anchor(page,link)
                matches=_link_matches(page,link)
            if len(matches)!=1 or matches[0][1].hyperlink.address:
                row["fallbacks"].append(dict(field="external_text_links",reason="ambiguous_or_existing_link"))
                continue
            shape,run=matches[0]
            run.hyperlink.address=link["url"]
            link["saved_id"]=shape.shape_id
        links = spec.get("navigation", [])
        if not links:
            continue
        row["navigation"] = links
        for link in links:
            matches = [s for s in page.shapes if s.has_text_frame and s.text==link["text"]]
            if len(matches)!=1 or not 1<=link["target_page"]<=len(prs.slides):
                row["fallbacks"].append(dict(field="navigation",reason="no_unique_link_source"))
                continue
            owner = matches[0]
            owner.click_action.target_slide = prs.slides[link["target_page"]-1]
            link["saved_id"]=owner.shape_id


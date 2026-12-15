"""Verify a reversal on an original apparatus SVG against both rendered pages.

Ordinary edits still use edit_svg. This extension accepts only exact reversals
of solid, straight-segment paths with existing end markers. Endpoint identity
comes from named device boxes in the PDF, independently of SVG layer transforms.
"""
from decimal import Decimal
from hashlib import sha256
import io
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile

from lxml import etree
import pymupdf

import edit_svg as editor
import print_revision
from figure_exports import export, paper_size, vector_pdf
from footprint import requested_dpi, read_png
from kernel.reliability import InputIssue
from kernel.sequence import _passage_links


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _step_values(source, base, plan_path, case, result):
    """Distinguish step labels from equipment IDs, page geometry and dates."""
    original = source.read_bytes()
    tree = etree.parse(io.BytesIO(original), etree.XMLParser(resolve_entities=False,no_network=True))
    labels = [(tree.getpath(n),"".join(n.itertext()).strip())
              for n in tree.xpath("//*[local-name()='text' or local-name()='title' or local-name()='desc']")]
    reviewed = [dict(file=source.name,sha256=sha256(original).hexdigest(),
                     labels=[dict(xpath=k,text=t) for k,t in labels])]
    lines = [(source.name,k,t) for k,t in labels]
    paths = {(plan_path.parent/ref["file"]).resolve() for ref in result["sources"]}
    paths.update((base/name).resolve() for name in case.get("materials",[]))
    for file in sorted(paths-{source,plan_path}):
        if (not file.is_relative_to(base) or not file.is_file() or
                file.suffix.lower() not in (".txt",".md")):
            return None  # Other material could contain a step record.
        data = file.read_bytes()
        try:
            statements = data.decode("utf-8-sig").splitlines()
        except UnicodeError:
            return None
        name = file.relative_to(base).as_posix()
        reviewed.append(dict(file=name,sha256=sha256(data).hexdigest(),lines_checked=len(statements)))
        lines.extend((name,i,t) for i,t in enumerate(statements,1))
    pattern = re.compile(r"(?:\bstep\s*#?\s*|步骤\s*|第\s*)([0-9]+)(?![.]\d)(?:\s*步|(?=\s|[:：.,。，、]|$))",re.I)
    rows = []
    for file,locator,text in lines:
        for match in pattern.finditer(text):
            if match[0].startswith("第") and not match[0].endswith("步"):
                return None
            rows.append(dict(value=match[1],unit="step",source=dict(
                file=file,locator=locator,quote=text,char_start=match.start(1),char_end=match.end(1))))
        if re.search(r"\bsteps?\b|步骤|第.+?步",pattern.sub("",text),re.I):
            return None  # Unparsed step language requires review, not a claim of absence.
    if rows:
        return dict(status="reported",count=len(rows),rows=rows,reviewed_sources=reviewed,
                    reason="逐项列出原材料明确标记的步骤编号及其位置。")
    return dict(status="not_provided",count=0,reviewed_sources=reviewed,
                reason="原图文字与所列校订材料未提供明确的步骤数值。设备编号、题签年份、画布尺寸和路径坐标均未计作步骤。")


def vertices(path):
    """Strictly parse one open polyline with absolute local coordinates."""
    n = r"[+-]?(?:\d+\.?\d*|\.\d+)"
    xy = n + r"(?:\s*,\s*|\s+)" + n
    require(re.fullmatch(r"\s*M\s*" + xy + r"(?:\s*(?:L\s*" + xy + r"|[HV]\s*" + n + r"))+\s*", path),
            "只支持绝对坐标 M、L、H、V 组成的单条开放折线。")
    parts = iter(re.findall(r"[MLHV]|"+n, path))
    points = []
    for op in parts:
        if op in ('M','L'):
            x,y = Decimal(next(parts)),Decimal(next(parts))
        elif op == 'H':
            x = Decimal(next(parts))
        else:
            y = Decimal(next(parts))
        require((x,y) not in points, "折线含有重复顶点，无法唯一核验方向。")
        points.append((x,y))
    return points


def _reading(page):
    """Index actual rendered text, rectangular panels and directed vector strokes."""
    boxes, strokes, triangles, labels = [], [], [], []
    for drawing in page.get_drawings():
        items = drawing["items"]
        if len(items)==1 and items[0][0]=='re':
            boxes.append(items[0][1])
        elif items and all(i[0]=='l' for i in items):
            points = [items[0][1]]+[i[2] for i in items]
            if any(i[1]!=p for p,i in zip(points,items)):
                continue
            if drawing.get("type")=="s" and drawing.get("stroke_opacity")==1 and not drawing.get("closePath"):
                strokes.append(tuple((round(p.x,2),round(p.y,2)) for p in points))
            elif drawing.get("fill_opacity")==1:
                if points[0]==points[-1]:
                    points.pop()
                if len(points)==3:
                    triangles.append(points)
    for block in page.get_text('dict',flags=pymupdf.TEXTFLAGS_TEXT)['blocks']:
        for line in block.get('lines',[]):
            labels.append((''.join(s['text'] for s in line['spans']).strip(),pymupdf.Rect(line['bbox'])))
    return dict(boxes=boxes,strokes=strokes,triangles=triangles,labels=labels)


def _panel(reading, name):
    matches = [box for text,box in reading["labels"] if text==name]
    require(len(matches)==1, f"PDF 未能唯一读回标签 {name}。")
    label, = matches
    containers = sorted((r for r in reading["boxes"] if r.contains(label)),key=lambda r:r.get_area())
    require(containers and all(r.contains(containers[0]) and r!=containers[0] for r in containers[1:]),
            f"标签 {name} 的设备框不唯一或文字越界。")
    for text,other in reading['labels']:
        if text!=name and label.intersects(other):
            raise ValueError(f"标签 {name} 与 {text} 重叠。")
    return containers[0]


def _touches(point, box):
    x,y = point
    return (box.x0-.6<=x<=box.x1+.6 and box.y0-.6<=y<=box.y1+.6 and
            min(abs(x-box.x0),abs(x-box.x1),abs(y-box.y0),abs(y-box.y1))<=.6)


def _arrowhead(reading, path):
    """A filled triangle needs one tip and a wing on each side, behind the tip."""
    x,y = path[-1]
    dx,dy = x-path[-2][0],y-path[-2][1]
    size = math.hypot(dx,dy)
    if size < .5:
        return False
    for points in reading['triangles']:
        wings = [(p.x-x,p.y-y) for p in points if math.hypot(p.x-x,p.y-y)>.5]
        if len(wings)!=2 or any((u*dx+v*dy)/size>=-.5 for u,v in wings):
            continue
        cross = [(u*dy-v*dx)/size for u,v in wings]
        if min(cross)<-.5 and max(cross)>.5:
            return True
    return False


def _check_render(old, new, changes):
    before,after = _reading(old),_reading(new)
    require(old.rect==new.rect, "修订前后画布不同。")
    # Bind cited endpoint names to their actual before/after panels. Never
    # infer an alias merely because two labels occur near the same path.
    aliases={}
    for item in changes:
        if item["field"]!="#text":
            continue
        old_label,new_label=item["label_before"],item["label_after"]
        panel=_panel(after,new_label)
        require(panel==_panel(before,old_label),"修订标签偏离原设备框。")
        item["label_readback"]=new_label
        quote=item["source"]["quote"]
        if re.fullmatch(r"(?:Rename\s+"+re.escape(old_label)+r"\s+to\s+"+re.escape(new_label)+
                        r"|(?:将)?"+re.escape(old_label)+r"\s*(?:更名为|改名为|改为)\s*"+re.escape(new_label)+r")[.。]?",
                        quote.strip(),re.I):
            for key in (old_label,new_label):
                require(key not in aliases,"同一设备名涉及多个改名操作。")
                aliases[key]=(old_label,new_label)
    def endpoint(label):
        orig,current=aliases.get(label,(label,label))
        box=_panel(after,current)
        require(_panel(before,orig)==box,"设备框位置改变。")
        if orig!=current:
            require(not any(t==current for t,_ in before["labels"]) and
                    not any(t==orig for t,_ in after["labels"]),"改名与原有标签重复。")
        return box,current
    directions = []
    unused = [s for s in after["strokes"] if s not in before["strokes"]]
    for change in changes:
        if change["field"]!="d":
            continue
        start,end = change["devices"]
        a,start = endpoint(start)
        b,end = endpoint(end)
        require(a!=b,
                "箭头两端必须对应两个原位、可区分的设备框。")
        candidates = [p for p in unused if _touches(p[0],a) and _touches(p[-1],b)
                      and before["strokes"].count(p[::-1])==1]
        require(len(candidates)==1, f"实际折线的两端或方向与引文 {start} → {end} 不符。")
        path, = candidates
        require(_arrowhead(after,path) and _arrowhead(before,path[::-1]),
                "未在两版 PDF 的折线末端核验到指向正确的三角箭头。")
        unused.remove(path)
        directions.append(dict(src=start,dst=end,vertices_pt=path,src_box_pt=list(a),dst_box_pt=list(b),
                               reversed_vertices=True,rendered_arrowhead=True))
    require(not unused, "导出后存在未声明的线段变化。")
    for change in changes:
        if change["field"]!="#text":
            continue
        panel = _panel(after,change["label_after"])
        for direction in directions:
            for side in ("src","dst"):
                label = direction[side]
                names=aliases.get(label,(label,))
                if any(re.search(r"(?<![A-Za-z0-9_-])"+re.escape(name)+r"(?![A-Za-z0-9_-])",change["source"]["quote"]) for name in names):
                    require(list(panel)==direction[side+"_box_pt"], "改名引文与目标设备框不符。")
    return directions


def _amend(original, plan, material_dir):
    tree = etree.parse(io.BytesIO(original), etree.XMLParser(resolve_entities=False,no_network=True))
    editor.validate_svg(tree)
    editor.check_marker_targets(tree)
    before = editor.canonical(tree)
    evidence = {k:editor.verify_evidence(ref,material_dir) for k,ref in plan["evidence"].items()}
    selected=[]
    for edit in plan["edits"]:
        require("_reading" not in edit,"完整标签需从原图读取。")
        selected.append(editor._resolve_run(edit,editor.element(tree,edit)))
    changes, seen = [],set()
    for edit,node in selected:
        field,old,new = edit["field"],edit["before"],edit["after"]
        ref = evidence[edit["evidence"]]
        require(ref.get("certainty")!="uncertain", "待确认的引文不足以修改原图方向或名称。")
        require(isinstance(old,str) and isinstance(new,str) and old and new and old!=new and node not in seen
                and (node.text if field=="#text" else node.get(field))==old, "修订前的值与原图不符或修改重复。")
        seen.add(node)
        record = dict(edit,element_xpath=tree.getpath(node),source=ref)
        if field=="d":
            require(etree.QName(node).localname=='path' and node.get("marker-end") and
                    not any(node.get(k) for k in ("marker-start","marker-mid","stroke-dasharray")),
                    "只支持带单个末端箭头的实线物料路径。")
            require(vertices(old)==vertices(new)[::-1], "反转路径必须完整保留每个原始折点，不得移动或增删。")
            links = _passage_links(ref["quote"].strip().rstrip(".。;；"))
            require(len(links)==1 and links[0][2]=="flows_to","需单独引用一条有向物料连接原句。")
            start,end,_,feedback = links[0]
            require(start and end and start!=end, "箭头应连接不同的已命名设备。")
            record.update(verification="rendered_device_endpoints",devices=[start,end],feedback=feedback)
        else:
            require(field=="#text" and etree.QName(node).localname in ("text","tspan"),
                    "方向修订只能同时修改设备框内可读的文字。")
            proof=editor._proof_text(edit)
            record.update(verification=editor.verify_replacement(proof,ref),
                          label_before=proof["before"],label_after=proof["after"])
            record.pop("_reading",None)
        editor.assign(node,field,new)
        changes.append(record)
    editor.validate_svg(tree)
    changed = etree.tostring(tree,encoding="utf8",xml_declaration=True)
    for edit,node in reversed(selected):
        editor.assign(node,edit["field"],edit["before"])
    require(editor.canonical(tree)==before, "检测到未声明的原稿变更。")
    return changed,changes,evidence


def _save(case, source, plan_path, plan, out):
    raw = source.read_bytes()
    changed,changes,evidence = _amend(raw,plan,plan_path.parent)
    constraints=case.get("constraints") or {}
    dpi = requested_dpi(case,300 if "canvas_px" in constraints else 600)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        dest = Path(tmp)
        (dest/'figure.svg').write_bytes(changed)
        checks = export(dest/'figure.svg',72 if "canvas_px" in constraints else dpi)
        with tempfile.TemporaryDirectory(dir=dest) as folder:
            original = Path(folder)/'original.pdf'
            vector_pdf(source,original,*paper_size(source))
            with pymupdf.open(original) as old, pymupdf.open(dest/'figure.pdf') as new:
                directions = _check_render(old[0],new[0],changes)
        audit = dict(source=source.name,source_sha256=sha256(raw).hexdigest(),output_sha256=sha256(changed).hexdigest(),
                     unchanged_after_reversal=True,edits=changes,rendered_directions=directions)
        editor.dump(dest/'edit_log.json',audit)
        editor.dump(dest/'provenance.json',dict(edits=changes,evidence=evidence))
        result = dict(case_id=case.get("case_id") or source.stem,workflow="svg_revision",status="success",
                      reason_code=None,reason="已按原始折点反转箭头，核验原图、改稿和导出后的设备端点。",
                      artifacts=dict(editable='figure.svg',exports=['figure.pdf','figure.png','figure.tiff']),
                      qa=dict(verified_edits=len(changes),unchanged_after_reversal=True,rendered_directions=directions),
                      export_checks=checks,change_log=changes,sources=[dict(v,id=k) for k,v in evidence.items()],
                      uncertainty=[])
        if "canvas_px" in constraints:
            print_revision.rasterize(result,dest,constraints,dpi)
        notes = ["# 装置图修订", ""]
        for row in changes:
            ref = row["source"]
            notes.append(f"- {row['element_xpath']} {row['field']}  {row['before']} → {row['after']} （{ref['file']} 第 {ref['line']} 行）")
        (dest/'notes.md').write_text("\n".join(notes)+"\n",encoding="utf8")
        editor.publish(dest,out)
        return result


def run_case(case, input_dir, out_dir, stage="auto"):
    """Dispatch path corrections only. Keep standard label and style edits unchanged."""
    base, out = Path(input_dir).resolve(),Path(out_dir).resolve()
    if stage=="prepare" or out==base:
        return editor.run_case(case,input_dir,out_dir,stage)
    out.mkdir(parents=True,exist_ok=True)
    try:
        request = case['svg_revision']
        source,plan_path = [(base/request[k]).resolve() for k in ("source","plan")]
        require(all(p.is_relative_to(base) and p.is_file() and p.parent!=out for p in (source,plan_path)),
                "原图与计划必须位于输入目录，并与导出目录分离。")
        plan = json.loads(plan_path.read_text(encoding='utf-8-sig'))
        # Bind the original contract after both revision paths have produced
        # their evidence. The shared editor does not know apparatus step fields.
        constraints = case.get("constraints") or {}
        pixel_target = "canvas_px" in constraints
        dpi = requested_dpi(case,300 if pixel_target else 600)
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            staged = Path(tmp)
            if any(e.get("field")=="d" for e in plan["edits"]):
                result = _save(case,source,plan_path,plan,staged)
            else:
                render_case = dict(case_id=case.get("case_id"),svg_revision=request,
                                   constraints=constraints if pixel_target else dict(constraints,min_dpi=dpi))
                result = print_revision.run_case(render_case,input_dir,staged,stage)
            if result["artifacts"].get("editable"):
                fields = [k for k in case.get("output_contract",[]) if k in ("步骤数值","步骤编号","step_values","step_numbers")]
                if fields:
                    steps = _step_values(source,base,plan_path,case,result)
                    if steps is not None:
                        for field in fields:
                            result[field] = steps
                if "figure.png" in result["artifacts"]["exports"]:
                    minimum=float(constraints.get("min_dpi",0)) if pixel_target else dpi
                    png = read_png(staged/"figure.png",staged/"figure.pdf",minimum)
                    result["export_checks"]["png_readback"] = [png]
                    if not png["ok"] and result["status"]=="success":
                        result.update(status="partial",reason_code="export_failed",reason="修订图 PNG 的实际分辨率不足。")
                        result["uncertainty"].append(dict(reason="png_resolution",detail=png))
            from kernel.reliability import check_declared_files
            check_declared_files(case,base,result)
            editor.add_contract(result,case)
            editor.dump(staged/"result.json",result)
            editor.publish(staged,out)
            return result
    except (ValueError,KeyError,TypeError,AttributeError,OverflowError,OSError,RuntimeError,
            subprocess.SubprocessError,etree.Error,InputIssue) as exc:
        result = dict(case_id=case.get("case_id") or "unknown",workflow="svg_revision",status="failed",
                      reason_code="constraint_conflict", reason=str(exc) or "无法核验原件修订。",
                      artifacts=dict(editable=None,exports=[]),qa={},sources=[],change_log=[],export_checks={},
                      uncertainty=[dict(reason=str(exc))])
        editor.add_contract(result,case)
        with tempfile.TemporaryDirectory(dir=out) as folder:
            editor.dump(Path(folder)/'result.json',result)
            editor.publish(Path(folder),out)
        return result

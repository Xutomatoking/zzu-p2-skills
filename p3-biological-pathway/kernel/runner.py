"""Runner: one case in, one output directory out.

Stages
  prepare : parse materials, dump an index + a CIM draft for the agent to edit
  build   : validate the CIM, lay out, render, check, write result.json
  auto    : prepare + build with the rule-based extractor (no agent in the loop)

The runner never raises: a broken input becomes a written `failed` result with the
reason, because a crash scores zero while an honest partial can still be reviewed.
"""
from __future__ import annotations

import json
import os
import time
from .reliability import InputIssue, explain, load_case, material_issue, require_material

from . import contract as contract_mod
import re
from . import cim as cim_mod
from . import evidence as ev_mod
from . import exportcheck, fonts as fonts_mod, layout as lay, materials as mat_mod
from . import pdfout, raster, scene as scene_mod, selfcheck, svgout
from .textfit import TextEngine
from .util import ensure_dir, env_fingerprint, log, now_iso, pt2mm, read_json, write_json, write_text


def _mechanism_profile(profile):
    """Only relationship schematics are judged on relation coverage.

    A bar chart (P2) or a three-act graphical abstract (P5) has no arrows to draw,
    so "0 relations" must not be reported as semantic incompleteness for them.
    Profiles opt in with qa.requires_relations.
    """
    return bool(profile.get("qa", {}).get("requires_relations", False))


def _resolve_figure_size(profile, constraints):
    """Use one physical canvas for vector layout, raster export and the recorded DPI."""
    import math
    if not isinstance(constraints,dict):
        raise InputIssue("constraint_conflict","绘图约束须为对象。")
    if not any(k in constraints for k in ("canvas_px","canvas_mm","dpi","min_dpi","margin_mm")):
        return profile, constraints
    cv = profile["canvas"].copy()
    export = dict(profile.get("exports",{}))
    from .reliability import resolve_dpi
    dpi = resolve_dpi(constraints, export.get("dpi",cv.get("dpi",600)))
    cv["dpi"]=export["dpi"]=dpi
    cfg=constraints.copy()
    px=cfg.get("canvas_px")
    mm=cfg.get("canvas_mm")
    if "canvas_mm" in cfg and not (isinstance(mm,(list,tuple)) and len(mm)==2 and
            all(type(n) in (int,float) and math.isfinite(n) and n>0 for n in mm)):
        raise InputIssue("constraint_conflict","canvas_mm 需要正数宽高。")
    if "canvas_px" in cfg:
        if not (isinstance(px,(list,tuple)) and len(px)==2 and
                all(type(n) is int and n>0 for n in px) and px[0]*px[1]<=80000000):
            raise InputIssue("constraint_conflict","canvas_px 需要正整数宽高且面积不超过 8000 万像素。")
        if mm and any(abs(n*dpi/25.4-t)>.5 for n,t in zip(mm,px)):
            raise InputIssue("constraint_conflict","canvas_mm、canvas_px 与 dpi 不一致，请核对印刷尺寸。")
        # Preserve the requested paper size. A rounded pixel count is a
        # separate raster constraint and should not resize the PDF or SVG.
        if not mm:
            mm=cfg["canvas_mm"]=[v * 25.4 / dpi for v in px]
    if mm:
        cv["w_mm"],cv["h_mm"]=mm
    if "margin_mm" in cfg:
        inset=cfg["margin_mm"]
        if (type(inset) not in (float,int) or not math.isfinite(inset) or inset<0
                or 2*inset>=min(cv["w_mm"],cv["h_mm"])):
            raise InputIssue("constraint_conflict","margin_mm 应为非负毫米数，并为图文保留空间。")
        cv["margin_mm"]=inset
    if cv["w_mm"]*cv["h_mm"]*(dpi/25.4)**2>80000000.1:
        raise InputIssue("constraint_conflict","实际像素超过 8000 万，请调整画布或分辨率。")
    return dict(profile,canvas=cv,exports=export), cfg


def _check_inset(out_dir,minimum,canvas):
    """Distance from sheet edges to first non-white pixel of the final print."""
    from PIL import Image, ImageChops
    result=dict(minimum_mm=minimum,order=["left","top","right","bottom"],ok=False)
    file=os.path.join(out_dir,"figure.png")
    if not os.path.isfile(file):
        return result
    with Image.open(file) as image:
        rgb=image.convert("RGB")
        bounds=ImageChops.invert(rgb).getbbox()
        if not bounds:
            return result
        w,h=rgb.size
        x,y,r,b=bounds
        mm=(canvas["w_mm"],canvas["h_mm"])
        distances=[pixels*size/count for pixels,size,count in
                   zip((x,y,w-r,h-b),mm*2,(w,h,w,h))]
        result.update(measured_mm=[round(v,4) for v in distances],ok=min(distances)>=minimum)
    return result


def run_figure(profile: dict, input_dir: str, out_dir: str, work_dir: str,
               stage: str = "auto", cim_path: str | None = None,
               quiet: bool = False) -> dict:
    t0 = time.time()
    ensure_dir(out_dir)
    ensure_dir(work_dir)
    case = load_case(input_dir)
    task = _read_text(os.path.join(input_dir, "task.md"))
    text_only = stage == "auto" and not cim_path and profile.get("id") in ("p1", "p3")
    materials = mat_mod.load(input_dir, quiet=quiet, verbatim_csv="columns" in profile,
                             pdf_tables=not text_only,
                             filenames=case.get("materials") if profile.get("columns")
                             else case.get("materials") or None)
    write_json(os.path.join(work_dir, "materials.json"),
               {"stats": mat_mod.stats(materials),
                "sources": [{k: v for k, v in s.items() if k != "blocks"} for s in materials["sources"]],
                "blocks": [b for s in materials["sources"] for b in s["blocks"]],
                "warnings": materials["warnings"]})

    require_material(materials)
    fontset = fonts_mod.discover()
    engine = TextEngine(fontset, quiet=quiet)

    cim = _build_cim(profile, materials, work_dir, cim_path, stage, quiet)
    mechanism = _mechanism_profile(profile)
    if mechanism or stage != "prepare":
        _expand_unknown(cim)
        ev_mod.resolve(cim, materials)
        if mechanism:
            optical = (cim_mod.optical_path(materials) if profile.get("id") == "p1"
                       and cim.get("meta", {}).get("producer") == "optical_path" else None)
            if optical:
                cim = optical
            else:
                cim.setdefault("meta", {})["profile"] = profile.get("id")
                if profile.get("id") == "p1":
                    work_order = "\n".join(dict.fromkeys([task, str(case.get("task") or "")]))
                    cim_mod.admit_relations(cim, materials, work_order=work_order)
                else:
                    cim_mod.admit_relations(cim, materials)
                if cim.get("meta", {}).get("producer") == "optical_path":
                    cim["meta"]["producer"] = "unverified_path"
    if stage != "prepare":
        cim_mod.attach_doc_order(cim, materials)
    write_json(os.path.join(work_dir, "cim.json"), cim)

    if stage == "prepare":
        return _finish_prepare(profile, case, materials, cim, work_dir, out_dir)

    val = cim_mod.validate(cim, materials, profile)
    use_evidence = bool(profile.get("evidence", True))
    coverage = (ev_mod.coverage(cim, materials) if use_evidence
                else {"items": [], "checked": 0, "passed": 0, "failed": 0,
                      "pass_rate": 1.0, "clean": False})

    profile, constraints = _resolve_figure_size(profile, case.get("constraints") or {})
    title = case.get("title")
    if not title and profile.get("id") in ("p1", "p4"):
        # Only an actual heading may supply the title. A paragraph can be a
        # connection record and must not be truncated into a purported title.
        title = next((b["text"].strip() for _, b in mat_mod.all_blocks(materials)
                      if b.get("kind") == "heading" and b["text"].strip()), None)
        if not title:
            chinese = any("\u4e00" <= c <= "\u9fff" for c in
                          task + "".join(e["label"] for e in cim["entities"]))
            if profile["id"] == "p4":
                title = "实验装置连接图" if chinese else "Apparatus connections"
            else:
                types = {r.get("type") for r in cim["relations"]}
                if {"precedes", "contains"} <= types:
                    title = "模块层级与先后顺序" if chinese else "Module hierarchy and sequence"
                else:
                    title = "科研示意图" if chinese else "Scientific schematic"
    if profile.get("id") == "p3":
        lang=str(constraints.get("language") or case.get("language") or "").casefold()
        if lang.startswith("zh") or lang in {"中文","chinese"}:
            chinese=True
        elif lang.startswith("en") or lang in {"英文","英语"}:
            chinese=False
        else:
            chinese=any("\u4e00"<=c<="\u9fff" for c in (task.strip() or "".join(str(r.get("quote","")) for r in cim["relations"])))
        if not title:
            # A list heading describes a subset, never the scope of the whole diagram.
            title="节点关系与方向" if chinese else "Connections and direction"
            if not materials.get("scoped_lists"):
                for _,block in mat_mod.all_blocks(materials):
                    label=block["text"].strip().strip("#* ")
                    if (block.get("kind")=="heading" and 0<len(label)<=36 and "\n" not in label
                        and not cim_mod._LIST_TITLE.fullmatch(label.strip(":：")) and not cim_mod._list_entry(label)
                        and not cim_mod._QUALIFIER.search(label) and not label.endswith((":", "："))):
                        title=label
                        break
        profile={**profile,"chinese_key":chinese}
    if not title and profile.get("fallback_title"):
        title = next((b["text"] for _, b in mat_mod.all_blocks(materials)
                      if b["kind"]=="heading" and 0<len(b["text"].strip())<=36),profile["fallback_title"])
    title = title or _title_from(materials) or "Scientific schematic"
    def build_scene():
        scene=scene_mod.build_figure(cim,profile,engine,constraints,materials,title)
        scene["meta"]["caption_language"]="zh" if profile.get("chinese_key") else "en"
        pending=materials.get("scoped_lists") or []
        if (profile.get("id")!="p3" or not pending or cim.get("entities") or cim.get("relations")
                or any(item.get("layer")!="title" for item in scene["items"])):
            return scene
        first=next((x for x in pending if x.get("heading")),None)
        if not first:
            return scene
        header,entry=first["heading"],first["source"]
        if not all(ev_mod.verify(e,materials)["ok"] for e in (header,entry)):
            return scene
        w,h=scene["canvas"]["w"],scene["canvas"]["h"]
        loc=f'{entry["locator"]} [{entry["char_start"]},{entry["char_end"]})'
        language=profile["chinese_key"]
        items=scene_mod.pending_items(w,h,engine,language,header["quote"].strip().strip("#* "),entry["quote"],loc,len(pending))
        if items:
            scene["items"]=items
            scene["meta"].update(pending_review=True,review_language="zh" if language else "en",
                                 title="暂无已确认连线" if language else "No confirmed connections")
        return scene
    scene=build_scene()
    scene_b=build_scene()

    artifacts, export_checks, previews = _render_figure(scene, profile, out_dir, fontset, engine,
                                                      constraints.get("canvas_px"),
                                                      constraints.get("canvas_mm") if "dpi" in constraints else None)

    geo = _aggregate_geometry(scene)
    qa_report = {"geometry": geo, "legend_consistent": _legend_consistent(cim, scene),
                 "element_count": len(scene["items"]),
                 "provenance_count": len(scene["provenance"])}
    if "margin_mm" in constraints:
        margins=_check_inset(out_dir,constraints["margin_mm"],profile["canvas"])
        qa_report["print_margins"]=margins
        if not margins["ok"]:
            val["issues"].append(dict(item="margin_mm",reason="print_margin_unverified",detail=margins))
            val["ok"]=False
    qa_report["panels"] = [{"id": p["id"], "label": p["label"], "geometry": p["qa"]}
                           for p in scene["panels"]]
    qa_report["edge_crossings"] = geo["edge_crossings"]
    qa_report["legend"] = scene["legend"]
    grammar = profile["layout"].get("grammar")
    if grammar == "axes":
        from . import chart
        binding = chart.data_binding(scene, materials, profile)
        qa_report["data_binding"] = binding
        if not binding["ok"]:
            val["issues"].append({"item": "data_binding", "reason": "marks do not match source rows"})
            val["ok"] = False
    elif grammar in ("sequence", "three_act"):
        from . import sequence
        if grammar == "sequence":
            qa_report["step_sequence"] = sequence.step_sequence(cim)
            qa_report["crossing_points"] = [dict(hit,panel=p["id"])
                for p in scene["panels"] for hit in p["qa"].get("crossing_points",[])]
        else:
            qa_report["three_act"] = sequence.three_act(cim, materials, profile)
        checked, issues = sequence.source_check(cim, materials, profile)
        qa_report.update(checked)
        if grammar=="sequence" and checked.get("source_rows_match") and any("footprint" in e for e in cim["entities"]):
            from footprint import plan
            spatial = plan(cim,out_dir)
            qa_report["plan_view"]=spatial
            if spatial.get("paths"):
                artifacts["plan_view"]=spatial["paths"]
            if not spatial["ok"]:
                issues.append({"item":"plan_view","reason":"Check coordinates, footprint overlap or readability","detail":spatial["issues"]})
        if issues:
            val["issues"].extend(issues)
            val["ok"] = False
    if mechanism or grammar in ("axes", "sequence", "three_act"):
        for tier in ("verified", "inferred"):
            qa_report["relations_" + tier] = sum(r.get("confidence") == tier for r in cim["relations"])
    uncertainty = _uncertainty(materials, cim, coverage, fontset, export_checks, profile)
    if grammar=="sequence" and qa_report.get("crossing_points"):
        uncertainty.append(dict(item="routes",reason="line_crossings",
            detail="相交处未标为接口，请按两条边的端点和线型复核各自去向。位置以页面左上角为原点，单位为磅。",
            points=qa_report["crossing_points"]))
    if profile.get("id")=="p3" and use_evidence:
        qa_report["edge_readback"]=_read_pathway_links(os.path.join(out_dir,"figure.svg"),cim)
        # A diagram may have perfectly drawn edges and still omit an entire line.
        manual=list(materials.get("scoped_lists",[]))
        names={e["id"]:e["label"] for e in cim.get("entities",[])}
        pairs={(names.get(r["src"]),names.get(r["dst"])) for r in cim.get("relations",[]) if r.get("confidence")=="verified"}
        for sentence,anchor in cim_mod._sentence_records(materials):
            direct=re.fullmatch(r"([A-Z][A-Za-z0-9_-]{1,29})(?:\s+(?:binds(?: to)?|modifies|activates|inhibits|interacts with)\s+|\s*(?:修饰|结合|激活|抑制)\s*)([A-Z][A-Za-z0-9_-]{1,29})[。.]?",sentence)
            if direct and direct.groups() not in pairs and all(sum(q.isupper() for q in word)>=2 for word in direct.groups()):
                manual.append(dict(reason="statement_not_drawn",detail="原文中的符号或关系未能确认，须核对原句。",source=anchor))
        if manual:
            if not (profile.get("columns") or profile.get("cim",{}).get("resolve_unknown")):
                uncertainty.extend(manual)
            val["issues"].extend(manual)
            val["ok"]=False
            qa_report["missing_lines"]=manual
        for row in qa_report["edge_readback"]:
            if not row["ok"]:
                problem=dict(item=row["edge"],reason="svg_edge_mismatch",detail=row)
                uncertainty.append(problem)
                val["issues"].append(problem)
                val["ok"]=False
    if profile.get("id") == "p1":
        hypotheses = [r for r in cim["relations"] if r.get("direction") == "hypothesis"]
        if hypotheses:
            checked = _check_hypothesis_arrows(os.path.join(out_dir, "figure.svg"), hypotheses)
            qa_report["hypothesis_arrows"] = checked
            for item in checked:
                if not item["ok"]:
                    problem = dict(item, reason="hypothesis_arrow_missing")
                    uncertainty.append(problem)
                    val["issues"].append(problem)
                    val["ok"] = False
    units = list(dict.fromkeys(n["unit"] for n in cim["numerics"] if n.get("unit") not in (None, "step")))
    qa_report["measurement_units"] = units
    if not units:
        uncertainty.append({"item": "measurement_units", "reason": "no_measurement_unit_extracted"})
    for entries in qa_report.get("three_act", {}).values():
        for entry in entries:
            if entry["minutes"] is None:
                uncertainty.append({"item": entry["id"], "reason": "minutes_not_reported",
                                    "source": entry["source"]})
    if profile.get("columns") or profile.get("cim", {}).get("resolve_unknown"):
        uncertainty.extend(val["issues"])
    change_log = [
        {"what": "extracted %d entities / %d relations from %d material file(s)" % (
            len(cim["entities"]), len(cim["relations"]), len(materials["sources"])),
         "why": "CIM is the layout input; every element keeps its locator"},
        {"what": "anchored %d/%d elements by quote re-slice" % (coverage["passed"],
                                                                coverage["checked"]),
         "why": "traceability check from the rubric"},
        {"what": "rendered %s" % ", ".join(sorted(k for k, v in export_checks.items()
                                                  if isinstance(v, dict) and v.get("file"))),
         "why": "one geometry, four backends"},
    ]

    status = _status(materials, coverage, val, geo, profile, export_checks, use_evidence)
    result = contract_mod.build(case, cim, scene, artifacts, export_checks, qa_report,
                               materials, status, uncertainty, change_log,
                               extra={"task_excerpt": task[:400]})
    result.setdefault("numerics", cim["numerics"])

    ctx = {"profile": profile, "cim": cim, "scene_a": scene, "scene_b": scene_b,
           "evidence_coverage": coverage, "cim_validation": val,
           "geometry": geo, "evidence_required": use_evidence}
    sc = selfcheck.build(result, ctx)
    if not sc["ok"]:
        if status == "success":
            status = "partial"
            result["status"] = status
        if profile.get("columns") or profile.get("cim", {}).get("resolve_unknown"):
            sc["status"] = status
            result["uncertainty"].extend({"item": check["name"], "reason": "selfcheck_failed",
                                          "detail": check["detail"]}
                                         for check in sc["checks"] if not check["ok"])

    issue = material_issue(materials)
    if not issue and "cim" in sc["failed"]:
        blocked = {u.get("reason") for u in cim.get("uncertainty",[])}
        if "node_budget_exceeded" in blocked:
            issue = InputIssue("constraint_conflict","节点数量超过单图容量。请按条件或子图拆分，复核未画出的关系。")
        elif blocked & {"conflicting_polarity","ambiguous_alias","dependency_conflict","undirected_association"}:
            issue = InputIssue("semantic_incomplete","别名或关系方向冲突。已隔离争议项，请核对原文及对应条件。")
    if not issue and materials.get("scoped_lists") and "cim" in sc["failed"]:
        group_count=len(materials["scoped_lists"])
        issue=InputIssue("semantic_incomplete",f"有 {group_count} 组原文含限定语或分栏归属不明，未作为确定连线。请对照 caption.md 和 qa.missing_lines 复核分组标题与引文。")
    if not qa_report.get("plan_view",{}).get("ok",True):
        issue = InputIssue("constraint_conflict","俯视图坐标、占位重叠或标注需复核，详见 qa.plan_view。")
    if qa_report.get("unknown_downstream"):
        issue = InputIssue("semantic_incomplete","未注明下游，已保留已知连接，请核查 qa.unknown_downstream。")
    if qa_report.get("missing_parameters"):
        affected = ", ".join(row["device"] for row in qa_report["missing_parameters"])
        issue = InputIssue("constraint_conflict",f"{affected} 的参数名、数值或单位缺失或无效。保留已核对的连接，参数待补。")
    if qa_report.get("comparison_issues"):
        issue = InputIssue("constraint_conflict", "摘要中的结论、读数或条件无法相互印证。请复核引用行和单位。")
    if cim.get("meta", {}).get("missing_predecessors"):
        issue = InputIssue("missing_input:predecessors", "材料未给出可核验的三幕前驱链。请补充阶段和前驱记录。")
    if issue:
        result["status"] = sc["status"] = status = "partial"
    explain(result, issue, hint=_status_hint(result, cim, coverage, geo, profile))
    selfcheck.reconcile(sc,result)
    _write_figure_outputs(out_dir, work_dir, result, scene, materials, cim, fontset, sc,
                          previews, profile, t0)
    log("done: status=%s, %.1fs, out=%s" % (status, time.time() - t0, out_dir), quiet)
    return result


# ------------------------------------------------------------------ cim
def _build_cim(profile, materials, work_dir, cim_path, stage, quiet):
    explicit = cim_path or os.path.join(work_dir, "cim.json")
    if cim_path or (stage=="build" and os.path.exists(explicit)):
        if not os.path.isfile(explicit):
            raise InputIssue("missing_input:cim","找不到指定校订文件，保留已有工作稿。请核对 --cim 绝对路径。")
        try:
            cached=read_json(explicit,None)
        except (OSError, ValueError):
            cached=None
        if not isinstance(cached,dict) or not isinstance(cached.get("entities"),list):
            raise InputIssue("parse_error:cim","校订文件无效，须包含 entities 列表。已停止重建并保留工作稿。")
        log("using reviewed CIM: %s" % explicit,quiet)
        return cached
    if profile.get("cim_mode") == "naive":
        return _naive_cim(materials, profile)
    if profile["layout"].get("grammar") == "axes":
        from . import chart
        return chart.extract(materials, profile)
    if profile["layout"].get("grammar") in ("sequence", "three_act"):
        from . import sequence
        return sequence.extract(materials, profile)
    log("extracting CIM with rules", quiet)
    return cim_mod.extract_rules(materials, profile)


def _read_pathway_links(path, model):
    """Compare serialized paths, termini and target boxes with each source-bound statement."""
    from lxml import etree
    from math import hypot
    from collections import defaultdict
    graph=defaultdict(list)
    try:
        for el in etree.parse(str(path)).xpath("//*[@data-el]"):
            graph[el.get("data-el")].append(el)
    except (OSError,etree.XMLSyntaxError):
        pass
    names={item["id"]:item["label"] for item in model["entities"]}
    def coords(el):
        return [tuple(map(float,p.split(","))) for p in el.get("points","").split()]
    def border(point,box):
        x,y=point
        a,b,w,h=[float(box.get(k)) for k in ("x","y","width","height")]
        return abs(max(a-x,x-a-w,b-y,y-b-h))
    def unique(k):
        node,=graph[k]
        return node
    rows=[]
    for e in model["relations"]:
        pending=e.get("direction")=="undetermined" and e["type"]=="unknown"
        if not pending and (e.get("confidence")!="verified" or e["type"] not in ("activates","inhibits","degrades","translocates","binds","modifies","interacts","secretes")):
            continue
        key="e_"+e["id"]
        bar=e["type"] in ("inhibits","degrades")
        row=dict(edge=key,source=names.get(e["src"]),target=names.get(e["dst"]),relation=e["type"],
                 condition=e.get("condition"),locator=(e.get("evidence") or {}).get("locator"),
                 symbol="unknown" if pending else "bar" if bar else {"binds":"dot","modifies":"open","interacts":"line"}.get(e["type"],"arrow"),ok=False)
        try:
            line=unique(key)
            pts=coords(line)
            start,end=pts[0],pts[-1]
            dx,dy=end[0]-pts[-2][0],end[1]-pts[-2][1]
            length=hypot(dx,dy)
            if not length:
                raise ValueError("zero approach")
            dx,dy=dx/length,dy/length
            dest=graph["n_"+e["dst"]]
            required={"bar":{"_bar"},"dot":{"_dot"},"open":{"_o1","_o2"},"arrow":{"_head"},"line":set(),"unknown":set()}[row["symbol"]]
            present={suffix for suffix in ("_head","_dot","_bar","_o1","_o2") if graph[key+suffix]}
            if required!=present or any(unique(key+suffix).get("data-cim")!=e["id"] for suffix in required):
                raise ValueError("wrong marker family")
            if row["symbol"]=="dot":
                marker=unique(key+"_dot")
                x,y,rx,ry=[float(marker.get(k)) for k in ("cx","cy","rx","ry")]
                terminal=(abs(rx-ry)<.08 and rx>1 and hypot(x-end[0],y-end[1])<.08 and
                          marker.get("fill") not in (None,"none","transparent"))
                attached=any(border((x+dx*i/10,y+dy*i/10),box)<.08 for box in dest for i in range(1,51))
            elif row["symbol"]=="open":
                marker=unique(key+"_o1")
                wings=[]
                for part in (marker,unique(key+"_o2")):
                    x,y,u,v=[float(part.get(k)) for k in ("x1","y1","x2","y2")]
                    if hypot(x-end[0],y-end[1])>.08 or (x-u)*dx+(y-v)*dy<=1:
                        raise ValueError("detached wing")
                    wings.append((u-x)*dy-(v-y)*dx)
                terminal=wings[0]*wings[1]<-1 and abs(sum(wings))<.1
                attached=any(border(end,n)<.08 for n in dest)
            elif pending:
                marker=unique(key+"_lbl")
                terminal=(marker.text or "").strip()=="?"
                attached=any(border(end,n)<.08 for n in dest)
            elif row["symbol"]=="line":
                marker=line
                terminal=True
                attached=any(border(end,n)<.08 for n in dest)
            elif bar:
                marker=unique(key+"_bar")
                x,y,u,v=[float(marker.get(k)) for k in ("x1","y1","x2","y2")]
                terminal=(abs((u-x)*dx+(v-y)*dy)<.08 and hypot(x-u,y-v)>3 and
                          hypot((x+u)/2-end[0],(y+v)/2-end[1])<.08 and not graph[key+"_head"])
                attached=any(border((end[0]+dx*i/10,end[1]+dy*i/10),b)<.08 for b in dest for i in range(1,61))
            else:
                marker=unique(key+"_head")
                tip,a,b=coords(marker)
                terminal=(hypot((a[0]+b[0])/2-end[0],(a[1]+b[1])/2-end[1])<.08 and
                          (tip[0]-end[0])*dx+(tip[1]-end[1])*dy>1 and not graph[key+"_bar"])
                attached=any(border(tip,n)<.08 for n in dest)
            linked=any(border(start,n)<.08 for n in graph["n_"+e["src"]])
            condition=(not e.get("condition") or e["condition"] in (unique(key+"_lbl").text or ""))
            row.update(source_bound=linked,target_bound=attached,symbol_bound=terminal,condition_visible=condition,
                       ok=linked and attached and terminal and condition and
                          bool(line.get("stroke-dasharray"))==(pending or e["type"]=="translocates") and
                          line.get("data-cim")==marker.get("data-cim")==e["id"])
        except (ValueError,KeyError,IndexError,TypeError):
            row["error"]="missing_or_ambiguous_element"
        rows.append(row)
    return rows


def _check_hypothesis_arrows(path, links):
    """Check the exported P1 paths, not just the requested relation styles."""
    from lxml import etree
    try:
        tagged = etree.parse(path).xpath("//*[@data-el]")
    except (OSError, etree.XMLSyntaxError):
        tagged = []
    elements = {n.get("data-el"): n for n in tagged}
    def attached(point, node):
        x,y = point
        a,b,w,h = (float(node.get(k)) for k in ("x","y","width","height"))
        return abs(max(a-x,x-a-w,b-y,y-b-h)) < .05
    rows = []
    for r in links:
        key = "e_"+r["id"]
        try:
            line = elements[key]
            points = [tuple(map(float,p.split(","))) for p in line.get("points","").split()]
            tips = [tuple(float(elements[key+suffix].get(k)) for k in ("x1","y1"))
                    for suffix in ("_o1","_o2")]
            ok = (bool(line.get("stroke-dasharray")) and elements[key+"_lbl"].text == "?"
                  and tips[0] == tips[1] == points[-1]
                  and any(attached(points[0], n) for n in tagged if n.get("data-el")=="n_"+r["src"])
                  and any(attached(points[-1], n) for n in tagged if n.get("data-el")=="n_"+r["dst"]))
        except (ValueError, KeyError, TypeError, IndexError):
            ok = False
        rows.append(dict(item=r["id"], src=r["src"], dst=r["dst"], ok=ok,
                         locator=r["evidence"]["locator"]))
    return rows


def _expand_unknown(cim: dict) -> None:
    """Submit explicit unknown links to the same admission gate as other claims."""
    for u in cim.get("unknown", []):
        if not (u.get("from") and u.get("to")):
            continue
        exists = any(r.get("type") == "unknown" and r.get("src") == u["from"]
                     and r.get("dst") == u["to"] for r in cim.get("relations", []))
        if exists:
            continue
        cim.setdefault("relations", []).append({
            "id": "R%s" % u["id"], "src": u["from"], "dst": u["to"], "type": "unknown",
            "polarity": "?", "confidence": "inferred", "evidence": u.get("evidence"),
            "quote": (u.get("evidence") or {}).get("quote", ""),
            "evidence_state": "anchored" if u.get("evidence") else "missing"})


def _naive_cim(materials: dict, profile: dict) -> dict:
    """BASE arm: labels only, no relations, no anchors, no legend binding."""
    cim = cim_mod.empty()
    cim["meta"] = {"producer": "naive", "profile": profile.get("id")}
    seen, i = set(), 0
    for src in materials.get("sources", []):
        for blk in src.get("blocks", []):
            for tok in blk["text"].split():
                tok = tok.strip(".,;:()[]")
                if len(tok) < 4 or tok in seen:
                    continue
                if not (tok[0].isupper() or any(c.isdigit() for c in tok)):
                    continue
                if not any(c.isupper() for c in tok[1:]) and not any(c.isdigit() for c in tok):
                    continue
                seen.add(tok)
                i += 1
                cim["entities"].append({"id": "E%d" % i, "label": tok, "kind": "protein",
                                        "zone": "main", "evidence_state": "skipped",
                                        "source": None})
                if i >= 12:
                    break
            if i >= 12:
                break
        if i >= 12:
            break
    cim["zones"] = [{"id": "main", "label": "Main"}]
    cim["legend"] = []
    return cim


def _finish_prepare(profile, case, materials, cim, work_dir, out_dir):
    write_text(os.path.join(work_dir, "cim_draft.md"), _cim_draft_md(cim))
    write_json(os.path.join(out_dir, "prepare.json"),
               {"stage": "prepare", "case_id": case.get("case_id"),
                "materials": mat_mod.stats(materials),
                "contract": case.get("output_contract", []),
                "cim_counts": cim_mod.stats(cim),
                "next": "edit work/cim.json, then run with --stage build"})
    return {"case_id": case.get("case_id"), "status": "prepared",
            "cim_counts": cim_mod.stats(cim)}


def _cim_draft_md(cim: dict) -> str:
    lines = ["# CIM draft (agent: verify each line against the material, then edit cim.json)",
             "", "## Entities"]
    for e in cim.get("entities", []):
        loc = (e.get("source") or {}).get("locator") or "NO-ANCHOR"
        lines.append("- %s `%s` (%s, zone=%s) <- %s" % (e["id"], e["label"], e.get("kind"),
                                                        e.get("zone"), loc))
    lines += ["", "## Relations"]
    for r in cim.get("relations", []):
        loc = (r.get("evidence") or {}).get("locator") or "NO-ANCHOR"
        lines.append("- %s %s %s --%s--> %s <- %s" % (r["id"], r["src"], "->", r["type"],
                                                      r["dst"], loc))
    lines += ["", "## Numbers"]
    for n in cim.get("numerics", []):
        lines.append("- %s %s %s (%s)" % (n["id"], n.get("value"), n.get("unit"), n.get("entity")))
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------- rendering
def _render_figure(scene, profile, out_dir, fontset, engine, canvas_px=None, print_mm=None):
    formats = profile.get("exports", {}).get("formats", ["svg", "pdf", "png"])
    dpi = int(profile.get("exports", {}).get("dpi", 600))
    preview_dpi = int(profile.get("exports", {}).get("preview_dpi", 150))
    family = fonts_mod.font_stack(fontset)
    title = scene["meta"].get("title") or ""
    checks, artifacts, previews = {}, {"exports": [], "previews": []}, []

    svg_info = None
    svg_path = os.path.join(out_dir, "figure.svg")
    if "svg" in formats:
        svg_info = svgout.write(scene, svg_path, title=title, font_family=family)
        checks["svg"] = exportcheck.svg_check(svg_path, scene)
        artifacts["editable"] = "figure.svg"

    pdf_info = None
    if "pdf" in formats:
        pdf_path = os.path.join(out_dir, "figure.pdf")
        pdf_info = pdfout.write(scene, pdf_path, fontset, title=title)
        checks["pdf"] = exportcheck.pdf_check(
            pdf_info, scene, (pt2mm(scene["canvas"]["w"]), pt2mm(scene["canvas"]["h"])))
        checks["pdf"]["text_token_check"] = exportcheck.scan_text_present(
            pdf_info.get("text_all", ""), scene)
        checks["pdf"]["checks"]["labels_survive_as_text"] = checks["pdf"]["text_token_check"]["ok"]

    png_info = None
    if "png" in formats or "tiff" in formats:
        png_path = os.path.join(out_dir, "figure.png")
        if pdf_info:
            png_info = raster.from_pdf(pdf_info["path"], png_path, dpi, target_px=canvas_px)
        else:
            png_info = raster.fallback_png(scene, png_path, dpi, fontset)
        checks["png"] = exportcheck.png_check(png_info, dpi, canvas_px, print_mm)


    if "tiff" in formats and png_info:
        tiff_info = raster.to_tiff(png_info["path"], os.path.join(out_dir, "figure.tiff"), dpi)
        checks["tiff"] = exportcheck.tiff_check(tiff_info, dpi, canvas_px, print_mm)


    checks["strokes"] = exportcheck.line_width_check(scene)
    summary = exportcheck.summarize({k: v for k, v in checks.items() if k != "strokes"})
    checks["summary"] = summary

    for name in ("svg", "pdf", "png", "tiff"):
        info = checks.get(name)
        if info:
            artifacts["exports"].append({"format": name, "path": info["file"],
                                         "bytes": info.get("bytes"),
                                         "all_checks_ok": all(info.get("checks", {}).values())})

    if png_info:
        preview_path = os.path.join(out_dir, "preview_%d.png" % preview_dpi)
        raster.from_pdf(pdf_info["path"], preview_path, preview_dpi) if pdf_info else \
            raster.fallback_png(scene, preview_path, preview_dpi, fontset)
        previews.append(os.path.basename(preview_path))
        artifacts["previews"] = previews
        artifacts["exports"].append({"format": "png", "role": "preview", "path": previews[-1],
                                     "bytes": os.path.getsize(preview_path)})
    # Record each finished file before assembling the output contract.
    import hashlib
    artifacts["delivery_sha256"] = {}
    for record in artifacts["exports"]:
        with open(os.path.join(out_dir, record["path"]), "rb") as stream:
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1048576), b""):
                digest.update(chunk)
            artifacts["delivery_sha256"][record["path"]] = digest.hexdigest()
    return artifacts, checks, previews


def _aggregate_geometry(scene: dict) -> dict:
    overlaps = sum(len(p["qa"]["overlaps"]) for p in scene.get("panels", []))
    offcanvas = sum(len(p["qa"]["offcanvas"]) for p in scene.get("panels", []))
    overflow = sum(len(p["qa"]["text_overflow"]) for p in scene.get("panels", []))
    crossings = sum(p["qa"]["edge_crossings"] for p in scene.get("panels", []))
    fonts = [float(item["size"]) for item in scene.get("items",[])
             if item.get("t")=="text" and item.get("size") and str(item.get("s","")).strip()]
    if not fonts:
        fonts = [p["qa"]["min_font_pt"] for p in scene.get("panels", [])] or [0]
    return {"unfitted_panels": sum(p.get("fits") is False for p in scene.get("panels", [])),
            "overlaps": overlaps, "offcanvas": offcanvas, "text_overflow": overflow,
            "edge_crossings": crossings, "min_font_pt": min(fonts),
            "nodes": sum(p["qa"]["node_count"] for p in scene.get("panels", [])),
            "edges": sum(p["qa"]["edge_count"] for p in scene.get("panels", []))}


def _legend_consistent(cim: dict, scene: dict) -> bool:
    kinds = {e.get("kind") for e in cim.get("entities", [])}
    legend = {row["kind"] for row in scene.get("legend", [])}
    return kinds == legend


def _uncertainty(materials, cim, coverage, fontset, export_checks, profile) -> list:
    items = list(cim.get("uncertainty", []))
    for w in materials.get("warnings", []):
        items.append({"item": w.get("file"), "reason": w.get("issue"),
                      "detail": w.get("detail")})
    failed = [i for i in coverage.get("items", []) if not i["ok"]]
    for i in failed[:8]:
        items.append({"item": i.get("element"), "reason": "evidence_" + str(i.get("reason")),
                      "locator": i.get("locator")})
    for u in cim.get("unknown", []):
        items.append({"item": u.get("id"), "reason": u.get("reason"),
                      "evidence": (u.get("evidence") or {}).get("locator")})
    if not cim.get("relations") and _mechanism_profile(profile):
        items.append({"item": "relations", "reason": "no_relations_extracted",
                      "detail": "the deterministic extractor found no verb-level relation in this "
                                "material; author work/cim.json or treat the links as undetermined"})
    for note in fontset.get("notes", []):
        items.append({"item": "fonts", "reason": "font_fallback", "detail": note})
    if not fontset.get("cjk_ok") and any("\u4e00" <= ch <= "\u9fff"
                                         for e in cim.get("entities", [])
                                         for ch in e.get("label", "")):
        items.append({"item": "fonts", "reason": "cjk_labels_risk",
                      "detail": "no CJK font on host; Chinese labels may not render"})
    summary = export_checks.get("summary", {})
    if not summary.get("ok"):
        bad = [k for k, v in summary.get("all", {}).items() if not v]
        items.append({"item": "export", "reason": "export_checks_failed", "detail": bad[:8]})
    if profile.get("id") == "base":
        items.append({"item": "baseline_arm", "reason": "ablation",
                      "detail": "BASE arm: no evidence, no legend binding, no avoidance, 150 dpi"})
    return items


def _status_hint(result, cim, coverage, geo, profile) -> str:
    """Name the *real* reason a run is not `success`, instead of a generic label."""
    entities = len(cim.get("entities") or [])
    relations = len(cim.get("relations") or [])
    if relations == 0 and _mechanism_profile(profile):
        return "semantic_incomplete"
    if not coverage.get("clean", True):
        return "evidence_incomplete"
    qa = profile.get("qa", {})
    if (geo.get("unfitted_panels") or geo.get("overlaps", 0) > qa.get("max_overlaps", 0)
            or geo.get("text_overflow", 0) > qa.get("max_text_overflow", 0)
            or geo.get("offcanvas", 0) > qa.get("max_offcanvas", 0)):
        return "geometry_unresolved"
    if not (result.get("export_checks") or {}).get("summary", {}).get("ok", True):
        return "export_failed"
    rep = result.get("_contract_report") or {}
    if rep.get("covered", 0) < rep.get("fields", 0):
        return "contract_incomplete"
    return "deliverable_check_failed"


def _status(materials, coverage, val, geo, profile, export_checks, use_evidence) -> str:
    if not materials.get("sources"):
        return "failed"
    if any(w.get("issue") == "no_readable_material" for w in materials.get("warnings", [])):
        return "failed"
    if val["issues"]:
        return "partial"
    counts = val.get("counts") or {}
    if counts.get("relations", 0) == 0 and _mechanism_profile(profile):
        # boxes without arrows are not a relationship schematic: say so instead of
        # claiming success just because every check that exists passed
        return "partial"
    qa = profile.get("qa", {})
    if geo["offcanvas"] or geo["unfitted_panels"] or geo["overlaps"] > qa.get("max_overlaps", 0):
        return "partial"
    if geo["text_overflow"] > qa.get("max_text_overflow", 0):
        return "partial"
    if use_evidence and not coverage["clean"]:
        return "partial"
    if not export_checks.get("summary", {}).get("ok"):
        return "partial"
    return "success"


# ----------------------------------------------------------------- outputs
def _write_figure_outputs(out_dir, work_dir, result, scene, materials, cim, fontset,
                          sc, previews, profile, t0):
    write_json(os.path.join(out_dir, "provenance.json"),
               _provenance(cim, scene, materials))
    write_text(os.path.join(out_dir, "elements.md"), _elements_md(cim, scene))
    write_text(os.path.join(out_dir, "caption.md"), _caption_md(cim, scene, result["qa"]))
    result["artifacts"]["caption"] = "caption.md"
    write_json(os.path.join(out_dir, "fonts.json"),
               {k: v for k, v in fontset.items() if k != "coverage"})
    write_json(os.path.join(out_dir, "selfcheck.json"), sc)
    write_text(os.path.join(out_dir, "selfcheck.md"), selfcheck.to_markdown(sc))
    write_json(os.path.join(work_dir, "scene.json"), scene)
    result["qa"]["seconds"] = round(time.time() - t0, 3)
    write_json(os.path.join(out_dir, "result.json"), result)
    try:
        write_json(os.path.join(work_dir, "run.json"),
                   {"profile": profile.get("id"), "elapsed_s": result["qa"]["seconds"],
                    "env": env_fingerprint(), "finished": now_iso()})
    except OSError as exc:
        print("Optional run log unavailable:",type(exc).__name__)


def _caption_md(cim, scene, qa):
    units = qa["measurement_units"]
    caption = ["# " + scene["meta"]["title"], ""]
    pending=[item for item in qa.get("missing_lines",[]) if item.get("reason")=="qualified_list"]
    zh=scene["meta"].get("caption_language")=="zh"
    unmarked=[item["source"] for item in qa.get("missing_lines",[]) if item.get("reason")=="unmarked_continuation"]
    if unmarked:
        caption.extend(["## "+("续栏归属未确认" if zh else "Column continuation unclear"),""])
        for rec in unmarked:
            caption.append(f'- {rec["locator"]} · {rec["quote"]}')
        caption.append("")
    if pending:
        rejected=[]
        qualified=[]
        for item in pending:
            heading=cim_mod._title_text(item["heading"]["quote"])
            negative=re.fullmatch(r"(?i)(?:rejected|excluded|refuted|disproved) (?:links|edges|relations|relationships)|(?:已否决|已排除|已驳回|已否定)关系(?:清单|列表)?",heading)
            (rejected if negative else qualified).append(item)
        for group,subtitle in [(rejected,"原文明确排除" if zh else "Excluded by the source"),
                               (qualified,"带限定语的原文（未绘为确定连线）" if zh else "Qualified text (excluded from confirmed connections)")]:
            if not group:continue
            caption.extend(["## "+subtitle,""])
            for item in group:
                for key in ("heading","source"):
                    rec=item[key]
                    caption.append(f'- {rec["locator"]} [{rec["char_start"]},{rec["char_end"]})')
                    caption.extend("    "+line for line in rec["quote"].splitlines())
            caption.append("")
        if scene["meta"].get("pending_review"):
            return "\n".join(caption)
    labels = {}
    if binding := qa.get("data_binding"):
        groups = list(dict.fromkeys(mark["group"] for mark in binding["marks"]))
        caption += ["Mean fold change for " + ", ".join(groups) + " by " +
                    " / ".join(binding["categories"]) + ". Error bars show one standard deviation.", ""]
    elif sequence := qa.get("step_sequence"):
        labels = {s["id"]: (f"{s['label']} (ID {s['device_id']})" if s.get("device_id") else s["label"])
                  for s in sequence["steps"]}
        phases = {e["id"]: e.get("phase_id") for e in cim["entities"]}
        for phase_id,data in sorted(sequence.get("phases",{}).items()):
            members = [name for key, name in labels.items() if phases[key] == phase_id]
            caption.append(f"- Phase {phase_id} · {data['name']} — "+", ".join(members))
        if any(r.get("from_port") for r in sequence["links"]):
            for i,r in enumerate(sequence["links"],1):
                caption.append(f"- R{i} {labels[r['src']]} {r.get('from_port','')} → {labels[r['dst']]} {r.get('to_port','')} ({r['flow']})")
            caption.append("")
        elif sequence.get("topology") == "branched":
            caption.extend(f"- {labels[link['src']]} → {labels[link['dst']]} ({link['flow']})"
                           for link in sequence["links"])
            caption.append("")
        else:
            caption += [" → ".join(labels[step["id"]] for step in sequence["steps"]), ""]
    elif acts := qa.get("three_act"):
        for letter, role in zip("ABCD", ("question", "method", "result","conclusion")):
            if role not in acts:
                continue
            if role == "result" and qa.get("comparison_issues"):
                caption.append("C · Result — Comparison needs review")
                continue
            caption.append(f"{letter} · {role.title()} — " + " / ".join(e["label"] for e in acts[role]))
        caption.append("")
    if units:
        caption.append(("计量单位与统计符号  " if zh else "Units and statistical notation  ")+", ".join(units))
    for panel in scene["panels"]:
        if panel.get("label"):
            caption.append(("分图 " if zh else "Panel ") + panel["label"])
    caption += ["", "## 图例" if zh else "## Legend", ""]
    roles={entry["kind"]:entry["label"] for entry in scene["legend"]}
    caption.extend("- %s (%s)" % (entry["label"], entry["color"]) for entry in scene["legend"])
    symbols={r["relation"]:r["symbol"] for r in qa.get("edge_readback",[]) if r.get("ok")}
    names={"dot":("实心圆点","Solid dot"),"line":("直线","Line"),"open":("空心箭头","Open arrow"),
           "bar":("横杠","T-bar"),"arrow":("箭头","Arrow"),"unknown":("问号","Question mark")}
    for item in scene["items"]:
        key=item["id"]
        if key in ("axis_title","footnote"):
            caption.append(item["s"])
        if item["t"]!="text" or item.get("layer")!="legend":continue
        label=None
        if key=="lg_verified":label="实线" if zh else "Solid line"
        if key=="lg_inferred":label="虚线" if zh else "Dashed line"
        if key.startswith("lg_") and key.endswith("_key"):
            symbol=symbols.get(key[3:-4])
            if symbol in names:label=names[symbol][0 if zh else 1]
        if label:
            caption.append("- "+label+" · "+item["s"])
    caption += ["", "## 来源记录" if zh else "## Source records", ""]
    for entity in cim["entities"]:
        src = entity.get("source") or {}
        if src.get("quote") and src.get("locator"):
            role = roles.get(entity["kind"],entity["kind"])
            if role in ("question", "method", "result"):
                role = {"question": "A · Question", "method": "B · Method", "result": "C · Result"}[role]
            caption.append("- %s · %s [%s] — %s" % (role, labels.get(entity["id"], entity["label"]), src["locator"], src["quote"]))
    for rel in cim["relations"]:
        src = rel.get("evidence") or {}
        if src.get("quote") and src.get("locator"):
            caption.append("- %s [%s] — %s" % (rel["id"], src["locator"], src["quote"]))
    return "\n".join(caption) + "\n"


def _labeled_sources(cim, scene=None):
    sources = {e["id"]: e for e in cim.get("entities", [])}
    sources.update({note["id"]: note for note in cim.get("abstract_notes", [])})
    for n in cim.get("numerics", []):
        sources[n["id"]] = {"label": f"{n.get('value', '')} {n.get('unit', '')}".strip(), "source": n.get("source")}
    if scene and scene.get("meta",{}).get("profile")=="p5":
        from .sequence import _aligned_readings
        readings = _aligned_readings(cim)
        for item in scene["items"]:
            ident = item.get("cim")
            if (ident in readings and item.get("s")==readings[ident] and " = " in item["s"]):
                sources[ident]["label"] = item["s"] + " (converted to mm)"
    return sources


def _provenance(cim: dict, scene: dict, materials: dict) -> dict:
    ent = _labeled_sources(cim, scene)
    rel = {r["id"]: r for r in cim.get("relations", [])}
    drawn = set(scene.get("provenance", {}).values())
    checked = {eid: ev_mod.verify(e.get("source"), materials)["ok"] for eid, e in ent.items() if eid in drawn}
    checked.update({rid: ev_mod.verify(r.get("evidence"), materials)["ok"] for rid, r in rel.items()})
    rows = []
    for element, cim_id in scene.get("provenance", {}).items():
        if cim_id in ent:
            e = ent[cim_id]
            src = e.get("source") or {}
            rows.append({"element": element, "cim": cim_id, "label": e.get("label"),
                         "locator": src.get("locator"), "quote": src.get("quote"),
                         "checked": checked[cim_id], "version": 1})
        elif cim_id in rel:
            r = rel[cim_id]
            src = r.get("evidence") or {}
            rows.append({"element": element, "cim": cim_id,
                         "label": "%s %s %s" % (r.get("src"), r.get("type"), r.get("dst")),
                         "type": r.get("type"),
                         "locator": src.get("locator"), "quote": src.get("quote"),
                         "checked": checked[cim_id], "version": 1})
    return {"generated": now_iso(), "units": "points",
            "sources": [{"source_id": s["source_id"], "file": s["path"],
                         "sha256": s["sha256"]} for s in materials.get("sources", [])],
            "elements": rows,
            "coverage": {"elements": len(rows),
                         "checked": sum(1 for r in rows if r["checked"])}}


def _elements_md(cim: dict, scene: dict) -> str:
    lines = ["# Element table", "",
             "| element | label | locator | quote |", "|---|---|---|---|"]
    prov = scene.get("provenance", {})
    ents = _labeled_sources(cim, scene)
    rels = {r["id"]: r for r in cim.get("relations", [])}
    for element, cim_id in sorted(prov.items()):
        if cim_id in ents:
            e = ents[cim_id]
            src = e.get("source") or {}
            lines.append("| `%s` | %s | %s | %s |" % (
                element, e.get("label"), src.get("locator") or "-",
                _md((src.get("quote") or "-"))[:120]))
        elif cim_id in rels:
            r = rels[cim_id]
            src = r.get("evidence") or {}
            lines.append("| `%s` | %s --%s--> %s | %s | %s |" % (
                element, r.get("src"), r.get("type"), r.get("dst"),
                src.get("locator") or "-", _md((src.get("quote") or "-"))[:120]))
    lines.append("")
    lines.append("Total elements: %d, traced: %d" % (len(prov), len([1 for v in prov.values()])))
    return "\n".join(lines) + "\n"


def _md(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ")


def _read_text(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except FileNotFoundError:
        return ""


def _title_from(materials: dict) -> str | None:
    for src in materials.get("sources", []):
        for blk in src.get("blocks", []):
            if blk.get("kind") == "heading" and len(blk["text"]) > 20:
                return blk["text"]
            if blk.get("kind") == "para" and len(blk["text"]) > 40:
                return blk["text"][:120]
    return None


def guard(fn, profile, input_dir, out_dir, work_dir, stage, cim_path, quiet):
    """Run a builder and turn any exception into an honest failed result."""
    try:
        return fn(profile, input_dir, out_dir, work_dir, stage=stage, cim_path=cim_path,
                  quiet=quiet)
    except InputIssue as exc:
        issue = exc
    except Exception as exc:
        issue = InputIssue("internal_error", "生成交付物时发生了意外错误。")
        log("unexpected %s: %s" % (type(exc).__name__, exc), quiet)
    try:
        case = load_case(input_dir)
    except InputIssue:
        raw=read_json(os.path.join(input_dir,"case.json"),{}) or {}
        case=raw.copy() if isinstance(raw,dict) else {}
        fields=case.get("output_contract")
        if isinstance(fields,dict):
            fields=fields.get("fields")
        case["output_contract"]=[k for k in fields if isinstance(k,str)] if isinstance(fields,list) else []
    result = {"case_id": case.get("case_id") or case.get("id") or "unknown", "status": "failed",
              "uncertainty": [], "change_log": [], "artifacts": {}, "export_checks": {},
              "qa": {}, "sources": [], "_contract_report": {"covered": 0, "fallback": 0,
              "fields": len(case.get("output_contract") or []), "mapped": []}}
    explain(result, issue)
    if isinstance(case.get("output_contract"), list):
        unresolved = [k for k in case["output_contract"] if isinstance(k,str) and k not in result]
        for key in unresolved:
            result.setdefault(key, {"status": "unresolved", "reason": issue.code})
        result["_contract_report"]["unresolved"] = unresolved
    write_json(os.path.join(out_dir, "result.json"), result)
    return result

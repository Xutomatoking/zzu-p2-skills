"""Map deliverables by meaning. Fixed result keys always keep their original types."""
from __future__ import annotations

import re

from . import cim as cim_mod
from .util import pt2mm
from . import evidence

CORE_FIELDS = frozenset(("case_id","status","reason","reason_code","artifacts","sources",
                         "uncertainty","change_log","qa","export_checks","_contract_report"))
ALIASES = {
    "data_mapping":"data_mapping", "数据映射表":"data_mapping",
    "editable_source":"editable", "editable":"editable", "editable_file":"editable",
    "可编辑源文件":"editable","可编辑演示文件":"presentation","editable_presentation":"presentation",
    "exports":"export_files", "导出件":"export_files",
    "来源与修改记录":"source_history","source_and_change_log":"source_history",
    "渲染与版本记录":"render_history","render_and_version_log":"render_history",
    "页级证据映射":"slide_evidence","逐页证据映射":"slide_evidence",
    "slide_evidence":"slide_evidence","slide_evidence_mapping":"slide_evidence",
    "page_evidence_mapping":"slide_evidence","page_evidence":"slide_evidence",
    "evidence_mapping":"evidence_map","证据映射":"evidence_map",
    "来源与定位":"sources", "locator_table":"citations", "render_report":"export",
    "asset_ledger":"manifest","deliverable_manifest":"manifest","quality_gate":"quality",
    "复核记录":"quality","未决事项":"uncertainty","hand_off_note":"handoff",
    "figure_inventory":"inventory","可视证据链":"evidence_map",
}


def resolve(field):
    if field in CORE_FIELDS:
        return "core"
    key=re.sub(r"[\s-]+","_",field.strip().lower())
    if key in ALIASES:
        return ALIASES[key]
    if re.search(r"(?:页|slide|page).*?(?:证据|引文|evidence|citation)",key):
        return "slide_evidence"
    if re.search(r"可编辑.*(?:图稿|矢量|源件|文件)|^editable_",key):
        return "editable"
    return next((name for regex,name in HANDLERS if re.search(regex,field,re.I)),"fallback")


HANDLERS = [
    # (regex, handler name) - first match wins, so put specific before general
    ("图例|legend|颜色映射|色彩映射|color.mapping|编码|色系|配色|palette", "legend"),
    ("导出|export|格式|format|分辨率|dpi|合规|compliance|尺寸|size|检查", "export"),
    ("未确定|不确定|限制|局限|风险|limitation|uncertainty|risk|unknown", "uncertainty"),
    ("面板|panel|子图|分图", "panels"),
    ("引用|cite|citation|figure_ref|图表引用", "citations"),
    ("数值|数据|numeric|number|data|表格|(?<![a-z])table(?![a-z])", "numerics"),
    ("实体|关系|entity|relation|清单", "entities"),
    ("图稿|示意图|机制图|流程图|图形|figure|diagram|drawing|schematic|chart|图形摘要|摘要图", "figure"),
    ("大纲|outline|叙事|story|结构", "outline"),
    ("主张|claim|要点|key point|message", "claims"),
    ("讲稿|备注|备注稿|notes|speaker|script|讲解", "notes"),
    ("页|slide|页面", "slides"),
    ("摘要|结论|summary|conclusion|一句话|概述", "summary"),
    ("来源|证据|溯源|定位|locator|source|evidence|trace", "sources"),
]


def plan(fields: list[str]) -> list[dict]:
    return [{"field":f,"handler":resolve(f)} for f in fields]


def delivery_value(handler, artifacts, checks, sources, changes, field=None):
    if handler=="editable":
        path=artifacts.get("editable")
        key=re.sub(r"[\s-]+","_",(field or "").strip().lower())
        fmt=re.fullmatch(r"editable_(pptx?|svg|pdf|eps|xlsx|docx|ai|od[pg]|png|tiff?)",key)
        if fmt and not (isinstance(path,str) and path.lower().endswith("."+fmt[1])):
            return None
        return path
    if handler=="export_files" and field=="导出件":
        return {"files":artifacts.get("exports",[]),"checks":checks}
    if handler=="export_files":
        return artifacts.get("exports",[])
    if handler=="source_history":
        return {"sources":sources,"change_log":changes}
    if handler=="render_history":
        return {"editable":artifacts.get("editable"),"exports":artifacts.get("exports",[]),
                "previews":artifacts.get("previews",[]),"export_checks":checks,"change_log":changes}
    if handler=="manifest":
        return artifacts
    raise KeyError(handler)


DELIVERIES = {"editable","export_files","source_history","render_history","manifest"}


def _slide_map(ctx):
    slides=ctx["extra"].get("claims",[])
    total=ctx["qa"].get("deck",{}).get("slides",0)
    missing=[]
    if not total or len(slides)!=total:
        missing.append("page_count")
    for n,slide in enumerate(slides,1):
        anchor=slide.get("evidence") or {}
        if (slide.get("slide")!=n or not (anchor.get("quote") or "").strip()
                or not evidence.verify(anchor,ctx["materials"])["ok"]):
            missing.append(n)
    value={"case_id":ctx["case"].get("case_id") or ctx["case"].get("id") or "unknown","slides":slides}
    if missing:
        value["unresolved"]=missing
    return value


def field_is_nonempty(value) -> bool:
    if value in (None, "", [], {}):
        return False
    if isinstance(value, dict) and value.get("note", "").startswith("no items produced"):
        return True
    return True


def build(case: dict, cim: dict, scene: dict | None, artifacts: dict, export_checks: dict,
          qa: dict, materials: dict, status: str, uncertainty: list, change_log: list,
          extra: dict | None = None) -> dict:
    fields = case.get("output_contract") or []
    ctx = {"case": case, "cim": cim, "scene": scene, "artifacts": artifacts,
           "exports": export_checks, "qa": qa, "materials": materials,
           "status": status, "uncertainty": uncertainty, "extra": extra or {}}
    result={"case_id":case.get("case_id") or case.get("id") or "unknown",
            "status":status,"artifacts":artifacts,"export_checks":export_checks,"qa":qa,
            "sources":_h_sources(ctx),"uncertainty":uncertainty,"change_log":change_log}
    report={"fields":len(fields),"covered":0,"fallback":0,"mapped":[]}
    for row in plan(fields):
        field=row["field"]
        h=row["handler"]
        if "data_mapping" in (scene or {}):
            h={"图表":"figure","数据映射表":"data_mapping","统计标注":"chart_stats"}.get(field,h)
        if h=="evidence_map":
            h="slide_evidence" if "deck" in qa else "citations"
        valid=True
        try:
            if h=="core":
                # reason, reason_code and the contract report are completed by the caller.
                value=result.get(field)
            elif field in ctx["extra"]:
                h=field
                value=ctx["extra"][field]
            elif h in DELIVERIES:
                value=delivery_value(h,artifacts,export_checks,result["sources"],change_log,field)
                valid=bool(value)
                if h=="export_files":
                    valid=bool(artifacts.get("exports") and (field!="导出件" or export_checks))
                elif h=="render_history":
                    valid=bool(artifacts.get("exports") and export_checks and change_log)
                elif h=="source_history":
                    valid=bool(result["sources"] and change_log)
            elif h=="presentation":
                value={"editable":artifacts.get("editable"),"slides":ctx["extra"].get("slides"),
                       "outline":ctx["extra"].get("outline"),"notes":ctx["extra"].get("notes"),
                       "exports":artifacts.get("exports",[]),"template_report":artifacts.get("template_report")}
                valid=bool(value["editable"] and value["slides"] and value["outline"])
            elif h=="slide_evidence":
                value=_slide_map(ctx)
                valid=not value.get("unresolved")
            elif h=="quality":
                value={"qa":qa,"export_checks":export_checks}
            elif h=="handoff":
                value={"artifacts":artifacts,"change_log":change_log,"uncertainty":uncertainty}
            elif h=="inventory":
                value={"editable":artifacts.get("editable"),"figures":ctx["extra"].get("figure",[])}
            elif h=="fallback":
                value={"status":"unresolved","field":field}
                report["fallback"]+=1
                valid=False
            else:
                value=globals()["_h_"+h](ctx)
        except (KeyError,ValueError,TypeError,AttributeError,IndexError) as exc:
            value={"status":"unresolved","detail":str(exc)}
            valid=False
        if h=="editable" and not value:
            value={"status":"unresolved","field":field,"available":artifacts.get("editable")}
            valid=False
        if h=="slides" and re.fullmatch(r"slide[ _-]+count",field.strip(),re.I):
            value=(qa.get("deck") or {}).get("slides")
            valid=type(value) is int and value>0
        if h!="core":
            if value in (None,"",[],{}) and h not in ("uncertainty",):
                if h in ("panels","notes","claims","slides","outline","data_mapping","sources","editable","slide_evidence"):
                    valid=False
                value={"items":[],"note":"no items produced for this field",
                       "see":"uncertainty and change_log in this result"}
                report.setdefault("explicit_empty",[]).append(field)
            result[field]=value
        if valid:
            report["covered"]+=1
        else:
            report.setdefault("unresolved",[]).append(field)
            uncertainty.append({"reason":"contract_unresolved","field":field,
                **({"pages":value["unresolved"]} if isinstance(value,dict) and "unresolved" in value else {})})
        report["mapped"].append({"field":field,"handler":h})
    result["_contract_report"]=report
    if extra:
        result.update({k:v for k,v in extra.items() if k not in result and k not in CORE_FIELDS})
    return result


# ------------------------------------------------------------------ handlers
def _h_data_mapping(ctx):
    return ctx["scene"]["data_mapping"]


def _h_chart_stats(ctx):
    return [row for row in cim_mod.numerics_table(ctx["cim"]) if row["单位"] in ("n", "P")]


def _h_entities(ctx) -> dict:
    return {"count": len(ctx["cim"].get("entities", [])),
            "entities": cim_mod.entity_table(ctx["cim"]),
            "relations": cim_mod.relation_table(ctx["cim"])}


def _h_legend(ctx) -> dict:
    entities = ctx["cim"].get("entities", [])
    kinds = {}
    for e in entities:
        kinds.setdefault(e.get("kind"), 0)
        kinds[e.get("kind")] += 1
    legend = (ctx.get("scene") or {}).get("legend", [])
    return {"legend": legend,
            "counts_by_kind": kinds,
            "consistent": len(legend) == len(kinds),
            "rule": "one legend entry per entity kind; colour and shape come from the same "
                    "profile table used to draw the nodes"}


def _h_export(ctx) -> dict:
    return ctx["exports"]


def _h_uncertainty(ctx) -> list:
    items = list(ctx["uncertainty"])
    for u in ctx["cim"].get("unknown", []):
        items.append({"item": u.get("id"), "reason": u.get("reason"),
                      "evidence": (u.get("evidence") or {}).get("locator"),
                      "quote": (u.get("evidence") or {}).get("quote")})
    return items


def _h_panels(ctx) -> list:
    scene = ctx.get("scene") or {}
    return scene.get("panels", [])


def _h_citations(ctx) -> list:
    rows = []
    for r in ctx["cim"].get("relations", []):
        ev = r.get("evidence") or {}
        rows.append({"relation": r["id"], "locator": ev.get("locator"),
                     "quote": ev.get("quote")})
    if rows:
        return rows
    # deck cases: a citation is the slide -> figure/quote mapping
    for claim in (ctx.get("extra") or {}).get("claims", []):
        ev = claim.get("evidence") or {}
        rows.append({"slide": claim.get("slide"), "figure": ev.get("figure"),
                     "locator": ev.get("locator"), "quote": ev.get("quote")})
    return rows


def _h_numerics(ctx) -> dict:
    return {"count": len(ctx["cim"].get("numerics", [])),
            "rows": cim_mod.numerics_table(ctx["cim"])}


def _h_figure(ctx) -> dict:
    scene = ctx.get("scene") or {}
    canvas = scene.get("canvas", {})
    return {"editable_source": ctx["artifacts"].get("editable"),
            "exports": ctx["artifacts"].get("exports", []),
            "previews": ctx["artifacts"].get("previews", []),
            "size_mm": [round(pt2mm(canvas.get("w", 0)), 1), round(pt2mm(canvas.get("h", 0)), 1)]
            if canvas else None,
            "dpi": canvas.get("dpi"),
            "element_count": len(scene.get("items", [])),
            "editable_text_elements": sum(1 for i in scene.get("items", []) if i["t"] == "text")}


def _h_outline(ctx) -> list:
    return (ctx.get("extra") or {}).get("outline", [])


def _h_claims(ctx) -> list:
    return (ctx.get("extra") or {}).get("claims", [])


def _h_notes(ctx) -> dict:
    return (ctx.get("extra") or {}).get("notes", {})


def _h_slides(ctx) -> dict:
    return (ctx.get("extra") or {}).get("slides", {})


def _h_summary(ctx) -> str:
    c = ctx["cim"]
    n=len(c.get("entities",[]))
    edges=c.get("relations",[])
    verified=sum(r.get("confidence")=="verified" for r in edges)
    if ctx.get("qa",{}).get("deck"):
        return "%s slides. Check per-slide evidence and uncertainty." % ctx["qa"]["deck"].get("slides","?")
    return "%d entities, %d relations (%d verified), %d numeric values." % (n,len(edges),verified,len(c.get("numerics",[])))


def _h_sources(ctx) -> list:
    out = []
    for src in ctx["materials"].get("sources", []):
        out.append({"source_id": src["source_id"], "file": src["path"], "kind": src["kind"],
                    "sha256": src.get("sha256"), "blocks": len(src.get("blocks", [])),
                    "chars": src.get("char_count")})
    return out

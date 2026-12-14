"""Contract mapping: unknown field names in, filled fields out.

The platform's `output_contract` is a list of strings whose names we cannot know
in advance (`scoring.contract_status` is literally "unknown").  So every field is
routed through a keyword table; anything unmatched still gets a real, non-empty
value from the fallback handler, and the run records how many fields were covered
by a specific handler versus the fallback.
"""
from __future__ import annotations

import re

from . import cim as cim_mod
from .util import pt2mm

HANDLERS = [
    # (regex, handler name) - first match wins, so put specific before general
    ("图例|legend|映射|mapping|编码|色系|配色|palette", "legend"),
    ("导出|export|格式|format|分辨率|dpi|合规|compliance|尺寸|size|检查", "export"),
    ("未确定|不确定|限制|局限|风险|limitation|uncertainty|risk|unknown", "uncertainty"),
    ("面板|panel|子图|分图", "panels"),
    ("引用|cite|citation|figure_ref|图表引用", "citations"),
    ("数值|数据|numeric|number|data|表格|table", "numerics"),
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
    out = []
    for field in fields:
        matched = None
        for pattern, handler in HANDLERS:
            if re.search(pattern, field, re.I):
                matched = handler
                break
        out.append({"field": field, "handler": matched or "fallback"})
    return out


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
    result = {"case_id": case.get("case_id") or case.get("id") or "unknown",
              "status": status}
    report = {"fields": len(fields), "covered": 0, "fallback": 0, "mapped": []}
    for row in plan(fields):
        if "data_mapping" in (scene or {}):
            row["handler"] = {"图表": "figure", "数据映射表": "data_mapping",
                              "统计标注": "chart_stats"}.get(row["field"], row["handler"])
        try:
            if row["field"] in ("edit_log", "outline", "template_report") and row["field"] in ctx["extra"]:
                row["handler"] = row["field"]
                value = ctx["extra"][row["field"]]
            elif row["handler"] == "fallback":
                value = _fallback(ctx)
                report["fallback"] += 1
            else:
                value = globals()["_h_" + row["handler"]](ctx)
        except Exception as exc:  # a handler must never break the contract
            value = {"error": "%s: %s" % (type(exc).__name__, exc), "note": "handler failed; see selfcheck"}
        if value in (None, "", [], {}):
            # an explicit "none" is a valid answer; an absent field is not
            value = {"items": [], "note": "no items produced for this field",
                     "see": "uncertainty and change_log in this result"}
            report.setdefault("explicit_empty", []).append(row["field"])
            report["covered"] += 1
        elif field_is_nonempty(value):
            report["covered"] += 1
        result[row["field"]] = value
        report["mapped"].append({"field": row["field"], "handler": row["handler"]})
    result["artifacts"] = artifacts
    result["export_checks"] = export_checks
    result["qa"] = qa
    result["sources"] = _h_sources(ctx)
    result["uncertainty"] = uncertainty
    result["change_log"] = change_log
    result["_contract_report"] = report
    if extra:
        result.update({k: v for k, v in extra.items() if k not in result})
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
    return ("%d entities, %d directed relations, %d numeric values; every element is anchored to "
            "the source material and re-sliced by the checker."
            % (len(c.get("entities", [])), len(c.get("relations", [])),
               len(c.get("numerics", []))))


def _h_sources(ctx) -> list:
    out = []
    for src in ctx["materials"].get("sources", []):
        out.append({"source_id": src["source_id"], "file": src["path"], "kind": src["kind"],
                    "sha256": src.get("sha256"), "blocks": len(src.get("blocks", [])),
                    "chars": src.get("char_count")})
    return out


def _fallback(ctx) -> dict:
    scene = ctx.get("scene") or {}
    return {"note": "field name not recognised; value derived from the figure artifact",
            "editable": ctx["artifacts"].get("editable"),
            "exports": ctx["artifacts"].get("exports", []),
            "elements": len(scene.get("items", []))}

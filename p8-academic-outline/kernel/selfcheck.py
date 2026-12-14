"""Self-check: five blocks, machine verdicts, one JSON + one markdown report.

Nothing here is advisory.  If a block fails, the run is `partial` (or `failed` for
input problems) and the failing items are copied into `uncertainty` so the reader
sees the same defect in result.json.
"""
from __future__ import annotations

import json

from . import evidence as ev_mod


def build(result: dict, ctx: dict) -> dict:
    profile = ctx["profile"]
    qa = profile.get("qa", {})
    checks = []

    checks.append(_contract_block(result))
    checks.append(_evidence_block(ctx))
    checks.append(_cim_block(ctx))
    checks.append(_geometry_block(ctx, qa))
    checks.append(_export_block(ctx, result))
    checks.append(_determinism_block(ctx))

    failed = [c for c in checks if not c["ok"]]
    blocking = [c for c in failed if c.get("blocking", True)]
    report = {
        "profile": profile.get("id"),
        "case_id": result.get("case_id"),
        "status": result.get("status"),
        "checks": checks,
        "failed": [c["name"] for c in failed],
        "would_block_release": [c["name"] for c in blocking],
        "ok": not blocking,
        "summary": "%d/%d blocks passed" % (len(checks) - len(failed), len(checks)),
    }
    return report


def reconcile(report, result):
    """A technically valid file may still omit a requested source, fact or edit."""
    report["status"]=result["status"]
    if result["status"]!="success" and not report["would_block_release"]:
        detail={"reason_code":result.get("reason_code"),"reason":result.get("reason")}
        report["checks"].append(_block("delivery",False,detail))
        report["failed"].append("delivery")
        report["would_block_release"].append("delivery")
        report["ok"]=False
        n=len(report["checks"])
        report["summary"]="%d/%d blocks passed" % (n-len(report["failed"]),n)


def _block(name, ok, detail, blocking=True):
    return {"name": name, "ok": bool(ok), "blocking": blocking, "detail": detail}


def _contract_block(result: dict) -> dict:
    report = result.get("_contract_report", {})
    fields = report.get("fields", 0)
    covered = report.get("covered", 0)
    empty = [row["field"] for row in report.get("mapped", [])
             if row.get("handler")!="core" and result.get(row["field"]) in (None, "", [], {})]
    return _block("contract", covered == fields and not empty,
                  {"fields": fields, "covered": covered, "fallback": report.get("fallback"),
                   "empty_fields": empty})


def _evidence_block(ctx: dict) -> dict:
    cov = ctx["evidence_coverage"]
    unknown = ctx["cim"].get("unknown", [])
    detail = {"checked": cov["checked"], "passed": cov["passed"],
              "failed": cov["failed"], "pass_rate": cov["pass_rate"],
              "unknown_relations_marked": len(unknown)}
    if not cov["checked"]:
        detail["note"] = "no anchors attached (BASE arm or material without text layer)"
        return _block("evidence", False, detail, blocking=ctx.get("evidence_required", True))
    failures = [i for i in cov["items"] if not i["ok"]]
    detail["failure_examples"] = failures[:5]
    return _block("evidence", cov["clean"], detail)


def _cim_block(ctx: dict) -> dict:
    val = ctx["cim_validation"]
    return _block("cim", val["ok"], {"issues": val["issues"][:10],
                                     "warnings": val["warnings"][:10],
                                     "counts": val["counts"]})


def _geometry_block(ctx: dict, qa: dict) -> dict:
    agg = ctx["geometry"]
    problems = []
    if agg.get("unfitted_panels"):
        problems.append("unfitted_panels=%d" % agg["unfitted_panels"])
    if agg["overlaps"] > qa.get("max_overlaps", 0):
        problems.append("overlaps=%d" % agg["overlaps"])
    if agg["text_overflow"] > qa.get("max_text_overflow", 0):
        problems.append("text_overflow=%d" % agg["text_overflow"])
    if agg["offcanvas"] > qa.get("max_offcanvas", 0):
        problems.append("offcanvas=%d" % agg["offcanvas"])
    if agg["min_font_pt"] < qa.get("min_font_pt", 5.0):
        problems.append("min_font_pt=%.2f" % agg["min_font_pt"])
    if agg["edge_crossings"] > qa.get("max_edge_crossings", 8):
        problems.append("edge_crossings=%d" % agg["edge_crossings"])
    return _block("geometry", not problems,
                  {"problems": problems, "metrics": agg}, blocking=True)


def _export_block(ctx: dict, result: dict) -> dict:
    checks = result.get("export_checks", {})
    summary = checks.get("summary", {})
    present = [name for name in ("svg", "pdf", "png", "tiff") if name in checks]
    required = [f for f in ctx["profile"].get("exports", {}).get("formats", ["svg", "pdf", "png"])]
    missing = [f for f in required if f not in checks or not checks.get(f)]
    ok = summary.get("ok", False) and not missing
    return _block("export", ok, {"formats_required": required, "formats_present": present,
                                 "missing": missing, "checks": summary.get("all", {}),
                                 "passed": summary.get("passed"), "total": summary.get("total")})


def _determinism_block(ctx: dict) -> dict:
    a = json.dumps(ctx["scene_a"], sort_keys=True, ensure_ascii=False)
    b = json.dumps(ctx["scene_b"], sort_keys=True, ensure_ascii=False)
    return _block("determinism", a == b,
                  {"scene_sha": _sha(a), "rebuilt_sha": _sha(b),
                   "stable_ids": ctx["scene_a"].get("meta", {}).get("profile") is not None})


def _sha(text: str) -> str:
    import hashlib
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def to_markdown(report: dict) -> str:
    lines = ["# Self-check report", "",
             "| block | verdict | detail |", "|---|---|---|"]
    for c in report["checks"]:
        detail = c["detail"]
        if c["name"] == "delivery":
            txt = str(detail.get("reason") or detail.get("reason_code")).replace("|","/").replace("\n"," ")
        elif c["name"] == "contract":
            txt = "fields %s/%s, fallback %s" % (detail.get("covered"), detail.get("fields"),
                                                 detail.get("fallback"))
        elif c["name"] == "evidence":
            txt = "quotes re-sliced %s/%s (%.0f%%)%s" % (
                detail.get("passed"), detail.get("checked"),
                100 * (detail.get("pass_rate") or 0),
                "" if detail.get("unknown_relations_marked") is None
                else ", %d undetermined links marked" % detail["unknown_relations_marked"])
        elif c["name"] == "cim":
            counts = detail.get("counts", {})
            txt = "%d entities / %d relations / %d numerics, %d issues" % (
                counts.get("entities", 0), counts.get("relations", 0),
                counts.get("numerics", 0), len(detail.get("issues", [])))
        elif c["name"] == "geometry":
            m = detail.get("metrics", {})
            txt = "overlaps %s, overflow %s, offcanvas %s, crossings %s, min font %s pt" % (
                m.get("overlaps"), m.get("text_overflow"), m.get("offcanvas"),
                m.get("edge_crossings"), m.get("min_font_pt"))
        elif c["name"] == "export":
            txt = "%s/%s export checks passed; missing %s" % (
                detail.get("passed"), detail.get("total"), detail.get("missing") or "none")
        else:
            txt = "scene rebuild identical: %s" % detail.get("scene_sha")
        lines.append("| %s | %s | %s |" % (c["name"], "PASS" if c["ok"] else "FAIL", txt))
    lines += ["", "**Verdict**: %s — %s" % ("PASS" if report["ok"] else "BLOCKED",
                                            report["summary"]), ""]
    return "\n".join(lines)

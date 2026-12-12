"""A/B measurement on the same fixture with each arm's configured exports.

Three arms are supported:
  * ``base``   - the naive pipeline (labels only, fixed grid, no evidence,
                 no legend binding, 150 dpi) - a controlled ablation of the skill;
  * ``auto``   - the skill's deterministic rule extractor;
  * ``agent``  - the skill with an agent-authored CIM/deck spec.

Every metric is computed from the run's own artifacts; nothing is self-reported.
"""
from __future__ import annotations

import os
import re

from .util import read_json


def _norm(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (label or "").lower())


def score_figure(out_dir: str, gold: dict, work_dir: str) -> dict:
    res = read_json(os.path.join(out_dir, "result.json"), {}) or {}
    cim = read_json(os.path.join(work_dir, "cim.json"), {}) or {}
    prov = read_json(os.path.join(out_dir, "provenance.json"), {}) or {}
    sc = read_json(os.path.join(out_dir, "selfcheck.json"), {}) or {}
    run = read_json(os.path.join(work_dir, "run.json"), {}) or {}

    drawn = {_norm(e.get("label")): e for e in cim.get("entities", [])}
    gold_ent = [_norm(e["label"]) for e in gold.get("entities", [])]
    hit = sum(1 for g in gold_ent if g in drawn)
    entity_recall = round(hit / max(1, len(gold_ent)), 3)

    label_of = {e["id"]: _norm(e.get("label")) for e in cim.get("entities", [])}
    got_rel = set()
    for r in cim.get("relations", []):
        got_rel.add((label_of.get(r["src"], ""), label_of.get(r["dst"], ""), r.get("type")))
    gold_rel = set()
    id_to_label = {e["id"]: _norm(e["label"]) for e in gold.get("entities", [])}
    for r in gold.get("relations", []):
        gold_rel.add((id_to_label.get(r["src"], _norm(r["src"])),
                      id_to_label.get(r["dst"], _norm(r["dst"])), r.get("type")))
    rel_hit = len(got_rel & gold_rel)
    rel_precision = round(rel_hit / max(1, len(got_rel)), 3)
    rel_recall = round(rel_hit / max(1, len(gold_rel)), 3)

    got_num = {(n.get("value"), n.get("unit")) for n in cim.get("numerics", [])}
    gold_num = {(n["value"], n["unit"]) for n in gold.get("numerics", [])}
    num_hit = len(got_num & gold_num)
    numeric = round(num_hit / max(1, len(gold_num)), 3)

    elements = prov.get("elements", [])
    traced = [e for e in elements if e.get("checked") and e.get("quote")]
    traceability = round(len(traced) / max(1, len(elements)), 3)

    qa = res.get("qa", {}).get("geometry", {})
    geometry_defects = (qa.get("overlaps", 0) + qa.get("text_overflow", 0) +
                        qa.get("offcanvas", 0))
    checks = res.get("export_checks", {}).get("summary", {})
    export_passed, export_total = checks.get("passed", 0), checks.get("total", 0)
    svg = res.get("export_checks", {}).get("svg", {})
    editable = svg.get("text_editable_ratio", 0.0)

    contract = res.get("_contract_report", {})
    coverage = round(contract.get("covered", 0) / max(1, contract.get("fields", 1)), 3)

    manual = 0
    manual += len(gold_ent) - hit
    manual += len(gold_rel) - rel_hit
    manual += 1 if geometry_defects else 0
    manual += (export_total - export_passed)
    manual += 1 if traceability < 0.95 else 0
    manual += 0 if contract.get("fallback", 0) == 0 else 1

    return {
        "contract_coverage": coverage,
        "traceability": traceability,
        "entity_recall": entity_recall,
        "relation_precision": rel_precision,
        "relation_recall": rel_recall,
        "numeric_fidelity": numeric,
        "geometry_defects": geometry_defects,
        "export_passed": export_passed,
        "export_total": export_total,
        "editable_ratio": editable,
        "runtime_s": run.get("elapsed_s"),
        "manual_fixes": manual,
        "status": res.get("status"),
        "selfcheck_ok": bool(sc.get("ok")),
        "legend_consistent": bool(res.get("qa", {}).get("legend_consistent")),
    }


def score_deck(out_dir: str, gold: dict, work_dir: str) -> dict:
    res = read_json(os.path.join(out_dir, "result.json"), {}) or {}
    sc = read_json(os.path.join(out_dir, "selfcheck.json"), {}) or {}
    run = read_json(os.path.join(work_dir, "run.json"), {}) or {}
    notes = read_json(os.path.join(out_dir, "slide_evidence.json"), {}) or {}
    slides = notes.get("slides", [])
    evidence_rows = res.get("export_checks", {}).get("evidence", {}).get("rows", [])
    evidence_ok = sum(bool(row.get("ok")) for row in evidence_rows)
    evidence = round(evidence_ok / max(1, len(slides)), 3)

    contrat = res.get("_contract_report", {})
    coverage = round(contrat.get("covered", 0) / max(1, contrat.get("fields", 1)), 3)
    checks = res.get("qa", {}).get("checks", {})
    export_flags = []
    for block in checks.values():
        if isinstance(block, dict):
            export_flags.extend(bool(v) for v in block.values())
    export_passed = sum(1 for f in export_flags if f)
    export_total = len(export_flags)

    deck = res.get("qa", {}).get("deck", {})
    want_slides = gold.get("slides")
    want_min = gold.get("minutes")
    structure = (deck.get("slides") == want_slides and
                 abs(float(deck.get("minutes") or 0) - float(want_min or 0)) <= 0.6)
    must = gold.get("must_cite", [])
    found = set()
    for s, checked in zip(slides, evidence_rows):
        if not checked.get("ok"):
            continue
        blob = (s.get("evidence", {}).get("quote") or "").lower()
        for key in must:
            if key.lower() in blob:
                found.add(key)
    cited = len(found)
    must_cite = len(must)

    manual = 0
    manual += len(slides) - evidence_ok
    manual += 0 if structure else 1
    manual += max(0, must_cite - cited)
    manual += (export_total - export_passed)
    manual += 0 if contrat.get("fallback", 0) == 0 else 1
    return {
        "contract_coverage": coverage,
        "slide_evidence": evidence,
        "structure_ok": structure,
        "must_cite_hit": cited,
        "must_cite_total": must_cite,
        "export_passed": export_passed,
        "export_total": export_total,
        "runtime_s": run.get("elapsed_s"),
        "manual_fixes": manual,
        "status": res.get("status"),
        "selfcheck_ok": bool(sc.get("ok")),
    }


def compare(rows: dict) -> dict:
    """Return each non-baseline arm's measurements minus the baseline values."""
    arms = list(rows)
    if not arms:
        return {}
    base = rows[arms[0]]
    out = {}
    for arm in arms[1:]:
        delta = {}
        for key, value in rows[arm].items():
            if isinstance(value, (int, float)) and isinstance(base.get(key), (int, float)):
                delta[key] = round(float(value) - float(base[key]), 3)
        out[arm] = delta
    return out


TASK_METRICS = {
    "p1": ("relation_recall", "金标准关系召回率"),
    "p2": ("numeric_fidelity", "数值与单位匹配率"),
    "p3": ("relation_recall", "金标准关系召回率"),
    "p4": ("relation_recall", "路线连接召回率"),
    "p5": ("relation_recall", "叙事连接召回率"),
    "p6": ("must_cite_hit", "引文中命中的必引项数"),
    "p7": ("edits_applied", "满足的原稿编辑指令数"),
    "p8": ("anchored_backup_answers", "有定位引文的备答数"),
    "p9": ("requested_layouts_used", "实际使用指定版式的页数"),
}


def to_markdown(task, rows, deltas):
    figure = "traceability" in next(iter(rows.values()))
    coverage = "traceability" if figure else "slide_evidence"
    label = "图元引文溯源率" if figure else "逐页引文重切覆盖率"
    lines = [f"# {task.upper()} 自建示例 A/B 实测", "",
             f"在仓库根目录运行 `python tools/ab.py`。本表取自 `ab/report.json` 的 "
             f"`rows.{task}` 和 `deltas.{task}`。各组使用同一个 `fixtures/{task}`。", "",
             ("BASE 使用标签与固定网格，只导出低分辨率位图。规则组从材料抽取模型并导出图稿。"
              if figure else "BASE 按句分配页面，关闭证据卡。本包按任务配置生成或编辑幻灯片。")]
    if len(rows) > 2:
        lines.append("Agent 组另读随 fixture 提供的人工模型，同样执行证据与导出检查。")
    lines += ["", ("人工返修动作数是代理计数。每个漏掉的金标准实体或关系、每个失败导出检查各计一项。"
                   "几何缺陷、溯源率低于 95%、契约回退各至多计一项。"
                   if figure else "人工返修动作数是代理计数。缺证据的页面、引文缺失的必引项、失败的导出检查逐项计数，"
                   "页数或时长偏差及契约回退各至多计一项。"),
              "本次未观察人工编辑过程。", ""]
    base, *arms = rows
    measurements = [(coverage, label), TASK_METRICS[task], ("manual_fixes", "人工返修动作数")]
    for arm in arms:
        lines += [f"## {arm}", "",
                  f"{label}（BASE → {arm}）为 {rows[base][coverage]:.3f} → {rows[arm][coverage]:.3f}。",
                  "", f"| 指标 | {base} | {arm} | Δ（本组减 BASE） |", "|---|---:|---:|---:|"]
        for key, name in measurements:
            ratio = key in ("traceability", "slide_evidence", "relation_recall", "numeric_fidelity")
            fmt = ".3f" if ratio else ".0f"
            lines.append(f"| {name} | {rows[base][key]:{fmt}} | {rows[arm][key]:{fmt}} | "
                         f"{deltas[arm][key]:+{fmt}} |")
        lines.append("")
    return "\n".join(lines)



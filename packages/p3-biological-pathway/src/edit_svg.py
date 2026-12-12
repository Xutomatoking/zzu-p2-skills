"""Apply explicit field edits to a supplied SVG and verify untouched content."""
import argparse
import hashlib
import io
import re
import json
import tempfile
import shutil
import subprocess
import sys
import uuid
from types import SimpleNamespace
from pathlib import Path

from lxml import etree
from figure_exports import export

# Standalone package or source-tree development copy.
for parent in Path(__file__).resolve().parents:
    if (parent / "kernel" / "contract.py").is_file():
        sys.path.insert(0, str(parent))
        break


def canonical(tree):
    return etree.tostring(tree, method="c14n", with_comments=True)


def element(tree, edit):
    selectors = [key for key in ("id", "data-el", "text", "match") if key in edit]
    if len(selectors) != 1:
        raise ValueError("use one unique selector: id, data-el, text or match")
    key, = selectors
    if key == "text":
        matches = tree.xpath("//*[local-name()='text' or local-name()='tspan'][not(*) and text()=$s]",
                             s=edit[key])
    elif key == "match":
        criteria = edit[key]
        if not isinstance(criteria, dict) or not criteria.get("tag"):
            raise ValueError("match requires an SVG tag and its identifying attributes")
        matches = [node for node in tree.iter() if isinstance(node.tag, str)
                   and etree.QName(node).localname == criteria["tag"]
                   and all(node.get(k) == v for k,v in criteria.items() if k != "tag")]
    else:
        matches = tree.xpath(f"//*[@{key}=$s]", s=edit[key])
    if len(matches) != 1:
        raise ValueError(f"selector {key}={edit[key]!r} matched {len(matches)} elements")
    return matches[0]


def assign(node, field, value):
    if field == "#text":
        if len(node) or etree.QName(node).localname not in {"text", "tspan", "title", "desc"}:
            raise ValueError("text edit needs a single text node; select its tspan if appropriate")
        node.text = value
    elif value is None:
        node.attrib.pop(field, None)
    else:
        node.set(field, value)


def validate_svg(tree):
    if tree.getroot().tag != "{http://www.w3.org/2000/svg}svg" or tree.docinfo.doctype:
        raise ValueError("A standalone SVG without a DTD is required")
    for node in tree.iter():
        if not isinstance(node.tag, str):
            continue
        tag = etree.QName(node).localname.lower()
        if tag in {"script", "foreignobject", "iframe", "animate", "set", "animatetransform"}:
            raise ValueError("The editor requires a static SVG")
        for key, value in node.attrib.items():
            name = etree.QName(key).localname.lower()
            if name.startswith("on") or (name in {"href", "base"} and not value.startswith("#")):
                raise ValueError("External resources and active content are unsupported")
        style = " ".join(node.attrib.values()) + (" " + (node.text or "") if tag == "style" else "")
        if "@import" in style.lower() or any(not url.strip(" '\"").startswith("#")
                for url in re.findall(r"url\s*\((.*?)\)", style, re.I)):
            raise ValueError("External CSS resources are unsupported")


def check_marker_targets(tree):
    """An unresolved or mistyped marker reference silently removes an arrowhead."""
    ids = {}
    for node in tree.xpath("//*[@id]"):
        ids.setdefault(node.get("id"), []).append(node)
    marker = re.compile(r"(?:^|[;{])\s*marker(?:-start|-mid|-end)?\s*:\s*([^;}]+)", re.I)
    for node in tree.iter():
        if not isinstance(node.tag, str):
            continue
        values = [node.get(key, "") for key in ("marker", "marker-start", "marker-mid", "marker-end")]
        values.extend(marker.findall(node.get("style", "")))
        if etree.QName(node).localname == "style":
            values.extend(marker.findall(node.text or ""))
        for value in values:
            for target in re.findall(r"""url\(\s*['"]?#([^\s)'"]+)['"]?\s*\)""", value, re.I):
                matches = ids.get(target, [])
                if len(matches) != 1 or matches[0].tag != "{http://www.w3.org/2000/svg}marker":
                    raise ValueError(f"Arrowhead reference #{target} requires one SVG marker")


def verify_evidence(reference, material_dir):
    rel = Path(reference["file"])
    path = (material_dir / rel).resolve()
    if rel.is_absolute() or not path.is_relative_to(material_dir.resolve()):
        raise ValueError("Reference a material file inside the plan directory")
    raw = path.read_bytes()
    lines = raw.decode("utf-8-sig").splitlines()
    line = reference["line"]
    quote = reference["quote"]
    if not isinstance(line, int) or not 1 <= line <= len(lines) or not isinstance(quote, str) or not quote.strip():
        raise ValueError("Evidence requires a valid 1-based line number and a nonempty quote")
    start = lines[line - 1].find(quote)
    if start < 0:
        raise ValueError(f"Quote differs from {rel}:{line}")
    return dict(reference, sha256=hashlib.sha256(raw).hexdigest(), char_start=start,
                char_end=start+len(quote), checked=True)


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def publish(stage, out):
    """Install the manifest last. Remove obsolete products of a prior revision."""
    manifest = out / "result.json"
    previous = json.loads(manifest.read_text(encoding="utf-8-sig")) if manifest.is_file() else {}
    if previous.get("workflow") == "svg_revision":
        for name in ("figure.svg", "figure.pdf", "figure.png", "figure.tiff", "notes.md",
                     "edit_log.json", "provenance.json"):
            if not (stage / name).is_file():
                (out / name).unlink(missing_ok=True)
    for file in sorted(stage.iterdir(), key=lambda path: path.name == "result.json"):
        target = out / ("." + uuid.uuid4().hex + ".tmp")
        try:
            shutil.copyfile(file, target)
            target.replace(out / file.name)
        finally:
            target.unlink(missing_ok=True)


def add_contract(result, case):
    from kernel.contract import plan as route_fields
    rows = route_fields(case.get("output_contract", []))
    mapped = {"figure": "artifacts", "export": "export_checks", "sources": "sources",
              "uncertainty": "uncertainty", "citations": "sources", "entities": "change_log"}
    answered = 0
    for row in rows:
        field = row["field"]
        key = mapped.get(row["handler"], field if field in result else None)
        if key:
            result[field] = result[key]
            answered += 1
        else:
            result[field] = {"status": "unresolved", "field": field}
            result["uncertainty"].append({"reason": "contract_unresolved", "field": field})
    result["_contract_report"] = {"fields": len(rows), "covered": answered,
                                  "fallback": len(rows) - answered, "mapped": rows}
    if answered < len(rows) and result["status"] == "success":
        result.update(status="partial", reason_code="semantic_incomplete",
                      reason="部分契约字段需要补充材料或人工判读。")


def revise(args, case):
    if args.source.resolve().parent == args.out.resolve() or args.plan.resolve().parent == args.out.resolve():
        raise ValueError("Keep the revision output separate from original input files")
    original = args.source.read_bytes()
    tree = etree.parse(io.BytesIO(original), etree.XMLParser(resolve_entities=False, no_network=True))
    validate_svg(tree)
    plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
    if not plan.get("edits") or not plan.get("evidence"):
        raise ValueError("Supply the edits and their source evidence")
    before = canonical(tree)
    changes = []
    mapped = []
    touched = set()
    evidence = {key: verify_evidence(ref, args.plan.parent) for key, ref in plan["evidence"].items()}
    # All selectors identify the supplied original. Resolve them before edits
    # so swapping two labels or renaming an ID does not retarget a later edit.
    selected = [(edit, element(tree, edit)) for edit in plan["edits"]]
    for edit, node in selected:
        field = edit["field"]
        old, new = edit["before"], edit["after"]
        if (node, field) in touched or edit.get("evidence") not in evidence:
            raise ValueError("Each field needs one edit and a valid evidence key")
        if not all(v is None or isinstance(v, str) for v in (old, new)):
            raise ValueError("Before and after must be strings or null")
        if (node.text if field == "#text" else node.get(field)) != old or old == new:
            raise ValueError(f"Stale or ineffective edit: {edit}")
        assign(node, field, new)
        touched.add((node, field))
        changes.append((node, field, old))
        mapped.append(dict(edit, element_xpath=tree.getpath(node), source=evidence[edit["evidence"]]))
    validate_svg(tree)
    check_marker_targets(tree)
    amended = etree.tostring(tree, encoding="UTF-8", xml_declaration=True)
    for node, field, old in reversed(changes):
        assign(node, field, old)
    if canonical(tree) != before:
        raise ValueError("Undeclared change to original")
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out) as tmp:
        stage = Path(tmp)
        (stage / "figure.svg").write_bytes(amended)
        exports = []
        try:
            checks = export(stage / "figure.svg", args.dpi)
            exports = ["figure.pdf", "figure.png", "figure.tiff"]
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
            checks = {"error": str(exc), "renderer_failed": True}
            for suffix in (".pdf", ".png", ".tiff"):
                (stage / ("figure" + suffix)).unlink(missing_ok=True)
        audit = dict(source=args.source.name, source_sha256=hashlib.sha256(original).hexdigest(),
                     output_sha256=hashlib.sha256(amended).hexdigest(), unchanged_after_reversal=True,
                     edits=mapped)
        dump(stage / "edit_log.json", audit)
        dump(stage / "provenance.json", {"edits": mapped, "evidence": evidence})
        unknown = [dict(id=key, **source) for key, source in evidence.items()
                   if source.get("certainty") == "uncertain"]
        result = {"status": "success" if exports else "partial", "workflow": "svg_revision", "case_id": case.get("case_id") or plan.get("case_id") or args.source.stem,
                  "artifacts": {"editable": "figure.svg", "exports": exports},
                  "sources": [dict(id=key, **source) for key, source in evidence.items()],
                  "uncertainty": unknown, "change_log": mapped, "export_checks": checks,
                  "qa": {"verified_edits": len(mapped), "unchanged_after_reversal": True}}
        result["reason_code"] = None if exports else "constraint_conflict"
        result["reason"] = "已按原稿字段完成修订并导出。" if exports else "已生成修订 SVG，矢量导出失败。"
        if not exports:
            result["uncertainty"].append({"reason": "export_unavailable", "detail": checks["error"]})
        add_contract(result, case)
        dump(stage / "result.json", result)
        notes = [f"# 修订记录 · {args.source.name}", ""]
        for edit in mapped:
            key = next(k for k in ("id", "data-el", "text", "match") if k in edit)
            ref = edit["source"]
            notes.append(f"- {key}={edit[key]} · {edit['field']} · {edit['before']} → {edit['after']}"
                         f"（{ref['file']} 第 {ref['line']} 行）")
        (stage / "notes.md").write_text("\n".join(notes) + "\n", encoding="utf-8")
        publish(stage, args.out)
        return result


def run_case(case, input_dir, out_dir, stage="auto"):
    base = Path(input_dir).resolve()
    out = Path(out_dir)
    if out.resolve() == base:
        raise ValueError("Revision requires separate input and output directories")
    out.mkdir(parents=True, exist_ok=True)
    try:
        request = case["svg_revision"]
        paths = [(base / request[key]).resolve() for key in ("source", "plan")]
        if not all(path.is_relative_to(base) and path.is_file() for path in paths):
            raise ValueError("Both SVG and edit plan must exist under the input directory")
        dpi = (case.get("constraints") or {}).get("min_dpi", (case.get("constraints") or {}).get("dpi", 600))
        if stage != "prepare":
            return revise(SimpleNamespace(source=paths[0], plan=paths[1], out=out, dpi=int(dpi)), case)
        status, code, reason = "prepared", None, "已定位原稿与修订计划，正式构建时核对引文与旧值。"
    except (ValueError, KeyError, TypeError, OSError, etree.Error) as exc:
        status, code, reason = "failed", "parse_error:svg", str(exc)
    result = {"case_id": case.get("case_id") or "unknown", "workflow": "svg_revision",
              "status": status, "reason_code": code, "reason": reason,
              "artifacts": {"editable": None, "exports": []}, "qa": {}, "sources": [],
              "uncertainty": [{"reason": reason}] if code else [], "change_log": [], "export_checks": {}}
    add_contract(result, case)
    if stage == "prepare":
        dump(out / "prepare.json", result)
    else:
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            directory = Path(tmp)
            dump(directory / "result.json", result)
            publish(directory, out)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("plan", type=Path, help="UTF-8 JSON with per-field edits and evidence")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dpi", type=int, default=600)
    args = parser.parse_args()
    case_file = args.plan.parent / "case.json"
    case = json.loads(case_file.read_text(encoding="utf-8-sig")) if case_file.exists() else {}
    revise(args, case)

if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, etree.Error) as exc:
        raise SystemExit(f"SVG revision failed: {exc}")



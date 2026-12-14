"""Apply explicit field edits to a supplied SVG and verify untouched content."""
import argparse
import hashlib
import json
import tempfile
from pathlib import Path

from lxml import etree
from figure_exports import export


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("plan", type=Path, help="JSON with source_note and edits")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dpi", type=int, default=300)
    args = parser.parse_args()
    if args.source.resolve() == (args.out / "figure.svg").resolve():
        raise ValueError("choose an output directory separate from the original")
    original = args.source.read_bytes()
    tree = etree.fromstring(original, etree.XMLParser(resolve_entities=False, no_network=True))
    if etree.QName(tree).localname != "svg" or tree.getroottree().docinfo.doctype:
        raise ValueError("a standalone SVG without external entities is required")
    plan = json.loads(args.plan.read_text(encoding="utf-8-sig"))
    if not plan.get("source_note") or not plan.get("edits"):
        raise ValueError("supply the source of the correction and its edits")
    before = canonical(tree)
    changes = []
    for edit in plan["edits"]:
        node = element(tree, edit)
        field = edit["field"]
        old, new = edit["before"], edit["after"]
        if not all(v is None or isinstance(v, str) for v in (old, new)):
            raise ValueError("before and after must be strings or null")
        if (node.text if field == "#text" else node.get(field)) != old:
            raise ValueError(f"source value differs for {edit}")
        if old == new:
            raise ValueError(f"edit has no effect: {edit}")
        assign(node, field, new)
        changes.append((node, field, old))
    amended = etree.tostring(tree, encoding="UTF-8", xml_declaration=True)
    for node, field, old in reversed(changes):
        assign(node, field, old)
    if canonical(tree) != before:
        raise ValueError("undeclared change to original")
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.out) as tmp:
        stage = Path(tmp)
        (stage / "figure.svg").write_bytes(amended)
        export(stage / "figure.svg", args.dpi)
        audit = dict(source=args.source.name, source_sha256=hashlib.sha256(original).hexdigest(),
                     source_note=plan["source_note"], edits=plan["edits"],
                     output_sha256=hashlib.sha256(amended).hexdigest(), unchanged_after_reversal=True)
        (stage / "edit_log.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        notes = [f"Source: {args.source.name}", str(plan["source_note"]), ""]
        for edit in plan["edits"]:
            key = next(k for k in ("id", "data-el", "text", "match") if k in edit)
            notes.append(f"- {key}={edit[key]} · {edit['field']}: {edit['before']} → {edit['after']}")
        (stage / "notes.md").write_text("\n".join(notes) + "\n", encoding="utf-8")
        for file in stage.iterdir():
            file.replace(args.out / file.name)


if __name__ == "__main__":
    main()

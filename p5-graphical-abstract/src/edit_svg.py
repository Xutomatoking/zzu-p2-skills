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

PACKAGE_DIR = Path(__file__).resolve().parents[1]
SCHEMATIC = ((PACKAGE_DIR / "profiles" / "p1_schematic.json").is_file()
             or (PACKAGE_DIR.parent.name == "package_src" and PACKAGE_DIR.name == "p1"))

# Standalone package or source-tree development copy.
for parent in Path(__file__).resolve().parents:
    if (parent / "kernel" / "contract.py").is_file():
        sys.path.insert(0, str(parent))
        break


def canonical(tree):
    return etree.tostring(tree, method="c14n", with_comments=True)



def _text_run(root, node):
    """Text around one leaf, including mixed-content text nodes and tails."""
    parts = root.xpath(".//text()")
    matches = [i for i,part in enumerate(parts) if part.is_text and part.getparent() is node]
    if len(matches)!=1:
        raise ValueError("Unresolved text run")
    i, = matches
    return "".join(parts[:i]), "".join(parts[i+1:])


def _one_run(root, edit):
    old, new = edit["before"], edit["after"]
    if not isinstance(new,str) or "".join(root.itertext())!=old:
        raise ValueError("Mixed text requires the complete original or a precise tspan")
    candidates = []
    for leaf in root.iterdescendants("{http://www.w3.org/2000/svg}tspan"):
        if len(leaf) or not (leaf.text or "").strip():
            continue
        left,right = _text_run(root,leaf)
        if new.startswith(left) and new.endswith(right) and len(new)>len(left)+len(right):
            candidates.append(leaf)
    if len(candidates)!=1:
        raise ValueError("Expected one unambiguous changed text run")
    return candidates[0]


def _resolve_run(edit,node):
    if edit["field"]!="#text" or etree.QName(node).localname!="tspan":
        return edit,node
    root=next((a for a in node.iterancestors() if etree.QName(a).localname=="text"),None)
    if root is None:
        return edit,node
    if not node.text:
        raise ValueError("Empty text run")
    left,right = _text_run(root,node)
    if not (left+right).strip():
        return edit,node
    old,new=edit["before"],edit["after"]
    if not isinstance(new,str):
        raise ValueError("Supply a replacement text run")
    if old!=node.text:
        if old!=left+node.text+right or not (new.startswith(left) and new.endswith(right)):
            raise ValueError("Stale or ambiguous parent text")
        new=new[len(left):len(new)-len(right)]
        edit=dict(edit,before=node.text,after=new)
    whole=left+new+right
    if not new.strip():
        raise ValueError("Cannot clear a text run")
    if any(ch.isdigit() for ch in whole+left+node.text+right) or old!=node.text:
        edit=dict(edit,_reading=(left+node.text+right,whole))
    return edit,node


def _proof_text(edit):
    if "_reading" in edit:
        before,after=edit["_reading"]
        return dict(edit,before=before,after=after)
    return edit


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
    node = matches[0]
    if edit.get("field") == "#text" and etree.QName(node).localname in {"text","tspan"}:
        while len(node):
            if (len(node)!=1 or not isinstance(node[0].tag,str) or
                    etree.QName(node[0]).localname!="tspan" or
                    (node.text or "").strip() or (node[0].tail or "").strip()):
                return _one_run(node,edit)
            node = node[0]
    return node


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


def _check_cut(context, start, end, text):
    """Check both line→quote and quote→label boundaries before normalizing whitespace."""
    left, right = context[:start], context[end:]
    clean = text.strip()
    if re.match(r"[+−-]?(?:\d|\.\d)",clean) and re.search(
            r"(?:\b(?:about|roughly|around|approximately|at least|at most|more than|less than|"
            r"no more than|no less than|up to)|约为|大约|约|至少|至多|不超过|不低于|不高于|超过|低于|高于)\s*$",left,re.I):
        raise ValueError("A numeric label must retain the original estimate or limit")
    if re.match(r"\d", clean):
        if re.search(r"(?:[+−-]|[<>≤≥≈~]|[±]|[0-9][.,]?)\s*$", left) and (
                not left.endswith((" ", "\t")) or re.search(r"[+−<>≤≥≈~±-]\s*$",left)):
            raise ValueError("Numeric evidence excludes a sign, bound or leading digits")
    if re.search(r"\d$",clean) and re.match(
            r"(?:[0-9]|[.,][0-9]|[eE][+−-]?\d|\s*[×x]\s*10(?:\s*\^|[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻])|\s*[%‰°])",right):
        raise ValueError("Numeric evidence excludes precision, exponent or unit")
    if (re.search(r"\d\s*[a-zA-ZμΩ°℃%²³]+$", clean)
            and re.match(r"\s+(?:mm|cm|km|m|s|ms|min|h|kg|g|K|mol|L|Pa|Hz|W|A|V)(?:[⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+|\^?[−+-]\d+)",right)):
        raise ValueError("Source quantity includes a second unit factor with an exponent")
    if re.search(r"\d\s*[A-Za-zμΩ°℃%²³]+$",clean) and re.match(
            r"(?:[A-Za-z²³⁻¹]|\s*[/·]\s*[A-Za-zμΩ]|\s*\^\s*[−-]?\d)",right):
        raise ValueError("Numeric evidence ends inside a compound unit")
    if (len(clean.split())>1 or re.search(r"[\u4e00-\u9fff]{3}",clean)) and not re.match(r"[+−-]?\d",clean):
        if re.search(r"(?:\b(?:no (?:clear |direct |statistically significant )?evidence (?:of|for|that)|"
                     r"no (?:confirmed |statistically significant )?|not (?:a |an )?|without (?:a |an )?|"
                     r"(?:potential|possible|hypothetical|suspected|unconfirmed) )\s*(?:an? )?|"
                     r"(?:尚未|未能|没有|未|不能|无法|未曾)(?:证实|证明|确认|观察到|发现|检测到|显示|支持)|"
                     r"可能存在|可能发生|可能出现)\s*$",left.rstrip()+" ",re.I):
            raise ValueError("A shortened label must retain the source qualifier")


def evidence_lines(raw, reference):
    if Path(reference["file"]).suffix.lower() != ".pdf":
        return raw.decode("utf-8-sig").splitlines()
    import pymupdf
    page = reference.get("page")
    try:
        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            if type(page) is not int or not 1 <= page <= len(doc):
                raise ValueError("Specify an existing 1-based PDF page")
            return [" ".join(block[4].split()) for block in doc[page-1].get_text("blocks",sort=True)
                    if block[6] == 0 and block[4].strip()]
    except (pymupdf.FileDataError, RuntimeError, pymupdf.EmptyFileError) as exc:
        raise ValueError("Cannot extract PDF evidence. Check the source PDF and its text layer.") from exc


def verify_evidence(reference, material_dir):
    rel = Path(reference["file"])
    path = (material_dir / rel).resolve()
    if rel.is_absolute() or not path.is_relative_to(material_dir.resolve()):
        raise ValueError("Reference a material file inside the plan directory")
    raw = path.read_bytes()
    lines = evidence_lines(raw, reference)
    line = reference.get("line")
    quote = reference["quote"]
    pdf = rel.suffix.lower() == ".pdf"
    if pdf or "line" not in reference:
        if not isinstance(quote,str) or not quote.strip():
            raise ValueError("Supply the exact source quote")
        if pdf:
            quote = " ".join(quote.split())
        hits = [j for j,t in enumerate(lines,1) if quote in t]
        if len(hits)!=1:
            raise ValueError("Need one unique searchable quote on the specified page or in the text file")
        line = hits[0]
        reference = dict(reference, line=line, quote=quote)
        if pdf:
            reference.update(block=line, offset_basis="whitespace-normalized text block in page reading order")
    if type(line) is not int or not 1 <= line <= len(lines) or not isinstance(quote, str) or not quote.strip():
        raise ValueError("Evidence requires a valid 1-based line number and a nonempty quote")
    start = lines[line - 1].find(quote)
    if start < 0:
        raise ValueError(f"Quote differs from {rel}:{line}")
    context = lines[line-1]
    if context.find(quote,start+1)>=0:
        raise ValueError("Ambiguous quote on the selected line. Include distinguishing context.")
    _check_cut(context,start,start+len(quote),quote)
    prefix = context[:start].rstrip()
    if re.search(r"(?:\b(?:no|not|never|without|neither|non[- ]?|no significant|no statistically significant)|并非|没有|未发现|不支持|未见|未|无|不)$",prefix,re.I):
        raise ValueError("Evidence begins immediately after a negation. Cite the complete statement.")
    return dict(reference, sha256=hashlib.sha256(raw).hexdigest(), char_start=start,
                char_end=start+len(quote), checked=True)



def reading_owner(node, edit, ref, directory):
    """Check numeric text against its original labelled row or column, before any edit."""
    value = (edit.get("after") or "").strip()
    if edit.get("field") != "#text" or not re.match(r"^[+−-]?(?:\d|\.\d)", value):
        return None
    raw = (directory / ref["file"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
        raise ValueError("Evidence changed during revision")
    context = evidence_lines(raw, ref)[ref["line"] - 1]
    explicit = node.get("data-subject") or node.get("data-series")
    while etree.QName(node).localname=="tspan" and node.getparent() is not None:
        node = node.getparent()
        explicit = explicit or node.get("data-subject") or node.get("data-series")
    rx = r"\s+".join(map(re.escape, value.split()))
    rx = re.sub(r"(?<=\d)\\s\+", lambda m: r"\s*", rx)
    spans = list(re.finditer(r"(?<![A-Za-z0-9.+−-])" + rx +
                             r"(?![A-Za-z0-9%²³/]|[.,]\d)", ref["quote"]))
    if not spans:
        return None
    # Prefer explicit identifiers. A geometric label must occur in a parallel set
    # with an unambiguous shared x or y coordinate and matching SVG transforms.
    parent = node.getparent()
    labels = []
    for sibling in parent:
        if (sibling is node or not isinstance(sibling.tag,str) or
                etree.QName(sibling).localname!="text" or
                sibling.get("transform")!=node.get("transform")):
            continue
        label="".join(sibling.itertext()).strip()
        if 1<len(label)<=52 and not re.match(r"^[+−-]?(?:\d|\.\d)",label):
            labels.append((sibling,label))
    owner = (explicit or "").strip()
    origin = "attribute"
    if not owner:
        for key,other in (("x","y"),("y","x")):
            if node.get(key) is None:
                continue
            aligned=[]
            for candidate,name in labels:
                if candidate.get(key)!=node.get(key) or not candidate.get(other):
                    continue
                peers=[text for el,text in labels if el.get(other)==candidate.get(other)
                       and el.get(key) and el.get(key)!=candidate.get(key)]
                if peers and name not in peers:
                    aligned.append((name,peers))
            if len(aligned)==1:
                owner,peers=aligned[0]
                labels=[(el,text) for el,text in labels if text in peers]
                origin="aligned_"+key
                break
    def token(name):
        return r"(?<![A-Za-z0-9_])"+re.escape(name)+r"(?![A-Za-z0-9_])"
    named=[]
    if owner:
        names={owner}|{name for _,name in labels}
        named=list(re.finditer("|".join(token(n) for n in sorted(names,key=lambda n:(-len(n),n))),context,re.I))
    found=[]
    for span in spans:
        pos=ref["char_start"]+span.start()
        _check_cut(context,pos,ref["char_start"]+span.end(),span[0])
        boundary=max((m.end() for m in re.finditer(r"[，,、;；。!?！？]|\.(?=\s)|\b(?:but|whereas|instead)\b|而是|但是",context[:pos],re.I)),default=0)
        clause=context[boundary:pos]
        if re.search(r"(?:\b(?:not|never|no|without|neither|isn't|wasn't|didn't)\b|并非|不是|未记录|未测得|未显示|未达到|不为|没有|不等于|非为)[^\d,，;；。]{0,48}$",clause,re.I):
            raise ValueError("The cited reading is negated. Check the complete source sentence.")
        prior=[m for m in named if boundary<=m.start()<pos]
        end = ref["char_start"] + span.end()
        suffix = [m for m in named if m.start()>=end and
                  re.fullmatch(r"\s+(?:for|of|from)\s+(?:the\s+)?",context[end:m.start()],re.I)]
        if suffix or prior:
            actual=(suffix[0] if suffix else prior[-1]).group()
            if actual.casefold()!=owner.casefold():
                raise ValueError("The source reading names a different row or column: "+actual+" / "+owner)
            found.append(dict(subject=owner,binding=origin,source_offset=pos))
    return found[0] if len(found)==1 else None


def verify_replacement(edit, ref):
    """Check the new wording separately from the existence of its source line."""
    text = edit["after"]
    if edit["field"] != "#text":
        if edit["field"]=="d":
            # An exact reversal preserves the two original endpoints and line length.
            pattern=r"M\s*(-?[\d.]+)\s+(-?[\d.]+)\s*H\s*(-?[\d.]+)"
            a,b=(re.fullmatch(pattern,v or "") for v in (edit["before"],text))
            if (a and b and a.groups()==b.groups()[::-1] and
                    ref.get("certainty")!="uncertain" and
                    re.search(r"\bfrom\b.+\bto\b|从.+到",ref["quote"],re.I)):
                return "reversed_line_requires_review"
            raise ValueError("Path geometry and direction require a source-bound rebuild")
        if edit["field"] not in {"fill","stroke","marker-start","marker-end","stroke-dasharray","id"}:
            raise ValueError("Direct geometry edits are unsupported. Rebuild from source data and scale or the connection model.")
        if edit["field"] in ("marker-start", "marker-end") and text:
            if ref.get("certainty") == "uncertain":
                raise ValueError("An uncertain relation cannot acquire a directional marker")
            if (("inhibition" in text and re.search(r"\bactivates?\b|激活", ref["quote"], re.I))
                    or ("activation" in text and re.search(r"\binhibits?\b|抑制", ref["quote"], re.I))):
                raise ValueError("Arrow polarity contradicts the cited relation")
        return "field_and_quote"
    if text == "?" and ref.get("certainty") == "uncertain":
        return "uncertainty_symbol"
    if not text or not text.strip():
        raise ValueError("Clearing an existing label needs manual review")
    # Allow typographic spaces but never a substring of another number, a
    # changed sign, a rounded decimal, or a truncated unit.
    pattern = r"\s+".join(map(re.escape, text.strip().split()))
    if re.search(r"\d", text):
        pattern = re.sub(r"(?<=\d)\\s\+", lambda m: r"\s*", pattern)
    whole = list(re.finditer(r"(?<![A-Za-z0-9.+−-])" + pattern +
                             r"(?![A-Za-z0-9%²³/]|[.,]\d)",ref["quote"]))
    if not whole:
        raise ValueError(f"Replacement {text!r} is not supported by {ref['file']}:{ref['line']}")
    for match in whole:
        _check_cut(ref["quote"],match.start(),match.end(),match[0])
    if re.fullmatch(r"[+−-]?(?:\d+(?:\.\d*)?|\.\d+)", text.strip()) and re.search(
            r"\d\s*(?:°|%|[a-zA-Z])", edit.get("before") or ""):
        raise ValueError("The old reading carries a unit. Preserve the unit in the replacement")
    if len(text.split())>1 or re.search(r"[\u4e00-\u9fff]{3}",text):
        matches=list(re.finditer(pattern,ref["quote"]))
        if matches and all(re.search(r"(?:\b(?:no|not|never|without|neither)|并非|没有|未见|未|不|无)\s*$",
                                     ref["quote"][:m.start()],re.I) for m in matches):
            raise ValueError("The requested label omits a negation from the source")
    return "replacement_in_quote"


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _delivery_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1048576), b""):
            digest.update(chunk)
    return digest.hexdigest()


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
    from kernel.contract import plan as route_fields, delivery_value, DELIVERIES
    rows = route_fields(case.get("output_contract", []))
    mapped = {"figure": "artifacts", "export": "export_checks", "sources": "sources",
              "uncertainty": "uncertainty", "citations": "sources", "entities": "change_log"}
    answered = 0
    for row in rows:
        field = row["field"]
        key = mapped.get(row["handler"], field if field in result else None)
        if field in result and row["handler"]=="core":
            answered += 1
        elif row["handler"] in DELIVERIES:
            value=delivery_value(row["handler"],result["artifacts"],result["export_checks"],
                                 result["sources"],result["change_log"],field)
            result[field]=value or {"status":"unresolved","field":field}
            if value and (field!="导出件" or (value["files"] and value["checks"])):
                answered+=1
            else:
                result["uncertainty"].append({"reason":"contract_unresolved","field":field})
        elif key:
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


def layer_geometry(tree, target, locked):
    """Work in root user space, writing only the local x of the revised text."""
    import math
    import pymupdf

    def numbers(raw):
        parts = re.split(r"[\s,]+", raw.strip())
        if any(not re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", p) for p in parts):
            raise ValueError("non_numeric_coordinates")
        result = list(map(float, parts))
        if not all(math.isfinite(x) for x in result):
            raise ValueError("non_finite_coordinates")
        return result

    def world(n):
        ax = ay = 1.
        bx = by = 0.
        for a in [*reversed(list(n.iterancestors())), n]:
            raw = a.get("transform", "").strip()
            while raw:
                op = re.match(r"(translate|scale|matrix)\s*\(([^()]*)\)", raw)
                if not op:
                    raise ValueError("unsupported_transform")
                args = numbers(op[2])
                sx = sy = 1.
                tx = ty = 0.
                if op[1] == "translate" and len(args) in (1, 2):
                    tx, ty = (args+[0.])[:2]
                elif op[1] == "scale" and len(args) in (1, 2):
                    sx, sy = args[0], args[-1]
                elif op[1] == "matrix" and len(args) == 6 and args[1:3] == [0., 0.]:
                    sx, _, _, sy, tx, ty = args
                else:
                    raise ValueError("unsupported_transform")
                bx, by = bx+ax*tx, by+ay*ty
                ax, ay = ax*sx, ay*sy
                if not (1e-6 <= min(ax, ay) and max(ax, ay) <= 1e6 and
                        max(abs(bx), abs(by)) <= 1e9):
                    raise ValueError("unsupported_scale")
                raw = raw[op.end():].lstrip(" ,\t\r\n")
        return ax, ay, bx, by

    def inherited(n, k, default=""):
        return next((a.get(k) for a in [n,*n.iterancestors()] if k in a.attrib), default)

    if tree.xpath("//*[@style or @dx or @dy or @textLength or @letter-spacing or @font-weight or "
                  "@clip-path or @mask or @filter or @transform-origin or @display or @visibility "
                  "or local-name()='style' or (local-name()='svg' and parent::*)]"):
        raise ValueError("complex_presentation")
    panels, obstacles = [], []
    label = None
    for n in tree.iter():
        if not isinstance(n.tag, str):
            continue
        tag = etree.QName(n).localname
        if tag in {"svg","g","title","desc","metadata"}:
            continue
        if tag == "defs" or any(etree.QName(a).localname == "defs" for a in n.iterancestors()):
            continue
        sx,sy,tx,ty = world(n)
        def val(k):
            v, = numbers(n.get(k, "0"))
            return v
        x,y = tx+sx*val("x"), ty+sy*val("y")
        pad = max(sx,sy)*float(inherited(n,"stroke-width","1"))*.5+1
        if tag == "rect":
            panels.append((n,x,y,x+sx*val("width"),y+sy*val("height"),pad))
            continue
        if tag == "text":
            if (len(n) or not (n.text or "").isascii() or
                inherited(n,"font-family") not in ("Arial","Helvetica") or
                inherited(n,"text-anchor","start") != "start"):
                raise ValueError("unsupported_text_metrics")
            size = float(inherited(n,"font-size"))
            if not 0 < size <= 10000:
                raise ValueError("unsupported_font_size")
            width = pymupdf.get_text_length(n.text,fontsize=size)*sx*1.06
            box = x,y-1.2*size*sy,x+width,y+.4*size*sy
            if n == target:
                label = box,width,size*sx,sx,tx
                continue
        elif tag == "circle":
            cx,cy,r = tx+sx*val("cx"),ty+sy*val("cy"),val("r")
            box = cx-sx*r,cy-sy*r,cx+sx*r,cy+sy*r
        elif (tag == "path" and not any(inherited(n,k) for k in ("marker","marker-start","marker-mid","marker-end"))
              and re.fullmatch(r"(?:\s*M[\d.]+\s+[\d.]+(?:\s*[HV][\d.]+)+)+\s*",n.get("d",""))):
            xs = list(map(float,re.findall(r"[MH]([\d.]+)", n.get("d"))))
            ys = list(map(float,re.findall(r"(?:M[\d.]+\s+|V)([\d.]+)",n.get("d"))))
            box = tx+sx*min(xs),ty+sy*min(ys),tx+sx*max(xs),ty+sy*max(ys)
        elif tag == "line" and not any(inherited(n,k) for k in ("marker","marker-start","marker-end")):
            u,v = sorted((val("x1"),val("x2")))
            p,q = sorted((val("y1"),val("y2")))
            box = tx+sx*u,ty+sy*p,tx+sx*v,ty+sy*q
        else:
            raise ValueError("unsupported_obstacle")
        obstacles.append((*box,pad))
    if label is None:
        raise ValueError("no_rendered_text")
    (x,y,end,bottom),width,em,sx,tx = label
    # A leading page-sized background is behind every panel. Only exclude
    # that rect when another containing panel exists in this P1 drawing.
    root = tree.getroot()
    if SCHEMATIC and len(panels)>1 and root.get("viewBox"):
        vx, vy, vw, vh = numbers(root.get("viewBox"))
        bg, a, b, c, d, _ = panels[0]
        if (bg.getparent() == root and root.index(bg) == 0
                and (a,b,c,d) == (vx,vy,vx+vw,vy+vh)
                and any(r[1]<=x<=r[3] and r[2]<=y and bottom<=r[4] for r in panels[1:])):
            panels = panels[1:]
    candidates = [r for r in panels if r[1]<=x<=r[3] and r[2]<=y and bottom<=r[4]]
    if len(candidates)!=1:
        raise ValueError("no_unique_panel")
    panel,left,top,right,base,pad = candidates[0]
    if panel.getparent() not in target.iterancestors():
        raise ValueError("unrelated_panel")
    for n,a,b,c,d,p in panels:
        if n!=panel:
            obstacles.append((a,b,c,d,p))
    margin = max(pad,.3*em)
    start = min(x,right-margin-width)
    if start < left+margin or y < top+pad or bottom > base-pad:
        raise ValueError("label_does_not_fit")
    if start != x and locked:
        raise ValueError("position_locked")
    if any(a-p < start+width and c+p > start and b-p < bottom and d+p > y
           for a,b,c,d,p in obstacles):
        raise ValueError("label_collision")
    return (f"{(start-tx)/sx:.9f}" if start != x else None,
            dict(panel_id=panel.get("id"), panel=[left,top,right,base],
                 label_box=[start,y,start+width,bottom], local_x_scale=sx, local_x_offset=tx))



def fit_label(tree, node):
    """Only move an isolated, left-aligned label within its original rectangular panel."""
    if (etree.QName(node).localname != "text" or not node.text.isascii() or
            node.get("font-family") not in ("Arial", "Helvetica") or
            tree.xpath("//*[@transform or @style or @text-anchor or @dx or @dy or @textLength or "
                       "@letter-spacing or @font-weight or @clip-path or local-name()='style']")):
        return None
    graphics = [n for n in tree.iter() if isinstance(n.tag, str)
                and etree.QName(n).localname not in {"svg","g","title","desc"} and n != node]
    others = [n for n in graphics if etree.QName(n).localname == "text"]
    panels = [n for n in graphics if n not in others]
    import pymupdf
    try:
        x,y,size = (float(node.get(k)) for k in ("x","y","font-size"))
        rects = [n for n in panels if etree.QName(n).localname=="rect"]
        candidates = [n for n in rects if float(n.get("x",0))<=x<=float(n.get("x",0))+float(n.get("width"))
                      and float(n.get("y",0))<=y<=float(n.get("y",0))+float(n.get("height"))]
        if len(candidates)!=1:
            return None
        rect = candidates[0]
        container = rect.getparent()
        if container not in node.iterancestors():
            return None
        for other in others:
            baseline, font = float(other.get("y")), float(other.get("font-size"))
            if (len(other) or abs(baseline-y)<1.6*max(size,font)) and (
                    container in other.iterancestors() or container==tree.getroot()):
                return None
        for n in panels:
            if n in rects:
                continue
            tag = etree.QName(n).localname
            if tag=="circle":
                low,high = float(n.get("cy"))-float(n.get("r")),float(n.get("cy"))+float(n.get("r"))
            elif tag=="path" and re.fullmatch(r"(?:\s*M[\d.]+\s+[\d.]+(?:\s*[HV][\d.]+)+)+",n.get("d","")):
                ys = [float(v) for v in re.findall(r"(?:M[\d.]+\s+|V)([\d.]+)",n.get("d"))]
                low,high = min(ys),max(ys)
            else:
                return None
            pad = float(n.get("stroke-width",1))+2
            if high+pad>=y-size*1.2 and low-pad<=y+size*.4:
                return None
        left,top,w,h = (float(rect.get(k,0)) for k in ("x","y","width","height"))
        for other in rects:
            if other==rect:
                continue
            a,b,c,d = (float(other.get(k,0)) for k in ("x","y","width","height"))
            if a<left+w and a+c>left and b<top+h and b+d>top:
                return None
    except (ValueError,TypeError):
        return None
    width = pymupdf.get_text_length(node.text,fontsize=size) * 1.04
    right = left+w-size*0.3
    if (x+width > right and left+size*0.3 <= right-width < x <= left+w
            and top+1.2*size <= y <= top+h-0.4*size):
        return f"{right-width:.3f}"
    return None


def _abstract_export(svg, constraints, dpi):
    """Preserve the original SVG/PDF page, rasterize a separate pixel target."""
    import pymupdf
    from PIL import Image

    target = constraints["canvas_px"]
    if (not isinstance(target, (list, tuple)) or len(target) != 2 or
            any(type(n) is not int or n <= 0 for n in target) or target[0]*target[1] > 80_000_000):
        raise ValueError("canvas_px requires two positive integers within 80 megapixels")
    if not 72 <= dpi <= 1200:
        raise ValueError("dpi must be in [72, 1200]")
    width, height = target
    # Run the common vector and font checks at preview resolution. Rendering at
    # print DPI first can exceed the raster budget even for a small requested PNG.
    checks = export(svg, 72)
    checks["requested_pixels"] = list(target)
    with pymupdf.open(svg.with_suffix(".pdf")) as doc:
        page = doc[0]
        scale = min(width / page.rect.width, height / page.rect.height)
        if max(width - page.rect.width * scale, height - page.rect.height * scale) > 0.5:
            checks["aspect_ratio_conflict"] = True
            return checks
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        if image.size != (width, height):
            image = image.resize((width, height), Image.Resampling.LANCZOS)
        image.save(svg.with_suffix(".png"), dpi=(dpi, dpi))
        image.save(svg.with_suffix(".tiff"), dpi=(dpi, dpi), compression="tiff_lzw")
        checks.update(pixels=list(image.size), dpi=dpi, pixels_per_source_inch=round(scale * 72, 3))
    return checks


def _horizontal_endpoints(tree,node,quote):
    """Approve a reversed straight arrow only between two uniquely named original boxes."""
    if not node.get("marker-end") or node.get("marker-start") or tree.xpath("//*[@transform or @style]|//*[local-name()='style']"):
        return None
    if re.search(r"\b(?:not|never|may|might|could|unless|if|no)\b|不|未|可能|[?？]",quote,re.I):
        return None
    loc=re.fullmatch(r"M\s*(-?[\d.]+)\s+(-?[\d.]+)\s*H\s*(-?[\d.]+)",node.get("d",""))
    if not loc:
        return None
    x,y,u=map(float,loc.groups())
    right=u>x
    hits=[[],[]]
    boxes=tree.xpath("//*[local-name()='rect' and @x and @y and @width and @height]")
    if any(r.get("id")==node.get("id") and r!=node for r in tree.xpath("//*[@id]")):
        return None
    for rect in boxes:
        try:a,b,w,h=[float(rect.get(k)) for k in ("x","y","width","height")]
        except ValueError:return None
        if not b<=y<=b+h:
            continue
        for j,gap in enumerate((x-a-w if right else a-x,a-u if right else u-a-w)):
            if not 0<=gap<=min(w*.25,h*.25):
                continue
            names=[]
            for label in rect.getparent().xpath("./*[local-name()='text' and @x and @y and not(*)]"):
                try:lx,ly=float(label.get("x")),float(label.get("y"))
                except ValueError:continue
                if a<=lx<a+w and b<ly<=b+h and (label.text or "").strip():
                    names.append(label.text.strip())
            hits[j].append(names)
    if any(len(side)!=1 for side in hits):
        return None
    matches=[]
    for lhs in hits[0][0]:
        for rhs in hits[1][0]:
            if lhs.casefold()==rhs.casefold():
                continue
            expr=r"\bfrom\s+(?:the\s+)?"+re.escape(lhs)+r"\s+to\s+(?:the\s+)?"+re.escape(rhs)+r"(?![\w-])"
            if len(re.findall(expr,quote,re.I))==1:
                matches.append(dict(source=lhs,target=rhs,start=[x,y],end=[u,y]))
    return matches[0] if len(matches)==1 else None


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
    # A chart label is derived from data, its scale and the comparison.
    for edit, node in selected:
        if edit["field"] != "#text":
            continue
        for anchor in (node,*node.iterancestors()):
            key = anchor.get("data-cim")
            linked = key and tree.xpath("//*[@data-el=$k]", k="mark_"+key)
            if linked or anchor.get("data-el") in {"scale_min","scale_max"}:
                raise ValueError("读数与图形、刻度和结论联动。请校订原始数据与结论，再用原工单重新生成整图。")
    selected = [_resolve_run({k:v for k,v in e.items() if k not in {"_reading","label_before","label_after","label_readback","reading_owner"}},n) for e,n in selected]
    for e,n in selected:
        if "_reading" in e:
            root=next(a for a in n.iterancestors() if etree.QName(a).localname=="text")
            if sum(1 for m,t in selected if m["field"]=="#text" and root in t.iterancestors())!=1:
                raise ValueError("Use one changed run per numeric label")
    bindings = [reading_owner(n, _proof_text(e), evidence.get(e.get("evidence"),{}), args.plan.parent)
                if e.get("evidence") in evidence else None for e,n in selected]
    for (edit, node),binding in zip(selected,bindings):
        field = edit["field"]
        old, new = edit["before"], edit["after"]
        if (node, field) in touched or edit.get("evidence") not in evidence:
            raise ValueError("Each field needs one edit and a valid evidence key")
        if not all(v is None or isinstance(v, str) for v in (old, new)):
            raise ValueError("Before and after must be strings or null")
        if (node.text if field == "#text" else node.get(field)) != old or old == new:
            raise ValueError(f"Stale or ineffective edit: {edit}")
        check = verify_replacement(_proof_text(edit), evidence[edit["evidence"]])
        assign(node, field, new)
        touched.add((node, field))
        changes.append((node, field, old))
        mapped.append(dict(edit, element_xpath=tree.getpath(node), source=evidence[edit["evidence"]],
                           verification=check))
        if "_reading" in mapped[-1]:
            full_before,full_after=mapped[-1].pop("_reading")
            mapped[-1].update(label_before=full_before,label_after=full_after)
        if binding:
            mapped[-1]["reading_owner"] = binding
    for (edit,node),row in zip(selected,mapped):
        if row["verification"]=="reversed_line_requires_review" and not any(
                other["field"] in ("#text","marker-end","marker-start") and
                (other["field"]!="#text" or other["after"] in row["source"]["quote"])
                for other in mapped):
            bound=_horizontal_endpoints(tree,node,row["source"]["quote"])
            if bound:
                row.update(verification="named_endpoints_and_direction",endpoint_binding=bound)
    geometry, pending = [], []
    for edit,node in selected:
        if edit["field"] != "#text" or etree.QName(node).localname not in {"text","tspan"}:
            continue
        locked = "_reading" in edit or (node,"x") in touched or plan.get("lock_positions", False) or node.get("x") is None
        position = None
        if tree.xpath("//*[@transform]"):
            try:
                position, box = layer_geometry(tree,node,locked)
                geometry.append(dict(element_xpath=tree.getpath(node), **box))
            except (ValueError,TypeError,OverflowError) as exc:
                pending.append(dict(reason="layer_geometry_unverified", detail=str(exc),
                                    element_xpath=tree.getpath(node)))
        elif not locked:
            position = fit_label(tree,node)
        if position is not None:
            old = node.get("x")
            changes.append((node, "x", old))
            assign(node, "x", position)
            mapped.append(dict(edit, field="x", before=old, after=position,
                               element_xpath=tree.getpath(node), source=evidence[edit["evidence"]],
                               verification="automatic_label_fit"))
    validate_svg(tree)
    check_marker_targets(tree)
    amended = etree.tostring(tree, encoding="UTF-8", xml_declaration=True)
    # Verify the actual serialized SVG as well as the working copy. Reversing an
    # in-memory operation alone does not establish what the user received.
    saved = etree.parse(io.BytesIO(amended), etree.XMLParser(resolve_entities=False,no_network=True))
    restored = list(saved.iter())
    originals = list(tree.iter())
    if len(restored)!=len(originals):
        raise ValueError("SVG element count changed")
    for (node,field,old),row in reversed(list(zip(changes,mapped))):
        index = originals.index(node)
        copy = restored[index]
        got = copy.text if field=="#text" else copy.get(field)
        if copy.tag!=node.tag or got!=row["after"]:
            raise ValueError("Serialized SVG does not match requested replacement")
        row["serialized_index"]=index
        row["readback"]=got
        if "label_after" in row:
            root=next(a for a in copy.iterancestors() if etree.QName(a).localname=="text")
            row["label_readback"]="".join(root.itertext())
            if row["label_readback"]!=row["label_after"]:
                raise ValueError("Serialized label differs from verified evidence")
        assign(copy,field,old)
    if canonical(saved)!=before:
        raise ValueError("Serialized SVG differs beyond declared edits")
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
            constraints = case.get("constraints") or {}
            if ("canvas_px" in constraints and
                    any((PACKAGE_DIR / "profiles" / name).is_file() for name in ("p5_graphical_abstract.json","p3_pathway.json"))):
                dpi = args.dpi if "min_dpi" in constraints or "dpi" in constraints else 300
                checks = _abstract_export(stage / "figure.svg", constraints, dpi)
            else:
                checks = export(stage / "figure.svg", args.dpi)
            if "pdf_text_chars" in checks:
                import pymupdf
                with pymupdf.open(stage / "figure.pdf") as pdf:
                    rendered = "".join(pdf[0].get_text().split())
                targets=[e.get("label_after",e["after"]) for e in mapped if e["field"]=="#text"]
                checks["missing_replacements"]=[v for v in targets if "".join(v.split()) not in rendered]
            exports = ["figure.pdf", "figure.png", "figure.tiff"]
        except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
            checks = {"error": str(exc), "renderer_failed": True}
            for suffix in (".pdf", ".png", ".tiff"):
                (stage / ("figure" + suffix)).unlink(missing_ok=True)
        # The editable SVG is separate from the three rendered exports.
        inventory = {name: _delivery_hash(stage / name) for name in ["figure.svg", *exports]}
        if inventory["figure.svg"] != hashlib.sha256(amended).hexdigest():
            raise ValueError("Staged SVG differs from verified revision")
        audit = dict(source=args.source.name, source_sha256=hashlib.sha256(original).hexdigest(),
                     output_sha256=inventory["figure.svg"], unchanged_after_reversal=True,
                     plan_sha256=hashlib.sha256(args.plan.read_bytes()).hexdigest(),
                     restored_c14n_sha256=hashlib.sha256(before).hexdigest(),
                     serialized_verified=True, edits=mapped)
        dump(stage / "edit_log.json", audit)
        dump(stage / "provenance.json", {"edits": mapped, "evidence": evidence})
        unknown = [dict(id=key, **source) for key, source in evidence.items()
                   if source.get("certainty") == "uncertain"]
        result = {"status": "success" if exports else "partial", "workflow": "svg_revision", "case_id": case.get("case_id") or plan.get("case_id") or args.source.stem,
                  "artifacts": {"editable": "figure.svg", "exports": exports, "delivery_sha256": inventory},
                  "sources": [dict(id=key, **source) for key, source in evidence.items()],
                  "uncertainty": unknown, "change_log": mapped, "export_checks": checks,
                  "qa": {"verified_edits": len(mapped), "unchanged_after_reversal": True}}
        result["reason_code"] = None if exports else "constraint_conflict"
        result["reason"] = "已按原稿字段完成修订并导出。" if exports else "已生成修订 SVG，矢量导出失败。"
        if not exports:
            result["uncertainty"].append({"reason": "export_unavailable", "detail": checks["error"]})
        elif checks.get("missing_replacements"):
            result.update(status="partial", reason_code="constraint_conflict",
                          reason="PDF 中未能读回完整新标签，请检查画布裁切、字体或文字轮廓化。")
            result["uncertainty"].append({"reason": "label_readback_failed",
                                          "labels": checks["missing_replacements"]})
        if checks.get("aspect_ratio_conflict"):
            result.update(status="partial", reason_code="constraint_conflict",
                          reason="目标像素宽高比与原稿不符。保留原比例预览，请核对 canvas_px。")
            result["uncertainty"].append({"reason": "aspect_ratio_conflict",
                                          "requested": checks["requested_pixels"], "preview": checks["pixels"]})
        if any(row["verification"]=="reversed_line_requires_review" for row in mapped):
            result.update(status="partial",reason_code="constraint_conflict",
                          reason="仅验证了线段端点互换，需人工核对方向与设备对应关系。")
            result["uncertainty"].append({"reason":"endpoint_identity_unverified"})
            result["qa"]["verified_edits"]=sum(r["verification"]!="reversed_line_requires_review" for r in mapped)
        if geometry or pending:
            result["qa"]["layer_geometry"] = geometry
        if pending:
            result["uncertainty"].extend(pending)
            if result["status"] == "success":
                result.update(status="partial", reason_code="constraint_conflict",
                              reason="请核查图层坐标、文字边界和相邻图元。")
        add_contract(result, case)
        dump(stage / "result.json", result)
        notes = [f"# 修订记录 · {args.source.name}", ""]
        for edit in mapped:
            key = next(k for k in ("id", "data-el", "text", "match") if k in edit)
            ref = edit["source"]
            notes.append(f"- {key}={edit[key]} · {edit['field']} · {edit['before']} → {edit['after']}"
                         + (f"（{ref['file']} 第 {ref['page']} 页 · 文本块 {ref['block']}）"
                            if Path(ref["file"]).suffix.lower()==".pdf" else f"（{ref['file']} 第 {ref['line']} 行）"))
        (stage / "notes.md").write_text("\n".join(notes) + "\n", encoding="utf-8")
        publish(stage, args.out)
        return result


def run_case(case, input_dir, out_dir, stage="auto"):
    from kernel.reliability import resolve_dpi, InputIssue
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
        constraints = case.get("constraints") or {}
        default = 72 if "min_dpi" in constraints else 600
        dpi = resolve_dpi(constraints,default,1200,72)
        if stage != "prepare":
            from kernel.reliability import check_declared_files
            result=revise(SimpleNamespace(source=paths[0], plan=paths[1], out=out, dpi=int(dpi)), case)
            check_declared_files(case,base,result)
            dump(out/"result.json",result)
            return result
        status, code, reason = "prepared", None, "已定位原稿与修订计划，正式构建时核对引文与旧值。"
    except InputIssue as exc:
        status, code, reason = "failed", exc.code, str(exc)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, OSError, etree.Error) as exc:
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



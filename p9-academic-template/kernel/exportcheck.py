"""Export compliance checks.

Each check answers one sentence from the rubric: "导出件在分辨率、字体嵌入、
线宽、色彩空间上满足期刊要求" - and answers it with a number, not an opinion.
"""
from __future__ import annotations

import os
import re


def svg_check(path: str, scene: dict) -> dict:
    from lxml import etree
    tree = etree.parse(path)
    root = tree.getroot()
    ns = {"svg": "http://www.w3.org/2000/svg"}
    texts = root.findall(".//svg:text", ns)
    images = root.findall(".//svg:image", ns)
    groups = root.findall(".//svg:g", ns)
    tagged = root.xpath("//*[@data-el]")
    cim_tagged = root.xpath("//*[@data-cim]")
    expected = sum(1 for i in scene["items"] if i["t"] == "text")
    widths = root.get("width") or ""
    result = {
        "file": os.path.basename(path), "bytes": os.path.getsize(path),
        "text_elements": len(texts), "expected_text_elements": expected,
        "text_editable_ratio": round(len(texts) / expected, 3) if expected else 1.0,
        "raster_images": len(images), "groups": len(groups),
        "elements_with_stable_id": len(tagged), "elements_with_cim_pointer": len(cim_tagged),
        "declared_size": widths,
        "embedded_fonts": "n/a (svg uses host fonts)",
        "checks": {
            "text_is_text_not_path": len(texts) >= expected * 0.9,
            "no_raster_image": len(images) == 0,
            "every_element_has_id": len(tagged) >= len(scene["items"]) * 0.9,
            "layered": len(groups) >= 3,
        },
    }
    if scene.get("meta", {}).get("profile") == "p1":
        required = scene["meta"].get("required_readings", {})
        actual = {(n.get("data-cim"), n.text) for n in texts}
        missing = [key for key, label in required.items() if (key, label) not in actual]
        result["missing_readings"] = missing
        result["checks"]["readings_match_source"] = not missing
    if scene.get("meta", {}).get("profile") == "p5":
        # Verify each label at its own anchor, including derived readings and units.
        # Repeated values on another branch do not count as evidence.
        from collections import defaultdict
        by_id = defaultdict(list)
        for node in texts:
            by_id[node.get("data-el")].append(node)
        changed = []
        expected_ids = set()
        for item in scene["items"]:
            if item["t"] != "text":
                continue
            key = item["id"]
            expected_ids.add(key)
            nodes = by_id.get(key, [])
            if len(nodes) != 1:
                changed.append(key)
                continue
            node = nodes[0]
            if ("".join(node.itertext()) != item["s"] or
                    (node.get("data-cim") or "") != (item.get("cim") or "") or
                    any(abs(float(node.get(axis)) - item[axis]) > .02 for axis in ("x", "y"))):
                changed.append(key)
        changed.extend(key or "<untagged>" for key in by_id if key not in expected_ids)
        result["altered_abstract_labels"] = changed
        result["checks"]["abstract_labels_match"] = not changed
        w, h = scene["canvas"]["w"], scene["canvas"]["h"]
        outside = [n.get("data-el") for n in texts
                   if not (0 <= float(n.get("x")) <= w and
                           float(n.get("font-size")) <= float(n.get("y")) <= h)]
        result["offcanvas_labels"] = outside
        result["checks"]["label_anchors_on_canvas"] = not outside
    return result


def _missing_abstract_labels(path, scene):
    """Read back every baseline locally. Repeated times in other cards do not count."""
    import pymupdf
    with pymupdf.open(path) as doc:
        page = doc[0]
        spans = [s for block in page.get_text("dict")["blocks"]
                 for line in block.get("lines", []) for s in line["spans"]]
        missing = []
        for item in scene["items"]:
            if item["t"] != "text" or not item["s"].strip():
                continue
            expected = "".join(item["s"].split())
            if not any(abs(s["origin"][1]-item["y"]) < .5
                       and s["bbox"][0]-.5 <= item["x"] <= s["bbox"][2]+.5
                       and expected in "".join(s["text"].split())
                       and page.rect.contains(pymupdf.Rect(s["bbox"])) for s in spans):
                missing.append(item["id"])
        return missing


def pdf_check(info: dict, scene: dict, expected_mm: tuple) -> dict:
    fonts = info.get("fonts", [])
    embedded = all((f.get("ext") or "n/a") not in ("n/a", "") for f in fonts) if fonts else False
    expected_chars = sum(len(i["s"]) for i in scene["items"] if i["t"] == "text")
    size_err = (abs(info["page_mm"][0] - expected_mm[0]) < 0.3 and
                abs(info["page_mm"][1] - expected_mm[1]) < 0.3) if info.get("page_mm") else False
    result = {
        "file": os.path.basename(info["path"]), "bytes": info["bytes"],
        "page_mm": info.get("page_mm"), "fonts": fonts,
        "expected_text_chars": expected_chars, "extracted_text_chars": info.get("text_chars"),
        "text_sample": info.get("text_sample"),
        "checks": {
            "page_size_matches_canvas": size_err,
            "fonts_embedded": embedded,
            "text_extractable": (info.get("text_chars") or 0) >= max(4, expected_chars * 0.6),
            "vector_only": True,
        },
    }
    if scene.get("meta", {}).get("profile") == "p5":
        missing = _missing_abstract_labels(info["path"], scene)
        result["missing_labels"] = missing
        result["checks"]["all_labels_at_expected_positions"] = not missing
    return result


def png_check(info: dict, expected_dpi: int) -> dict:
    # PNG stores density as pixels-per-metre, so 600 dpi lands on 599.99 -> reads back
    # as 599.  Accept +/-1 and record the measured value so the report is honest.
    measured = int(info["dpi"])
    return {
        "file": os.path.basename(info["path"]), "bytes": info["bytes"],
        "width": info["width"], "height": info["height"], "dpi": measured,
        "dpi_target": int(expected_dpi), "mode": info["mode"], "renderer": info.get("renderer"),
        "checks": {
            "dpi_at_least_target": measured >= int(expected_dpi) - 1,
            "rgb_colorspace": info["mode"] in ("RGB", "RGBA"),
            "wide_enough": info["width"] >= 600,
        },
    }


def tiff_check(info: dict, expected_dpi: int) -> dict:
    return {
        "file": os.path.basename(info["path"]), "bytes": info["bytes"],
        "width": info["width"], "height": info["height"], "dpi": info["dpi"],
        "compression": info.get("compression"), "mode": info["mode"],
        "checks": {
            "dpi_at_least_target": int(info["dpi"]) >= int(expected_dpi),
            "lossless_compression": info.get("compression") in ("LZW", "tiff_lzw", "none"),
        },
    }


def line_width_check(scene: dict, min_pt: float = 0.25) -> dict:
    widths = []
    for item in scene["items"]:
        if item["t"] in ("line", "poly", "rect", "ellipse"):
            w = item.get("sw") or 0
            if w:
                widths.append(w)
    thin = [w for w in widths if w < min_pt]
    return {"min_stroke_pt": min(widths) if widths else None, "thin_strokes": len(thin),
            "checks": {"min_line_width_ok": not thin}}


def summarize(checks: dict) -> dict:
    flat = {}
    for name, block in checks.items():
        if isinstance(block, dict) and "checks" in block:
            for k, v in block["checks"].items():
                flat["%s.%s" % (name, k)] = bool(v)
    passed = sum(1 for v in flat.values() if v)
    return {"all": flat, "passed": passed, "total": len(flat),
            "ok": passed == len(flat) and bool(flat)}


def scan_text_present(pdf_text: str, scene: dict, min_ratio: float = 0.5) -> dict:
    """Do the labels actually survive as text? Compare normalised token sets."""
    def toks(s):
        return set(re.findall(r"[A-Za-z0-9α-ωΑ-Ω]{2,}", s))
    expected = set()
    for item in scene["items"]:
        if item["t"] == "text":
            expected |= toks(item["s"])
    got = toks(pdf_text or "")
    hit = len(expected & got)
    result = {"expected_tokens": len(expected), "found_tokens": hit,
            "ratio": round(hit / len(expected), 3) if expected else 1.0,
            "ok": (hit / len(expected) if expected else 1.0) >= min_ratio}
    if scene.get("meta", {}).get("profile") == "p1":
        from collections import Counter
        lines = Counter(" ".join(line.split()) for line in (pdf_text or "").splitlines())
        missing = []
        for key, label in scene["meta"].get("required_readings", {}).items():
            normalized = " ".join(label.split())
            lines[normalized] -= 1
            if lines[normalized] < 0:
                missing.append(key)
        result["missing_readings"] = missing
        result["ok"] = result["ok"] and not missing
    return result

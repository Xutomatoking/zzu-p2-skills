"""Stable series encoding, category spans and readback of interval chart exports."""
from colorsys import hls_to_rgb
from itertools import groupby
from math import isclose


def series_key(rows):
    """First-seen order follows the actual plot, including explicit reordering."""
    palette = ("#00679B", "#B04F00", "#007E65", "#864A92", "#794023", "#404570", "#8D364A")
    result = {}
    for row in rows:
        name = row.get("series")
        if not name or name in result:
            continue
        i = len(result)
        if i < len(palette):
            color = palette[i]
        else:
            rgb = hls_to_rgb((i * 0.618034) % 1, 0.35, 0.67)
            color = "#" + "".join(f"{round(c * 255):02X}" for c in rgb)
        result[name] = dict(color=color, marker="ring" if i % 2 else "solid", svg_id=f"series_{i+1}")
    return result


def category_runs(rows):
    """Keep repeated non-adjacent categories separate. Never silently sort the data."""
    for name, block in groupby(enumerate(rows, 1), key=lambda pair: pair[1]["category"]):
        positions = [i for i, _ in block]
        yield name, positions[0], positions[-1]


def audit_series(root, marks, groups, index):
    """Audit category assignment and point, cap and legend colors apart from hashes."""
    key = series_key(groups)
    if not key:
        return []
    failed = []
    if len(set(e["color"] for e in key.values())) != len(key):
        failed.append("duplicate series colors")
    grid = root.find(".//*[@id='axis-zero']")
    if grid is None:
        return ["missing axis"]
    left = float(grid.get("x1"))
    step = (float(grid.get("x2")) - left) / len(groups)
    def centered(node, x):
        return node is not None and isclose(float(node.get("x", "nan")), x, abs_tol=1e-6)
    def marker(name, item):
        dot, ring = marks.get(name), marks.get(name + "_core")
        if dot is None or dot.get("fill") != item["color"]:
            return False
        if item["marker"] == "solid":
            return ring is None
        return (ring is not None and ring.get("fill") == "white"
                and all(dot.get(k) == ring.get(k) for k in ("cx", "cy"))
                and 0 < float(ring.get("r")) < float(dot.get("r")))
    for name, item in key.items():
        label = marks.get(item["svg_id"])
        if label is None or label.text != name or not marker(item["svg_id"] + "_dot", item):
            failed.append("legend: " + name)
    for category, start, end in category_runs(groups):
        label_id = f"category_{start}"
        label = marks.get(label_id)
        if not centered(label, left + step * (start + end - 1) / 2) or label.text != category:
            failed.append("category: " + category)
        for i in range(start, end + 1):
            g = groups[i-1]
            item = key[g["series"]]
            note = marks.get(f"note0-{i}")
            good = (centered(note, left + step * (i - 0.5)) and
                    note.get("data-series") == g["series"] and note.get("data-category") == category and
                    g["group"] == f"{category} / {g['series']}")
            if g["mean"] is not None:
                good &= marker(f"mean-{i}", item)
                if None not in (g["lower"], g["upper"]):
                    for role in ("interval", "lower", "upper"):
                        element = marks.get(f"{role}-{i}")
                        good &= element is not None and element.get("stroke") == item["color"]
            if not good:
                failed.append(g["group"])
            related = [label_id, item["svg_id"], item["svg_id"] + "_dot",
                       item["svg_id"] + "_dot_core", f"mean-{i}_core"]
            index[i-1].update(category=category, series=g["series"], color=item["color"])
            index[i-1]["svg_ids"].extend(k for k in related if k in marks)
    return list(dict.fromkeys(failed))


def check_pdf_series(svg, page, groups):
    """Verify actual PDF text positions and vector fills, including the legend."""
    import pymupdf
    key = series_key(groups)
    if not key:
        return None
    elements = {node.get("id"): node for node in svg.iter() if node.get("id")}
    _, _, width, height = map(float, svg.get("viewBox").split())
    scale = min(page.rect.width / width, page.rect.height / height)
    dx, dy = (page.rect.width - width * scale) / 2, (page.rect.height - height * scale) / 2
    lines = [line for b in page.get_text("dict", flags=0)["blocks"] for line in b.get("lines", [])]
    drawings = page.get_drawings()
    defects, boxes = [], []
    def check_label(name, label):
        node = elements[name]
        x = dx + scale * float(node.get("x"))
        y = dy + scale * float(node.get("y"))
        for line in lines:
            box = pymupdf.Rect(line["bbox"])
            origin = line["spans"][0]["origin"]
            anchor = (box.x0 + box.x1)/2 if node.get("text-anchor") == "middle" else origin[0]
            content = "".join(s["text"] for s in line["spans"])
            if (abs(origin[1] - y) < 1 and abs(anchor - x) < 1 and
                    " ".join(content.split()) == " ".join(label.split()) and page.rect.contains(box)):
                if any(box.intersects(other) for other in boxes):
                    defects.append(name + " overlaps a label")
                boxes.append(box)
                return
        defects.append(name + " missing, misplaced or clipped")

    def check_dot(name, color):
        dot = elements[name]
        x = dx + scale * float(dot.get("cx"))
        y = dy + scale * float(dot.get("cy"))
        diameter = scale * 2 * float(dot.get("r"))
        rgb = tuple(int(color[i:i+2], 16) / 255 for i in (1, 3, 5))
        for drawing in drawings:
            fill = drawing.get("fill")
            box = drawing["rect"]
            if (fill and len(fill) == 3 and max(abs(a-b) for a,b in zip(fill, rgb)) < 0.005
                    and abs((box.x0 + box.x1) / 2 - x) < 0.2 and abs((box.y0 + box.y1) / 2 - y) < 0.2
                    and abs(box.width - diameter) < 0.2 and abs(box.height - diameter) < 0.2
                    and page.rect.contains(box)):
                return
        defects.append(name + " missing or wrong color")

    for name, item in key.items():
        check_label(item["svg_id"], name)
        check_dot(item["svg_id"] + "_dot", item["color"])
    for name, start, _ in category_runs(groups):
        check_label(f"category_{start}", name)
    for i, g in enumerate(groups, 1):
        if g["mean"] is not None:
            check_dot(f"mean-{i}", key[g["series"]]["color"])
        check_label(f"note0-{i}", elements[f"note0-{i}"].text)
    return dict(ok=not defects, failed=defects, legend=key, checked_labels=len(boxes),
                plotted_points=sum(g["mean"] is not None for g in groups))

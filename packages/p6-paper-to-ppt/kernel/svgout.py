"""SVG writer: the editable source file.

Rules that make it *editable* rather than a picture of a figure:
  * every label is a <text> element (never a path),
  * every element carries data-el (stable id) and data-cim (model pointer),
  * elements are grouped in named layers,
  * geometry is in points inside a mm-sized viewBox so the document prints at
    the requested physical size.
"""
from __future__ import annotations

import json

from .util import pt2mm


def _esc(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _n(v) -> str:
    return ("%.2f" % float(v)).rstrip("0").rstrip(".")


def _attrs(item: dict, font_family: str) -> str:
    a = ['data-el="%s"' % item["id"]]
    if item.get("cim"):
        a.append('data-cim="%s"' % item["cim"])
    return " ".join(a)


def write(scene: dict, path: str, title: str = "", font_family: str = "sans-serif") -> dict:
    canvas = scene["canvas"]
    w_pt, h_pt = canvas["w"], canvas["h"]
    layers: dict[str, list[dict]] = {}
    for item in scene["items"]:
        layers.setdefault(item.get("layer", "shape"), []).append(item)

    out = []
    out.append('<?xml version="1.0" encoding="UTF-8"?>')
    out.append('<svg xmlns="http://www.w3.org/2000/svg" version="1.1" '
               'width="%smm" height="%smm" viewBox="0 0 %s %s">'
               % (_n(pt2mm(w_pt)), _n(pt2mm(h_pt)), _n(w_pt), _n(h_pt)))
    out.append("<title>%s</title>" % _esc(title or "scientific figure"))
    out.append("<desc>Editable vector source. Text is real text; every element carries "
               "data-el (stable id) and data-cim (content-model id) so it can be traced "
               "back to the source material. Units are points inside a mm-sized viewBox."
               "</desc>")
    meta = {"profile": scene.get("meta", {}).get("profile"), "units": "pt",
            "element_count": len(scene["items"]),
            "provenance_count": len(scene.get("provenance", {}))}
    out.append("<metadata>%s</metadata>" % _esc(json.dumps(meta, ensure_ascii=False)))
    out.append('<rect data-el="canvas" x="0" y="0" width="%s" height="%s" fill="%s"/>'
               % (_n(w_pt), _n(h_pt), canvas.get("bg", "#FFFFFF")))

    layer_order = ["zone", "shape", "edge", "edge_head", "node", "edge_label",
                   "node_label", "title", "panel", "legend", "footnote", "text"]
    for layer in layer_order:
        if layer not in layers:
            continue
        out.append('<g id="layer-%s" data-layer="%s" inkscape:groupmode="layer" '
                   'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape">'
                   % (layer, layer))
        for item in layers[layer]:
            out.append(_item(item, font_family))
        out.append("</g>")

    for layer, items in layers.items():
        if layer in layer_order:
            continue
        out.append('<g id="layer-%s" data-layer="%s">' % (layer, layer))
        for item in items:
            out.append(_item(item, font_family))
        out.append("</g>")

    out.append("</svg>")
    text = "\n".join(out) + "\n"
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return {"path": path, "bytes": len(text.encode("utf-8")),
            "text_elements": sum(1 for i in scene["items"] if i["t"] == "text"),
            "shape_elements": sum(1 for i in scene["items"] if i["t"] != "text")}


def _item(item: dict, font_family: str) -> str:
    t = item["t"]
    attrs = _attrs(item, font_family)
    if t == "rect":
        extra = []
        if item.get("r"):
            extra.append('rx="%s" ry="%s"' % (_n(item["r"]), _n(item["r"])))
        if item.get("dash"):
            extra.append('stroke-dasharray="%s"' % " ".join(str(v) for v in item["dash"]))
        fill = item.get("fill") or "none"
        stroke = item.get("stroke")
        stroke_attr = ' stroke="%s" stroke-width="%s"' % (stroke, _n(item["sw"])) if stroke else ""
        return ('<rect %s x="%s" y="%s" width="%s" height="%s" fill="%s"%s %s/>'
                % (attrs, _n(item["x"]), _n(item["y"]), _n(item["w"]), _n(item["h"]),
                   fill, stroke_attr, " ".join(extra)))
    if t == "line":
        dash = ' stroke-dasharray="%s"' % " ".join(str(v) for v in item["dash"]) if item.get("dash") else ""
        return ('<line %s x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" stroke-width="%s" '
                'stroke-linecap="round"%s/>'
                % (attrs, _n(item["x1"]), _n(item["y1"]), _n(item["x2"]), _n(item["y2"]),
                   item.get("stroke", "#333"), _n(item["sw"]), dash))
    if t == "poly":
        pts = " ".join("%s,%s" % (_n(x), _n(y)) for x, y in item["pts"])
        tag = "polygon" if item.get("closed") else "polyline"
        fill = item.get("fill") or "none"
        stroke = item.get("stroke")
        stroke_attr = (' stroke="%s" stroke-width="%s" stroke-linejoin="round"'
                       % (stroke, _n(item["sw"]))) if stroke else ""
        dash = ' stroke-dasharray="%s"' % " ".join(str(v) for v in item["dash"]) if item.get("dash") else ""
        return '<%s %s points="%s" fill="%s"%s%s/>' % (tag, attrs, pts, fill, stroke_attr, dash)
    if t == "ellipse":
        return ('<ellipse %s cx="%s" cy="%s" rx="%s" ry="%s" fill="%s" stroke="%s" '
                'stroke-width="%s"/>'
                % (attrs, _n(item["cx"]), _n(item["cy"]), _n(item["rx"]), _n(item["ry"]),
                   item.get("fill") or "none", item.get("stroke") or "none", _n(item["sw"])))
    if t == "text":
        anchor = item.get("anchor", "start")
        weight = ' font-weight="bold"' if item.get("weight") == "bold" else ""
        family = item.get("family")
        fam = font_family
        return ('<text %s x="%s" y="%s" font-size="%s" font-family="%s" fill="%s" '
                'text-anchor="%s"%s xml:space="preserve">%s</text>'
                % (attrs, _n(item["x"]), _n(item["y"]), _n(item["size"]), _esc(fam),
                   item.get("fill", "#1A1A1A"), anchor, weight, _esc(item["s"])))
    return "<!-- unknown item %s -->" % t

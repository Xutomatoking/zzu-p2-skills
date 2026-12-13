"""Render a standalone SVG for local review and verify the exported page."""
import base64
import copy
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from lxml import etree
from PIL import Image
import pymupdf as fitz


def paper_size(svg):
    units = {"": 0.75, "px": 0.75, "pt": 1, "pc": 12, "in": 72, "mm": 72 / 25.4, "cm": 72 / 2.54}
    root = etree.parse(str(svg), etree.XMLParser(resolve_entities=False, no_network=True)).getroot()
    box = root.get("viewBox", "").replace(",", " ").split()
    sizes = []
    for i, key in enumerate(("width", "height")):
        raw = root.get(key) or (box[i + 2] if len(box) == 4 else "")
        match = re.fullmatch(r"\s*(\d*\.?\d+)\s*(px|pt|pc|in|mm|cm)?\s*", raw)
        if not match:
            raise ValueError("SVG needs an absolute page size or a viewBox")
        size = float(match[1]) * units[match[2] or ""]
        if size <= 0:
            raise ValueError("SVG page size must be positive")
        sizes.append(size)
    return sizes


def chromium():
    for name in ("chromium", "chromium-browser", "google-chrome", "chrome", "msedge"):
        if shutil.which(name):
            return shutil.which(name)
    for root in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        for rel in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
            candidate = Path(os.environ.get(root, "")) / rel
            if candidate.is_file():
                return str(candidate)
    return None


def simple_svg(raw):
    """Expand straight terminal markers and dash pairs for MuPDF in a scratch tree.

    Reject unsupported syntax instead of dropping visual semantics. The original
    editable SVG retains its definitions, object names and marker links.
    """
    if re.search(rb"<style|<use|clipPath|mask=|filter=|gradient|marker-(?:start|mid)|"
                 rb"stroke-dashoffset|marker\s*:|marker-end\s*:|stroke-dasharray\s*:", raw, re.I):
        raise ValueError("Full SVG renderer required")
    root = etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True))
    number = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
    space = r"[\s,]+"
    def points(text):
        pattern = r"\s*M\s*"+number+space+number+r"(?:\s*(?:[HV]\s*"+number+r"|L\s*"+number+space+number+r"))+\s*"
        if not re.fullmatch(pattern, text):
            raise ValueError("Only straight absolute segments supported")
        tokens = iter(re.findall(r"[MLHV]|"+number, text))
        result = []
        for op in tokens:
            if op in ("M","L"):
                x,y = float(next(tokens)),float(next(tokens))
            elif op == "H":
                x = float(next(tokens))
            else:
                y = float(next(tokens))
            result.append((x,y))
        return result
    for node in root.xpath("//*[@marker-end or @stroke-dasharray]"):
        if etree.QName(node).localname != "path":
            raise ValueError("Complex decorated geometry")
        path = points(node.get("d", ""))
        (x,y),(u,v) = path[-2:]
        length = math.hypot(u-x,v-y)
        if not length:
            raise ValueError("Ambiguous path end")
        if dash := node.attrib.pop("stroke-dasharray", None):
            on,off = map(float, dash.replace(",", " ").split())
            if len(path) != 2 or min(on,off)<=0 or length/(on+off)>4096:
                raise ValueError("Complex dashed path")
            def point(k):
                return f"{x+(u-x)*k/length} {y+(v-y)*k/length}"
            node.set("d"," ".join(f"M{point(k)} L{point(min(k+on,length))}"
                                  for i in range(math.ceil(length/(on+off))) for k in [i*(on+off)]))
        if ref := node.attrib.pop("marker-end", None):
            match = re.fullmatch(r"url\(#([^)]+)\)", ref)
            if not match:
                raise ValueError("Indirect marker")
            marker, = root.xpath("//*[local-name()='marker' and @id=$name]", name=match[1])
            if (marker.get("orient","0") not in ("auto","0") or len(marker)!=1 or
                    etree.QName(marker[0]).localname != "path" or marker.get("preserveAspectRatio")):
                raise ValueError("Complex marker")
            scale = 1.
            if marker.get("markerUnits","strokeWidth") == "strokeWidth":
                scale = float(next((n.get("stroke-width") for n in [node,*node.iterancestors()]
                                    if n.get("stroke-width")),1))
            if box := marker.get("viewBox"):
                _,_,w,h = map(float, box.replace(",", " ").split())
                if min(w,h)<=0:
                    raise ValueError("Invalid marker viewBox")
                scale *= min(float(marker.get("markerWidth",3))/w,float(marker.get("markerHeight",3))/h)
            angle = math.degrees(math.atan2(v-y,u-x)) if marker.get("orient")=="auto" else 0
            dx,dy = float(marker.get("refX",0)), float(marker.get("refY",0))
            group = etree.Element("{http://www.w3.org/2000/svg}g", fill=marker.get("fill","black"),
                                  stroke=marker.get("stroke","none"),
                                  transform=f"translate({u} {v}) rotate({angle}) scale({scale}) translate({-dx} {-dy})")
            group.append(copy.deepcopy(marker[0]))
            node.addnext(group)
    return etree.tostring(root)


def vector_pdf(svg, output, width, height):
    if shutil.which("rsvg-convert"):
        subprocess.run(["rsvg-convert", "--format", "pdf", "--output", str(output), str(svg)],
                       check=True, timeout=60)
        return "librsvg"
    try:
        import cairosvg
    except (ImportError, OSError):
        cairosvg = None
    if cairosvg is not None:
        cairosvg.svg2pdf(bytestring=svg.read_bytes(), write_to=str(output))
        return "cairosvg"
    # MuPDF does not render SVG markers or dashes reliably. Use this in-process
    # fallback only for simple static drawings without those features.
    try:
        prepared = simple_svg(svg.read_bytes())
    except (ValueError, StopIteration):
        prepared = None
    if prepared:
        with fitz.open(stream=prepared, filetype="svg") as source:
            with fitz.open(stream=source.convert_to_pdf(), filetype="pdf") as raw, fitz.open() as target:
                target.new_page(width=width, height=height).show_pdf_page(
                    fitz.Rect(0, 0, width, height), raw, 0)
                target.save(output)
        return "pymupdf-simple-svg"
    browser = chromium()
    if not browser:
        raise ValueError("Install librsvg (rsvg-convert) or Chromium to export SVG markers and dashed lines.")
    # SVG loaded as an image uses the browser's static image mode.
    payload = base64.b64encode(svg.read_bytes()).decode("ascii")
    with tempfile.TemporaryDirectory(dir=svg.parent) as folder:
        work = Path(folder)
        page = work / "print.html"
        page.write_text(
            f"<style>@page{{size:{width}pt {height}pt;margin:0}}*{{margin:0;padding:0}}"
            f"img{{display:block;width:{width}pt;height:{height}pt}}</style>"
            f'<img src="data:image/svg+xml;base64,{payload}">', encoding="utf-8")
        command = [browser, "--headless", "--disable-gpu", "--disable-background-networking",
                   "--no-first-run", "--no-default-browser-check", "--no-pdf-header-footer",
                   "--host-resolver-rules=MAP * ~NOTFOUND", "--user-data-dir=" + str(work / "profile"),
                   "--print-to-pdf=" + str(output.resolve()), page.resolve().as_uri()]
        run = subprocess.run(command, capture_output=True, timeout=60)
        if run.returncode or not output.is_file():
            raise ValueError("Local browser failed to produce the requested PDF")
    return "chromium"


def export(svg, dpi):
    if not 72 <= dpi <= 1200:
        raise ValueError("dpi must be in [72, 1200]")
    w, h = paper_size(svg)
    if w * h * (dpi / 72) ** 2 > 80_000_000:
        raise ValueError("Raster exceeds 80 megapixels at the requested size and dpi")
    pdf = svg.with_suffix(".pdf")
    renderer = vector_pdf(svg, pdf, w, h)
    with fitz.open(pdf) as doc:
        page = doc[0]
        if len(doc) != 1 or max(abs(page.rect.width - w), abs(page.rect.height - h)) > 1.25:
            raise ValueError("Exported PDF page size differs from source")
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        img.save(svg.with_suffix(".png"), dpi=(dpi, dpi))
        img.save(svg.with_suffix(".tiff"), dpi=(dpi, dpi), compression="tiff_lzw")
        if not page.get_drawings() and not page.get_text().strip():
            raise ValueError("PDF lacks vector paths; inspect or rerender the source drawing")
        return {"renderer": renderer, "dpi": dpi, "pixels": list(img.size),
                "pdf_page_pt": list(page.rect)[2:], "pdf_vector_paths": len(page.get_drawings()),
                "pdf_text_chars": len(page.get_text().strip()), "pdf_fonts": len(page.get_fonts()),
                "pdf_embedded_fonts": sum(bool(doc.extract_font(f[0])[3]) for f in page.get_fonts())}

"""Render a standalone SVG for local review and verify the exported page."""
import base64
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
        if not page.get_drawings():
            raise ValueError("PDF lacks vector paths; inspect or rerender the source drawing")
        return {"renderer": renderer, "dpi": dpi, "pixels": list(img.size),
                "pdf_page_pt": list(page.rect)[2:], "pdf_vector_paths": len(page.get_drawings()),
                "pdf_text_chars": len(page.get_text().strip()), "pdf_fonts": len(page.get_fonts())}

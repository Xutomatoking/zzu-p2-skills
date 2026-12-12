"""Export the same editable SVG to PDF and PNG. Requires PyMuPDF."""
import argparse
from pathlib import Path

import pymupdf


def export(svg, dpi=300):
    svg = Path(svg)
    if not 72 <= dpi <= 1200:
        raise ValueError("dpi must be in [72, 1200]")
    with pymupdf.open(stream=svg.read_bytes(), filetype="svg") as source:
        pdf = source.convert_to_pdf()
    with pymupdf.open(stream=pdf, filetype="pdf") as rendered:
        pixmap = rendered[0].get_pixmap(dpi=dpi, alpha=False)
        pixmap.save(str(svg.with_suffix(".png")))
        rendered.save(str(svg.with_suffix(".pdf")), deflate=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("svg", type=Path)
    parser.add_argument("--dpi", type=int, default=300)
    args = parser.parse_args()
    export(args.svg, args.dpi)

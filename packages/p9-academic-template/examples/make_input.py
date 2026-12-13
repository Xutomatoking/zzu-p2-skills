"""Recreate the binary input of a self-built deck example from its text fixture."""
import json
from pathlib import Path

from lxml import etree
from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT


def generate(directory):
    directory = Path(directory)
    case = json.loads((directory / "case.json").read_text(encoding="utf-8"))
    if not case.get("fixture"):
        raise ValueError("expected a self-built fixture")
    constraints = case["constraints"]
    prs = Presentation()
    if "source_deck" in constraints:
        lines = (directory / "material.md").read_text(encoding="utf-8").split("\n\n")
        titles = [lines[0], "Power use fell in the evening", "Scope of the trial",
                  "Installed equipment stayed in place"]
        for i, title in enumerate(titles):
            slide = prs.slides.add_slide(prs.slide_layouts[1])
            slide.shapes.title.text = title
            slide.placeholders[1].text = (lines[i].replace("Figure 2", "Figure 1")
                                          if i else "Study sites in the university library")
            slide.notes_slide.notes_text_frame.text = [
                "Introduce the library setting and the decision facing the committee.",
                "Point to the comparison and invite questions about the reporting period.",
                "Ask whether a daytime study would need a different sampling window.",
                "Describe which parts of the installation were held constant."][i]
        target = constraints["source_deck"]
    else:
        prs.slide_layouts[1].name = "Research finding"
        prs.slide_layouts[3].name = "Discussion"
        part = prs.slide_master.part.part_related_by(RT.THEME)
        theme = etree.fromstring(part.blob)
        ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
        theme.find(".//a:accent1/a:srgbClr", ns).set("val", "276A63")
        theme.find(".//a:majorFont/a:latin", ns).set("typeface", "Georgia")
        theme.find(".//a:minorFont/a:latin", ns).set("typeface", "Arial")
        part._blob = etree.tostring(theme, encoding="UTF-8", xml_declaration=True)
        sample = prs.slides.add_slide(prs.slide_layouts[1])
        sample.shapes.title.text = "Template example"
        target = constraints["template"]
    prs.save(directory / target)
    return directory / target


if __name__ == "__main__":
    import sys
    print(generate(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).parent))

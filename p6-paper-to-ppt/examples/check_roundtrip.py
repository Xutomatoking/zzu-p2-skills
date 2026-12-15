"""本地独立回读示例。测试数据为合成材料，不是正式案例或答案。"""
import hashlib
import io
import json
import subprocess
import sys
import time
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.oxml.ns import qn
from pptx.util import Pt

PAPER = """# Peer annotation and reading comprehension

## Research question
We examined whether peer annotation improved reading comprehension.

## Methods
Eight classes were assigned to peer annotation or silent reading.

## Results
The secondary outcome of reading time increased by 18%.

The primary outcome difference was −1.2 points (95% CI −4.7 to 2.3).

## Limits
Only first-year classes at one institution participated.

## Costs
The extra staff time was 35 minutes per class."""

def save(p, data):
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")


def load(p):
    return json.loads(p.read_text(encoding="utf8"))


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()



def create_master(folder):
    master = Presentation()
    one = master.slide_layouts[1]
    one.name = "Workshop evidence"
    master.slide_layouts[3].name = "Two exhibits"
    sample = master.slides.add_slide(one)
    sample.shapes.title.text = "SAMPLE ONLY"
    footer = next(ph for ph in one.placeholders if ph.placeholder_format.type.name == "FOOTER")
    sample.shapes.clone_placeholder(footer)
    sample.placeholders[footer.placeholder_format.idx].text = "Field workshop"
    master.save(folder / "faculty.pptx")


def create_input(folder, key, data=False, typography=False):
    folder.mkdir(parents=True)
    case = {"case_id":"local-roundtrip-" + key}
    cfg = case["constraints"] = {"duration_min": 5}
    if key != "p7":
        create_master(folder)
        cfg["template"] = "faculty.pptx"
    if key == "p6":
        (folder / "study.md").write_text(PAPER, "utf8")
        case["materials"] = ["study.md"]
        cfg.update(slide_count=4, layouts=["Workshop evidence"]*4, audience="lab meeting", qa_minutes=1)
        prompt = "Explain the main estimate and study limits. Use the assigned layouts and template footer."
    (folder/"task.md").write_text(prompt,"utf8")
    save(folder/"case.json",case)


def compact(text):
    return "".join(text.split())


def review(key, src, out):
    res = load(out/"result.json")
    row = dict(status=res["status"], reason=res.get("reason"))
    if not (out/"deck.pptx").exists() or not (out/"deck.pdf").exists():
        return dict(row, ok=False)
    pages = Presentation(out/"deck.pptx").slides
    shows = load(out/"slide_evidence.json")["slides"]
    cfg = load(src/"case.json")["constraints"]
    with pymupdf.open(out/"deck.pdf") as pdf:
        txt = [p.get_text() for p in pdf]
        row.update(native=res["export_checks"]["pdf"].get("fidelity")=="native",
                   pages=len(pages)==len(pdf)==cfg["slide_count"], checks=[])
        checks=row["checks"]
        if key in ("p6","p8"):
            for sl, e, raw, layout in zip(pages,shows,txt,cfg["layouts"]):
                body = " ".join(s.text for s in sl.placeholders if s.has_text_frame)
                note = sl.notes_slide.notes_text_frame.text
                checks.append(dict(layout=sl.slide_layout.name==layout, 
                    claim_in_slot=compact(e["claim"]) in compact(body), in_pdf=compact(e["claim"]) in compact(raw),
                    footer="Field workshop" in raw and "Field workshop" in body,
                    notes=e["evidence"]["locator"] in note, evidence=bool(e["evidence"]["checked"]),
                    no_sample="SAMPLE ONLY" not in raw))
            data=compact("\n".join(txt))
            row["story"]=all(t in data for t in (["−1.2","−4.7","2.3","assigned","Onlyfirst-year"] if key=="p6"
                else ["−0.91","−2.77","0.95","无统计学显著性","方法","局限","未证实"]))
            if key=="p8":
                row["story"] &= "−0.91" in txt[0] and "17%" not in data
            index=0 if key=="p8" else 2
            expected_limits="局限在于仅纳入室内平台，不能外推至室外。" if key=="p8" else "Only first-year classes at one institution participated."
            row["study_limit"]=compact(expected_limits) in compact(txt[index])
            row["no_internal_ids"]=not any(label in txt[index] for label in (".md","S1:p","S2:p"))
            ref=shows[index].get("scope_evidence",{})
            row["scope_trace"]=ref.get("quote")==expected_limits and ref.get("checked")==True
            charts=[s.chart for s in pages[index].shapes if s.has_chart]
            row["native_interval"]=len(charts)==1
            if charts:
                import zipfile
                from lxml import etree
                wanted=[-2.77,.95,-.91] if key=="p8" else [-4.7,2.3,-1.2]
                part=charts[0].part
                numbers=part._element.xpath(".//c:scatterChart/c:ser/c:xVal//c:pt/c:v/text()")
                row["cache"]=[float(t) for t in numbers]==[0,0]+wanted
                with zipfile.ZipFile(io.BytesIO(part.chart_workbook.xlsx_part.blob)) as z:
                    root=etree.fromstring(z.read("xl/worksheets/sheet1.xml"))
                    readings=[float(cell.findtext("{*}v")) for cell in root.findall(".//{*}c") if cell.get("r").startswith("A")]
                    row["book"]=readings==[0,0]+wanted
                row["verified"]=res["template_report"]["slides"][index].get("interval_chart",{}).get("verified") is True
        row["ok"]=(res["status"]=="success" and all(v for v in row.values() if isinstance(v,bool))
                   and bool(checks) and all(all(c.values()) for c in checks))
    return row


def main():
    base=Path(sys.argv[1]).resolve()
    base.mkdir(parents=True, exist_ok=False)
    key="p6"
    package=Path(__file__).resolve().parents[1]
    for test in (["station_plots","notation"] if key=="p9" else ["roundtrip"]):
        folder=base/test
        src=folder/"input"
        out=folder/"out"
        create_input(src,key,data=True,typography=test=="notation")
        hashes={p.name:sha(p) for p in src.iterdir()}
        subprocess.run([sys.executable,"-B",str(package/"src/reproduce.py"),
                        "--input",str(src),"--out",str(out),"--work",str(folder/"work")],check=True)
        report=review(key,src,out)
        report["inputs"]=hashes
        report["unchanged"]=hashes=={p.name:sha(p) for p in src.iterdir()}
        save(folder/"checks.json",report)
        if not report["ok"] or not report["unchanged"]:
            raise SystemExit("请查看 "+str(folder/"checks.json"))


if __name__=="__main__":
    main()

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

URL = "https://example.org/measurements#m1"
TITLE = "Relative error across stations"
QUOTES = ["The estimated delay at Site Alpha was 14.50 ms.",
          "The observed error at Site Beta was 0.32 mm.",
          "The two stations used different sensors."]
TARGETS = ["Estimated delay at Site Alpha: 14.50 ms.", "Error at Site Beta: 0.32 mm.", QUOTES[2]]

def save(p, data):
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8")


def load(p):
    return json.loads(p.read_text(encoding="utf8"))


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()



def create_input(folder, key, data=False, typography=False):
    folder.mkdir(parents=True)
    case = {"case_id":"local-roundtrip-" + key}
    cfg = case["constraints"] = {"duration_min": 5}
    if key == "p7":
        deck = Presentation()
        edits = case["edits"] = []
        for i, text in enumerate(QUOTES):
            page = deck.slides.add_slide(deck.slide_layouts[1])
            page.shapes.title.text = "Observation"
            paragraph = page.placeholders[1].text_frame.paragraphs[0]
            if i < 2:
                label = ["14.50 ms", "Site Beta"][i]
                prefix, suffix = text.split(label)
                paragraph.add_run().text = prefix
                span = paragraph.add_run()
                span.text = label
                span.hyperlink.address = URL + str(i)
                span.font.bold = True
                span.font.italic = True
                paragraph.add_run().text = suffix
                edits.append(dict(op="shorten", text=text, replacement=TARGETS[i], slide_id=page.slide_id))
            else:
                paragraph.text = text
            page.notes_slide.notes_text_frame.text = "Original cue " + str(i)
        edits.append(dict(op="reorder",order=[257,256,258]))
        deck.save(folder / "author.pptx")
        cfg.update(slide_count=3, source_deck="author.pptx")
        prompt = "Shorten only the specified sentences. Keep each marked phrase, link and speaker cue, then reorder as instructed."
        case["materials"] = ["study.md"]
        (folder / "study.md").write_text("\n\n".join(QUOTES), "utf8")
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
        if key=="p7":
            for n, i in enumerate((1,0,2)):
                sl = pages[n]
                frame = sl.placeholders[1].text_frame
                spans = [(r.text,r.hyperlink.address,r.font.bold,r.font.italic) for p in frame.paragraphs
                         for r in p.runs if r.hyperlink.address]
                expected = [(["14.50 ms","Site Beta"][i],URL+str(i),True,True)] if i<2 else []
                checks.append(dict(text=frame.text==TARGETS[i],in_pdf=compact(TARGETS[i]) in compact(txt[n]),
                    span=spans==expected, cue=sl.notes_slide.notes_text_frame.text=="Original cue "+str(i),
                    order=sl.slide_id==256+i))
            row["untouched"]=res["edit_log"]["slides"][2]["unchanged"]
        row["ok"]=(res["status"]=="success" and all(v for v in row.values() if isinstance(v,bool))
                   and bool(checks) and all(all(c.values()) for c in checks))
    return row


def main():
    base=Path(sys.argv[1]).resolve()
    base.mkdir(parents=True, exist_ok=False)
    key="p7"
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

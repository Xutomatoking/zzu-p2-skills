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

TITLE = "Relative error across stations"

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


def station_plot(index):
    """Synthetic pre-supplied figures for the migration test, independent from the package."""
    from PIL import ImageFont
    image = Image.new("RGB",(830,710),"white")
    ink = ImageDraw.Draw(image)
    colour = ["#005f73","#b04412"][index]
    def font(size):
        for name in ("arial.ttf", "DejaVuSans.ttf"):
            try:
                return ImageFont.truetype(name,size)
            except OSError:
                continue
        return ImageFont.load_default(size=size)
    def label(x,y,text,size,anchor="lm",fill="#1a2939"):
        ink.text((x,y),text,font=font(size),anchor=anchor,fill=fill)
    label(42,48,["A   Before calibration","B   After calibration"][index],54,fill=colour)
    label(42,116,"Mean absolute relative error (%)",39)
    points = [[12.4,8.1,16.5],[4.9,5.3,3.8]][index]
    for val in range(0,21,5):
        x=180+28*val
        ink.line((x,170,x,578),fill="#c2ced3",width=2)
        label(x,614,str(val),36,"mm")
    for j,(name,val) in enumerate(zip(["East","North","West"],points)):
        y=242+132*j
        label(156,y,name,41,"rm")
        x=180+round(val*28)
        ink.rectangle((180,y-32,x,y+32),fill=colour)
        label(x+16,y,str(val),39)
    label(42,680,"24 paired measurements per station",34)
    return image


def create_input(folder, key, data=False, typography=False):
    folder.mkdir(parents=True)
    case = {"case_id":"local-roundtrip-" + key}
    cfg = case["constraints"] = {"duration_min": 5}
    if key != "p7":
        create_master(folder)
        cfg["template"] = "faculty.pptx"
    if key=="p9" and typography:
        deck=Presentation()
        records=[]
        for title, phrase, script, pos in (("Area","The measured area was 12 m","2","30000"),
                                           ("Notation","The reference index was x","1","-25000")):
            page=deck.slides.add_slide(deck.slide_layouts[1])
            page.shapes.title.text=title
            para=page.placeholders[1].text_frame.paragraphs[0]
            para.add_run().text=phrase
            index=para.add_run()
            index.text=script
            index._r.get_or_add_rPr().set("baseline",pos)
            index.font.bold=True
            para.add_run().text="."
            records.append(para.text)
            page.notes_slide.notes_text_frame.text="Keep the notation used by the authors."
        deck.save(folder/"author.pptx")
        cfg.update(slide_count=2,source_deck="author.pptx",layouts=["Workshop evidence"]*2)
        (folder/"study.md").write_text("\n\n".join(records),"utf8")
        case["materials"]=["study.md"]
        prompt="Keep exponents, subscripts and emphasis in editable text in the specified layout."
    elif key == "p9":
        deck = Presentation()
        page = deck.slides.add_slide(deck.slide_layouts[5])
        page.shapes.title.text = TITLE
        page.notes_slide.notes_text_frame.text = "Check both axes before comparing."
        for j, wh in [(1,(190,320)), (0,(420,170))]:
            image = Image.new("RGB",wh,["#f0f6ff","#eaf8f3"][j])
            pen = ImageDraw.Draw(image)
            pen.rectangle([0,0,wh[0]-1,wh[1]-1],outline=["#204590","#095d4b"][j],width=10)
            pen.text((20,20),["Panel A","Panel B"][j],fill="black",font_size=20)
            if data:
                image = station_plot(j)
            buf = io.BytesIO()
            image.save(buf, "PNG")
            pic = page.shapes.add_picture(buf,Pt(42+350*j),Pt(132),width=Pt(280 if data else [280,168][j]))
            pic.name = "Panel " + str(j+1)
        deck.save(folder / "author.pptx")
        cfg.update(slide_count=1,source_deck="author.pptx",layouts=["Two exhibits"])
        summary = (TITLE + "\n\nBefore calibration, East 12.4%, North 8.1%, West 16.5%.\n\n"
                   "After calibration, East 4.9%, North 5.3%, West 3.8%.\n\n"
                   "Mean absolute relative error. 24 paired measurements per station.")
        (folder/"study.md").write_text(summary if data else TITLE,"utf8")
        case["materials"] = ["study.md"]
        prompt = "Migrate both exhibits to the new template, left to right, uncropped, preserving notes."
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
        if len(pages)==2:
            for i,page in enumerate(pages):
                para=page.placeholders[1].text_frame.paragraphs[0]
                runs=para.runs
                spans=[s for b in pdf[i].get_text("dict")["blocks"] for line in b.get("lines",[]) for s in line["spans"]]
                exponent=next((s for s in spans if s["text"].strip()==["2","1"][i]),None)
                main=next((s for s in spans if "The " in s["text"]),None)
                raised=bool(exponent and main and (exponent["origin"][1]-main["origin"][1])*(-1 if i==0 else 1)>2)
                checks.append(dict(script=len(runs)==3 and runs[1]._r.rPr.get("baseline")==["30000","-25000"][i],
                                   bold=len(runs)==3 and runs[1].font.bold is True, pdf_baseline=raised,
                                   layout=page.slide_layout.name=="Workshop evidence"))
        else:
            page=pages[0]
            found=sorted([s for s in page.shapes if s._element.tag==qn("p:pic")],key=lambda s:s.left)
            orig=Presentation(src/"author.pptx").slides[0]
            srcpics=sorted([s for s in orig.shapes if s._element.tag==qn("p:pic")],key=lambda s:s.left)
            rects=[q["bbox"] for q in pdf[0].get_image_info()]
            row["pictures"]=len(found)==len(srcpics)==2
            row["notes"]="Check both axes" in page.notes_slide.notes_text_frame.text
            row["layout"]=page.slide_layout.name=="Two exhibits"
            for i, (pic, before) in enumerate(zip(found,srcpics),1):
                rect=(pic.left.pt,pic.top.pt,pic.left.pt+pic.width.pt,pic.top.pt+pic.height.pt)
                checks.append(dict(relation=pic.is_placeholder and pic.placeholder_format.idx==i,
                    bytes=pic.image.blob==before.image.blob, ratio=abs(pic.width/pic.height-before.width/before.height)<1e-4,
                    no_crop=not any([pic.crop_left,pic.crop_right,pic.crop_top,pic.crop_bottom]),
                    pdf=any(max(abs(x-y) for x,y in zip(rect,box))<1.5 for box in rects),
                    trace=any(o.get("original",{}).get("shape_id")==before.shape_id and o.get("same_bytes")
                              for o in shows[0]["objects"])))
        row["ok"]=(res["status"]=="success" and all(v for v in row.values() if isinstance(v,bool))
                   and bool(checks) and all(all(c.values()) for c in checks))
    return row


def main():
    base=Path(sys.argv[1]).resolve()
    base.mkdir(parents=True, exist_ok=False)
    key="p9"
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

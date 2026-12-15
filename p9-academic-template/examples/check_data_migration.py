"""自建四页原稿和目标母版，回读 PowerPoint 可编辑数据、占位符、来源注与 PDF。"""
import subprocess, sys
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Pt
import pymupdf
from check_roundtrip import save, load, sha, compact

pages = [
    ("Station error by region", "Source: Field measurement logs, appendix A.", 1, True, False),
    ("Calibration results", "Annotations apply to the indoor series only.", 3, True, True),
    ("Repeated observations", "数据来源：实验室复测记录。", 1, False, True),
    ("Independent quality review", "Note: Values reflect indoor observations only.", 4, True, True),
]
layouts={1:"Observation",3:"Joint evidence",4:"Typed data wells"}

def generate(src):
    src.mkdir(parents=True)
    author, template = Presentation(), Presentation()
    for k, name in layouts.items():
        layout=template.slide_layouts[k]
        if k==4:
            from copy import deepcopy
            for s in list(layout.placeholders):
                if s.placeholder_format.type.name in ("OBJECT","BODY"):
                    layout.shapes._spTree.remove(s._element)
            for idx,kind in [(1,"chart"),(2,"tbl")]:
                ph=deepcopy(template.slide_layouts[3].placeholders.get(idx=idx)._element)
                ph.xpath(".//p:ph")[0].set("type",kind)
                layout.shapes._spTree.insert_element_before(ph,"p:extLst")
        layout.name=name
        sample=template.slides.add_slide(layout)
        sample.shapes.title.text="DELETE ME"
        ph=next(s for s in layout.placeholders if s.placeholder_format.type.name=="FOOTER")
        sample.shapes.clone_placeholder(ph)
        sample.placeholders[ph.placeholder_format.idx].text="Earth Systems Lab"
    template.save(src/"master.pptx")
    for i,(title,source,k,chart,table) in enumerate(pages):
        slide=author.slides.add_slide(author.slide_layouts[5])
        slide.shapes.title.text=title
        slide.notes_slide.notes_text_frame.text="Discuss station precision on slide "+str(i+1)
        if table:
            t=slide.shapes.add_table(4,2,*map(Pt,[40,130,295,197])).table
            for row, values in zip(t.rows,[("Station","Error (mm)"),("North","7.3"),("West","5.2"),("East","3.1")]):
                for cell,value in zip(row.cells,values):
                    cell.text=value
        if chart:
            data=CategoryChartData()
            data.categories=["North","West","East"]
            data.add_series("Error (mm)",(7.3,5.2,3.1))
            c=slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED,*map(Pt,[367,131,311,265]),data).chart
            c.has_title=True
            c.chart_title.text_frame.text="Error (mm)"
        if k==4:
            ph=next(s for s in slide.slide_layout.placeholders if s.placeholder_format.type.name=="FOOTER")
            slide.shapes.clone_placeholder(ph)
            cap=slide.placeholders[ph.placeholder_format.idx]
        else:
            cap=slide.shapes.add_textbox(*map(Pt,[40,425,635,40]))
        cap.text=source
        if not i:
            cap.text_frame.paragraphs[0].runs[0].hyperlink.address="https://example.org/appendix"
    author.save(src/"draft.pptx")
    (src/"study.md").write_text("\n\n".join(p[1] for p in pages),"utf8")
    (src/"task.md").write_text("Use the prescribed layout on each page. Keep editable measurements and sources.","utf8")
    save(src/"case.json",dict(case_id="mixed-data", materials=["study.md"], constraints=dict(
        source_deck="draft.pptx",template="master.pptx",layouts=[layouts[p[2]] for p in pages],
        duration_min=4,slide_count=len(pages))))

def check(src,dest):
    res=load(dest/"result.json")
    result=dict(status=res["status"],native=res["export_checks"]["pdf"]["fidelity"]=="native",pages=[])
    with ZipFile(src/"master.pptx") as before, ZipFile(dest/"deck.pptx") as after:
        parts=[name for name in before.namelist() if name.startswith(("ppt/theme/","ppt/slideLayouts/","ppt/slideMasters/"))]
        result["template_intact"]=bool(parts and all(name in after.namelist() and before.read(name)==after.read(name) for name in parts))
    saved=Presentation(dest/"deck.pptx")
    draft=Presentation(src/"draft.pptx")
    with pymupdf.open(dest/"deck.pdf") as doc:
        assert len(doc)==len(saved.slides)==len(pages)
        for i, ((title,source,k,chart,table),slide,page,original) in enumerate(zip(pages,saved.slides,doc,draft.slides)):
            charts=[a for a in slide.shapes if a.has_chart]
            tables=[a for a in slide.shapes if a.has_table]
            text=compact(page.get_text())
            body=next((a for a in slide.shapes if a.has_text_frame and a.text==source),None)
            frames=charts+tables
            checks=dict(native_chart=len(charts)==int(chart),native_table=len(tables)==int(table),
                pdf=all(compact(t) in text for t in [title,source,"Earth Systems Lab","North","West","East"]),
                editable_caption=body is not None,notes=original.notes_slide.notes_text_frame.text in slide.notes_slide.notes_text_frame.text,
                layout=slide.slide_layout.name==layouts[k],
                no_overlap=body is not None and all(body.top>=s.top+s.height or body.top+body.height<=s.top or
                    body.left>=s.left+s.width or body.left+body.width<=s.left for s in frames),
                slots=sorted(s.placeholder_format.idx for s in frames if s.is_placeholder)==list(range(1,1+int(chart)+int(table))))
            if k==4:
                checks["typed"]=bool(charts and tables and charts[0].placeholder_format.type.name=="CHART"
                                     and tables[0].placeholder_format.type.name=="TABLE")
            if charts:
                s=charts[0]
                region=pymupdf.Rect(s.left.pt,s.top.pt,s.left.pt+s.width.pt,s.top.pt+s.height.pt)
                checks["chart_pdf"]=all(compact(t) in compact(page.get_text(clip=region)) for t in
                                        ["North","West","East","Error (mm)"])
                c=charts[0].chart
                checks["workbook"]=c.part.chart_workbook.xlsx_part.blob==next(
                    s.chart.part.chart_workbook.xlsx_part.blob for s in original.shapes if s.has_chart)
                with ZipFile(BytesIO(c.part.chart_workbook.xlsx_part.blob)) as book:
                    sheet=ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
                    cells={v.get("r"):v.findtext("{*}v") for v in sheet.findall(".//{*}c")}
                    values=tuple(float(cells["B"+str(n)]) for n in range(2,5))
                checks["cache"]=c.series[0].values==values==(7.3,5.2,3.1)
            if tables:
                cells=lambda s:[c.text for a in s.shapes if a.has_table for row in a.table.rows for c in row.cells]
                checks["cells"]=cells(slide)==cells(original) and all(compact(t) in text for t in cells(slide))
            if i==0:
                checks["link"]=bool(body and body.text_frame.paragraphs[0].runs[0].hyperlink.address=="https://example.org/appendix")
            result["pages"].append(checks)
            page.get_pixmap(matrix=pymupdf.Matrix(1.4,1.4)).save(dest.parent/f"preview-{i+1}.png")
    result["ok"]=result["status"]=="success" and result["native"] and result["template_intact"] and all(all(p.values()) for p in result["pages"])
    return result

def execute(pkg, src, run):
    run.mkdir()
    hashes={p.name:sha(p) for p in src.iterdir()}
    cmd=[sys.executable,"-B","-X","utf8",str(pkg/"src/reproduce.py"),"--input",str(src),
         "--out",str(run/"out"),"--work",str(run/"work")]
    p=subprocess.run(cmd,capture_output=True,timeout=240)
    (run/"run.log").write_bytes(p.stdout+p.stderr)
    assert hashes=={p.name:sha(p) for p in src.iterdir()}
    result=check(src,run/"out")
    save(run/"checks.json",dict(result,input_hashes=hashes,command=cmd))
    return result


if __name__=="__main__":
    dest=Path(sys.argv[1]).resolve()
    dest.mkdir(parents=True,exist_ok=False)
    generate(dest/"input")
    result=execute(Path(__file__).resolve().parents[1],dest/"input",dest/"review")
    if not result["ok"]:
        raise SystemExit("请检查 "+str(dest/"review/checks.json"))
    print("已核对四页图表、表格、说明、链接和备注。")

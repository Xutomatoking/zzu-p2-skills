"""教学示例。比较两组原始读数，更改第二组后检查比例与来源；另测矛盾结论。"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET
from PIL import Image
import pymupdf

PACKAGE=Path(__file__).resolve().parents[1]


def check(target):
    target.mkdir(parents=True,exist_ok=False)
    for run,power,ratio,claim in (("first","750",.375,"甲组高于乙组"),
                                  ("update","1250",.625,"甲组高于乙组"),
                                  ("conflict","1250",None,"乙组高于甲组")):
        folder=target/run
        src=folder/"input"
        src.mkdir(parents=True)
        raw=("阶段,标签,前驱,读数,单位,分钟,条件,测量方法,适用范围\n"
             "问题,哪组功率更高？,,,,12,室内,,\n"
             "方法,甲组,哪组功率更高？,0.0020,kW,12,室内,功率计,\n"
             f"方法,乙组,哪组功率更高？,{power},mW,12,室内,功率计,\n"
             f"结果,{claim},甲组|乙组,,,12,室内,,本次观测\n")
        case=dict(case_id="scale-demo-"+run,materials=["measurements.csv"],
            constraints=dict(canvas_px=[1600,900],dpi=300),
            output_contract=["editable_source","exports","sources","change_log"])
        (src/"case.json").write_text(json.dumps(case,ensure_ascii=False),encoding="utf8")
        (src/"task.md").write_text("用相同尺度比较两组的功率，保留原始单位、范围和来源。",encoding="utf8")
        (src/"measurements.csv").write_text(raw,encoding="utf8")
        out=folder/"out"
        subprocess.run([sys.executable,"-B",PACKAGE/"src/reproduce.py","--input",src,
                        "--work",folder/"work","--out",out],check=True)
        result=json.loads((out/"result.json").read_text(encoding="utf8"))
        tree=ET.parse(out/"figure.svg")
        with pymupdf.open(out/"figure.pdf") as doc:
            page=doc[0]
            text="".join(page.get_text().split())
            assert "0.0020kW" in text and power+"mW" in text
            if ratio is None:
                assert result["status"]=="partial" and claim not in text
                assert result["qa"]["comparison_issues"][0]["reason"]=="comparison_contradicts_readings"
                continue
            assert result["status"]=="success",result["reason"]
            assert claim in text and text.count("12min")==1 and "本次观测" in text
            tags={e.get("data-el"):e for e in tree.iter() if e.get("data-el")}
            widths=[float(tags["mark_"+key].get("width")) for key in ("V2","V3")]
            assert abs(widths[1]/widths[0]-ratio)<.001
            # Compare the inked rectangles in the actual PDF with SVG bar lengths.
            actual=[d["rect"].width for d in page.get_drawings() if d["type"]=="f" and
                    d.get("fill") and d["rect"].width>20 and d["rect"].height<8]
            assert all(any(abs(v-w)<.03 for v in actual) for w in widths)
        for suffix in ("png","tiff"):
            with Image.open(out/("figure."+suffix)) as raster:
                assert list(raster.size)==case["constraints"]["canvas_px"]
        assert result["qa"]["reading_scale"]["ok"]
    print("两版条长比例分别为 0.375 与 0.625。矛盾结论保留来源，并在图中提示复核。")


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out",type=Path,required=True)
    check(ap.parse_args().out)

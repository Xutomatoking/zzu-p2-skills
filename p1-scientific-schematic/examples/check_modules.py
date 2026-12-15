"""教学示例。更换采样器的读数后，检查实际 SVG 层级、箭头、PDF 文字和导出像素。"""
from pathlib import Path
import argparse
import json
import subprocess
import sys
from xml.etree import ElementTree as ET
from PIL import Image
import pymupdf

PACKAGE=Path(__file__).resolve().parents[1]


def check(target):
    target.mkdir(parents=True,exist_ok=False)
    outputs=[]
    for run,reading in (("initial","3.600"),("revised","4.025")):
        folder=target/run
        src=folder/"input"
        src.mkdir(parents=True)
        case=dict(case_id="module-demo-"+run,materials=["record.md"],
                  constraints=dict(canvas_px=[1800,1050],dpi=300),
                  output_contract=["editable_source","exports","sources","change_log"])
        raw=("采集系统包含输入模块、存储模块。输入模块包含缓冲器、采样器。"
             "存储模块包含寄存器、写入器。缓冲器先于采样器。采样器先于寄存器。"
             f"寄存器先于写入器。采样器的延时为 {reading} ms。")
        (src/"case.json").write_text(json.dumps(case,ensure_ascii=False),encoding="utf8")
        (src/"task.md").write_text("按原文绘制系统与两层模块，原样保留延时。",encoding="utf8")
        (src/"record.md").write_text(raw,encoding="utf8")
        out=folder/"out"
        subprocess.run([sys.executable,"-B",PACKAGE/"src/reproduce.py","--input",src,
                        "--work",folder/"work","--out",out],check=True)
        result=json.loads((out/"result.json").read_text(encoding="utf8"))
        assert result["status"]=="success",result["reason"]
        tree=ET.parse(out/"figure.svg")
        tags={n.get("data-el"):n for n in tree.iter() if n.get("data-el")}
        def rectangle(name):
            owner=next(t for t in tags.values() if t.text==name)
            rect=tags["n_"+owner.get("data-cim")]
            a,b,w,h=(float(rect.get(k)) for k in ("x","y","width","height"))
            return a,b,a+w,b+h
        for parent,children in (("采集系统",["输入模块","存储模块"]),("输入模块",["缓冲器","采样器"]),
                                ("存储模块",["寄存器","写入器"])):
            a,b,c,d=rectangle(parent)
            for child in children:
                x,y,u,v=rectangle(child)
                assert a<x<u<c and b<y<v<d
        heads=[t for k,t in tags.items() if k.startswith("e_R") and k.endswith("_head")]
        assert len(heads)==3
        assert all(v["ok"] for v in result["qa"]["hierarchy_readback"]["rows"])
        with pymupdf.open(out/"figure.pdf") as pdf:
            text="".join(pdf[0].get_text().split())
            assert reading+"ms" in text and "采样器" in text
        for suffix in ("png","tiff"):
            with Image.open(out/("figure."+suffix)) as raster:
                assert list(raster.size)==case["constraints"]["canvas_px"]
        outputs.append({k:(dict(t.attrib),t.text) for k,t in tags.items()})
    changed=[k for k in outputs[0] if outputs[0][k]!=outputs[1][k]]
    assert len(changed)==1 and outputs[1][changed[0]][1]=="4.025 ms",changed
    print("六条包含、三条顺序、两版 PDF 与像素均通过，SVG 只改动了一个读数图元。")


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out",type=Path,required=True)
    check(ap.parse_args().out)

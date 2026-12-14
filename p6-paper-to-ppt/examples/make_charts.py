"""Generate an illustrative study with two independent image files. No downloaded assets."""
import argparse,hashlib,json,shutil
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
from pptx import Presentation

def chart(path, labels, values, unit):
    im=Image.new("RGB",(1080,640),"white")
    draw=ImageDraw.Draw(im)
    font=ImageFont.load_default(size=40)
    draw.text((48,38),unit,fill="#133451",font=font)
    for row,(label,value,color) in enumerate(zip(labels,values,["#355b7f","#008571"])):
        y=170+row*186
        draw.text((42,y+28),label,fill="#133451",font=font)
        right=296+int(value*610/max(values))
        draw.rectangle((296,y,right,y+110),fill=color)
        draw.text((right+18,y+28),str(value),fill="#133451",font=font)
    draw.line((296,134,296,514),fill="#133451",width=4)
    draw.text((278,533),"0",fill="#133451",font=font)
    im.save(path)

def generate(root, template=None):
    root.mkdir(parents=True,exist_ok=True)
    if template:
        shutil.copyfile(template,root/"style.pptx")
    else:
        Presentation().save(root/"style.pptx")
    mapping={}
    rows=[
        ("Figure 2", "delay.png", [90,54], "Median wait (seconds)"),
        ("Figure 3", "distance.png", [480,460], "Median walking distance (metres)")]
    for fig,file,values,unit in rows:
        chart(root/file,["Fixed","Adaptive"],values,unit)
        mapping[fig]=dict(path=file,sha256=hashlib.sha256((root/file).read_bytes()).hexdigest())
    paragraphs=[
        "We tested whether adaptive signals shortened pedestrian waits.",
        "Eight junctions were randomly assigned to fixed or adaptive signals.",
        "Figure 2 shows that the median wait fell from 90 to 54 seconds.",
        "Figure 3 shows that median walking distance fell from 480 to 460 metres.",
        "Only weekday morning crossings were observed."]
    (root/"paper.md").write_text("\n\n".join(paragraphs),encoding="utf8")
    case=dict(case_id="junction-demo",materials=["paper.md","style.pptx"],constraints=dict(
        template="style.pptx",duration_min=7,slide_count=5,audience="lab meeting",figure_map=mapping),
        output_contract=["outline","figure","notes"])
    (root/"case.json").write_text(json.dumps(case,indent=2),encoding="utf8")
    (root/"task.md").write_text("Illustrative data. Preserve both charts and distinguish their units.",encoding="utf8")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--template",type=Path)
    args=parser.parse_args()
    generate(args.output,args.template)

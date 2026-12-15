"""P1/P4 exact pixel target for a source-preserving revision; no changes to the SVG."""
from pathlib import Path
import tempfile
import pymupdf
from PIL import Image

import edit_svg as editor
from kernel.reliability import resolve_dpi, InputIssue


def rasterize(result, folder, constraints, dpi):
    """Retain the original PDF page even for a separate screen-size raster target."""
    if "figure.pdf" not in result["artifacts"]["exports"]:
        return
    checks=result["export_checks"]
    pixels=constraints["canvas_px"]
    try:
        if not isinstance(pixels,list) or len(pixels)!=2 or any(
                type(v) is not int or v<=0 for v in pixels) or pixels[0]*pixels[1]>80000000:
            raise ValueError("像素尺寸需要两个正整数，总面积不超过 8000 万像素。")
        checks["requested_pixels"]=pixels
        width,height=pixels
        with pymupdf.open(folder/"figure.pdf") as pdf:
            page=pdf[0]
            w,h=page.rect.width,page.rect.height
            scale=min(width/w,height/h)
            if max(width-w*scale,height-h*scale)>.5:
                checks["aspect_ratio_conflict"]=True
                raise ValueError("指定像素比例与原稿不同，保留原比例预览。")
            pix=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),alpha=False)
            im=Image.frombytes("RGB",(pix.width,pix.height),pix.samples)
            if im.size!=(width,height):
                im=im.resize((width,height),Image.Resampling.LANCZOS)
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            dest=Path(tmp)
            im.save(dest/"figure.png",dpi=(dpi,dpi))
            im.save(dest/"figure.tiff",dpi=(dpi,dpi),compression="tiff_lzw")
            rows=[]
            for name in ("figure.png","figure.tiff"):
                with Image.open(dest/name) as raster:
                    actual=list(raster.size)
                    density=[float(v) for v in raster.info.get("dpi",())]
                    mode=raster.mode
                    raster.verify()
                    if actual!=pixels or len(density)!=2 or any(abs(v-dpi)>.02 for v in density):
                        raise ValueError("位图尺寸或分辨率回读不符。")
                    rows.append(dict(file=name,pixels=actual,dpi=density,mode=mode))
            for row in rows:
                (dest/row["file"]).replace(folder/row["file"])
        checks.update(pixels=pixels,dpi=dpi,pixels_per_source_inch=round(scale*72,3),
                      raster_readback=rows)
        if "min_dpi" in constraints and min(width+1-w*float(constraints["min_dpi"])/72,
                                          height+1-h*float(constraints["min_dpi"])/72)<0:
            checks["effective_dpi_conflict"]=True
            raise ValueError("位图已按指定像素导出，但相对于原稿纸张尺寸的实际分辨率不足。")
    except (ValueError,RuntimeError,TypeError,OverflowError,OSError) as exc:
        reason=("aspect_ratio_conflict" if checks.get("aspect_ratio_conflict") else
                "effective_dpi_conflict" if checks.get("effective_dpi_conflict") else "raster_target_unmet")
        result.update(status="partial", reason_code="constraint_conflict",reason=str(exc))
        result["uncertainty"].append(dict(reason=reason,requested=pixels,observed=checks.get("pixels")))


def run_case(case,input_dir,out_dir,stage="auto"):
    cfg=case.get("constraints") or {}
    if (stage=="prepare" or not isinstance(cfg,dict) or "canvas_px" not in cfg or
            Path(input_dir).resolve()==Path(out_dir).resolve()):
        return editor.run_case(case,input_dir,out_dir,stage)
    try:
        target=resolve_dpi(cfg,72 if "min_dpi" in cfg else 300,1200,72)
    except InputIssue:
        return editor.run_case(case,input_dir,out_dir,stage)
    out=Path(out_dir)
    out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        folder=Path(tmp)
        preview=dict(case,constraints=dict(dpi=72),output_contract=[])
        result=editor.run_case(preview,input_dir,folder,stage)
        rasterize(result,folder,cfg,target)
        editor.add_contract(result,case)
        editor.dump(folder/"result.json",result)
        editor.publish(folder,out)
        return result

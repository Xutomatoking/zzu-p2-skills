"""P6 only. Resolve declared source pictures and audit the saved files."""
from hashlib import sha256
from pathlib import Path
import re

from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE
import pymupdf

REF = re.compile(r"(?:\b(fig(?:ure)?\.?|table)|([图表]))\s*(\d+[a-z]?)(?![a-z0-9])", re.I)


def ref(m):
    kind = (m[1] or m[2]).lower()
    return ("table" if kind in ("表", "table") else "figure") + m[3].lower()


def digest(data):
    return sha256(data).hexdigest()


class MappedFigures:
    def __init__(self, mapping, input_dir):
        self.root = Path(input_dir).resolve()
        self.assets, self.errors, self.used = {}, [], set()
        if not isinstance(mapping, dict):
            self.errors.append(dict(reason="invalid_figure_map"))
            return
        for label,value in mapping.items():
            m = REF.fullmatch(label.strip())
            if not m:
                self.errors.append(dict(reference=label,reason="invalid_reference"))
                continue
            key = ref(m)
            if key in self.assets:
                self.assets[key] = None
                self.errors.append(dict(reference=label,reason="ambiguous_reference"))
                continue
            self.assets[key] = None
            obj = {"path":value} if isinstance(value,str) else value
            try:
                relative = obj["path"]
                path = (self.root/relative).resolve()
                if not path.is_relative_to(self.root) or Path(relative).is_absolute():
                    raise ValueError("path_outside_input")
                if not path.is_file():
                    raise ValueError("missing_picture")
                checksum = digest(path.read_bytes())
                if "sha256" in obj and checksum != str(obj["sha256"]).lower():
                    raise ValueError("sha256_mismatch")
                named = {ref(m) for m in REF.finditer(path.stem.replace("_"," "))}
                if named and named != {key}:
                    raise ValueError("filename_reference_conflict")
                with Image.open(path) as im:
                    if im.format not in ("PNG","JPEG") or im.getexif().get(274,1)!=1 or im.is_animated:
                        raise ValueError("unsupported_picture")
                    im.load()
                    tags = [im.info.get(k) for k in ("Title","Description","Caption")]
                    embedded = {ref(m) for tag in tags if isinstance(tag,str) for m in REF.finditer(tag)}
                    if embedded and embedded != {key}:
                        raise ValueError("embedded_reference_conflict")
                    self.assets[key] = dict(source=relative,reference_signals=sorted(named|embedded),path=relative,reference=label,
                                           sha256=checksum,width=im.width,height=im.height,
                                           mapped=True)
            except (KeyError,TypeError,OSError,ValueError,Image.DecompressionBombError) as e:
                self.errors.append(dict(reference=label,reason=str(e) if isinstance(e,ValueError) else "unreadable_picture"))

        by_hash = {}
        for key,item in self.assets.items():
            if item:
                by_hash.setdefault(item["sha256"],[]).append(key)
        for keys in by_hash.values():
            if len(keys)>1:
                self.errors.append(dict(reason="same_picture_multiple_labels",references=keys))
                for key in keys:
                    self.assets[key]=None

    def resolve(self, slide, idx, paper):
        ev = slide.get("evidence") or {}
        claim = slide.get("claim") or ""
        keys = {ref(m) for m in REF.finditer(claim)}
        hits = keys.intersection(self.assets)
        if not hits:
            return paper.for_slide(slide)
        self.used.update(hits)
        issue = None
        if len(keys)!=1:
            issue = "multiple_references_on_one_slide"
        elif not ev.get("checked") or claim not in ev.get("quote",""):
            issue = "unverified_claim"
        else:
            item = self.assets[next(iter(hits))]
            if item:
                slide["figure"] = dict(item,caption=claim,locator=ev["locator"])
                en = slide.get("english_notes")
                slide["notes"] += ("\nOriginal " if en else "\n原图 ") + f'{item["reference"]} · {item["source"]}\nSHA-256 {item["sha256"]}'
                if re.search(r"wait|等待",claim,re.I):
                    slide["notes"] += ("\nIdentify when waiting starts and ends. Total journey time needs separate evidence."
                                       if en else "\n讨论等待时长时说明计时起止点。仅凭等待时间不能判断全程耗时。")
                elif re.search(r"distance|距离",claim,re.I):
                    slide["notes"] += ("\nCheck the route endpoints. A distance difference alone cannot establish a time saving."
                                       if en else "\n讨论路径长度时先核对起终点是否一致。距离差不能直接换算为时间差。")
                return dict(slide["figure"],src=str(self.root/item["source"]))
            issue = "missing_or_invalid_mapped_picture"
        slide["figure_issue"] = issue
        self.errors.append(dict(slide=idx,reason=issue))
        return None

    def audit(self, slides, pptx, pdf, pngs):
        checks = []
        prs = Presentation(pptx)
        with pymupdf.open(pdf) as doc:
            for i,slide in enumerate(slides):
                item = slide.get("figure") or {}
                if not item.get("mapped"):
                    continue
                row = dict(slide=i+1,reference=item["reference"],source=item["source"],
                           locator=item["locator"],sha256=item["sha256"],ok=False,
                           reference_signals=item.get("reference_signals",[]),
                           pixel_semantics="not_verified")
                checks.append(row)
                try:
                    pic, = [s for s in prs.slides[i].shapes if s._element.tag.endswith("}pic")]
                    row["pptx_sha256"] = digest(pic.image.blob)
                    row["crop"] = [pic.crop_left,pic.crop_top,pic.crop_right,pic.crop_bottom]
                    ratio = item["width"]/item["height"]
                    row["aspect_preserved"] = abs(pic.width/pic.height/ratio-1)<.0001
                    box = [pic.left.pt,pic.top.pt,pic.left.pt+pic.width.pt,pic.top.pt+pic.height.pt]
                    page = doc[i]
                    row["box_pt"] = box
                    info, = [im for im in page.get_image_info(xrefs=True)
                             if max(abs(a-b) for a,b in zip(box,im["bbox"]))<.1]
                    row["pdf_aligned"] = (page.rect.contains(pymupdf.Rect(box)) and
                        max(abs(a-b) for a,b in zip(box,info["bbox"]))<.05)
                    pix = pymupdf.Pixmap(doc,info["xref"])
                    if pix.colorspace.n != 3:
                        pix = pymupdf.Pixmap(pymupdf.csRGB,pix)
                    with Image.open(self.root/item["source"]) as source:
                        expected = source.convert("RGB")
                        row["pdf_rgb_sha256"] = digest(pix.samples)
                        row["source_rgb_sha256"] = digest(expected.tobytes())
                        row["pdf_pixels"] = (expected.size==(pix.width,pix.height)
                            and row["source_rgb_sha256"]==row["pdf_rgb_sha256"])
                    rendered = page.get_pixmap(dpi=150,alpha=False)
                    with Image.open(pngs[i]) as png:
                        row["png_sha256"] = digest(Path(pngs[i]).read_bytes())
                        row["png_matches_page"] = (png.size==(rendered.width,rendered.height)
                            and png.convert("RGB").tobytes()==rendered.samples)
                    row["ok"] = (row["pptx_sha256"]==item["sha256"] and not any(row["crop"])
                        and row["aspect_preserved"] and row["pdf_aligned"] and row["pdf_pixels"]
                        and row["png_matches_page"])
                except (AttributeError,IndexError,ValueError,OSError,RuntimeError,ZeroDivisionError) as err:
                    row["reason"] = type(err).__name__
        unused = sorted(self.assets.keys()-self.used)
        return dict(pages=checks,unused=unused,errors=self.errors,
                    ok=not self.errors and not unused and all(r["ok"] for r in checks))

def check_panels(slide, figure, paper, rows, index):
    """Join only explicitly labelled, contiguous rows anchored to a single caption."""
    if not figure or figure.get("mapped") or "clip" not in figure:
        return figure
    labels=list(dict.fromkeys(re.findall(r"[(（]([A-Z])[)）]",figure["caption"])))
    if len(labels)<2:
        return figure
    src,block=paper.blocks[figure["locator"]]
    row=dict(slide=index,source=src["path"],locator=figure["locator"],labels=labels,ok=False)
    rows.append(row)
    try:
        with pymupdf.open(paper.input/src["path"]) as doc:
            page=doc[figure["page"]-1]
            cap=pymupdf.Rect(block["bbox"])
            words=page.get_text("words")
            images=[pymupdf.Rect(im["bbox"]) for im in page.get_image_info()]
            # Grow upward only through adjacent rows in the same columns. A
            # remote repeated A/B pair elsewhere on the page is not evidence.
            near=[r for r in images if -2<=cap.y0-r.y1<=80 and r.width>=24 and r.height>=16]
            for _ in range(len(labels)-1):
                extra=[r for r in images if r not in near and r.width>=24 and r.height>=16
                       and any(0<=below.y0-r.y1<=65 and abs(below.x0-r.x0)<=12 for below in near)]
                if not extra:
                    break
                near.extend(extra)
            pieces=[]
            tags=[]
            grid=[]
            clip=pymupdf.Rect()
            for label in labels:
                pairs=[(r,pymupdf.Rect(w[:4])) for w in words if w[4].strip("().（）")==label
                       for r in near if r.x0-6<=w[0]<=r.x0+r.width*.25 and -3<=r.y0-w[3]<=18]
                if len(pairs)!=1:
                    raise ValueError("missing_or_ambiguous_panel_"+label)
                r,tag=pairs[0]
                if not grid or abs(grid[-1][0].y1-r.y1)>12:
                    if grid and not 0<=r.y0-max(box.y1 for box in grid[-1])<=65:
                        raise ValueError("disconnected_or_reversed_rows")
                    grid.append([])
                line=grid[-1]
                if line and (r.x0<line[-1].x1 or abs(r.y0-line[0].y0)>12):
                    raise ValueError("ambiguous_panel_order")
                if len(grid)>1 and (len(line)>=len(grid[0]) or abs(grid[0][len(line)].x0-r.x0)>12):
                    raise ValueError("unaligned_panel_columns")
                line.append(r)
                pieces.append(r)
                tags.append(tag)
                clip |= r
                clip |= tag
            if any(len(line)!=len(grid[0]) for line in grid) or not -2<=cap.y0-clip.y1<=80:
                raise ValueError("unverified_grid_shape_or_gap")
            row.update(grid=[len(grid),len(grid[0])],tags=[list(t) for t in tags])
            if not clip.intersects(pymupdf.Rect(figure["clip"])) or cap.x1<clip.x0 or cap.x0>clip.x1:
                raise ValueError("caption_outside_row")
            if any(r.intersects(clip) and r not in pieces for r in images):
                raise ValueError("other_image_in_panel_row")
            if any(pymupdf.Rect(w[:4]).intersects(clip) and pymupdf.Rect(w[:4]) not in tags for w in words):
                raise ValueError("unassigned_text_in_panel_row")
            # A second caption beside this row could belong to one of the rasters.
            for b in src["blocks"]:
                if (b.get("page")==block.get("page") and b["locator"]!=block["locator"] and
                    REF.match(b["text"]) and abs(b["bbox"][1]-cap.y0)<30 and
                    b["bbox"][0]<clip.x1 and b["bbox"][2]>clip.x0):
                    raise ValueError("competing_captions")
            pix=page.get_pixmap(clip=clip,dpi=figure["dpi"],alpha=False)
            pix.save(figure["src"])
            updated=dict(figure,clip=list(clip),width=pix.width,height=pix.height)
            slide["figure"]={k:v for k,v in updated.items() if k!="src"}
            row.update(ok=True,clip=list(clip),panels=[list(r) for r in pieces],
                       sha256=digest(Path(figure["src"]).read_bytes()))
            slide["notes"]+=(f"\nOriginal {src['path']}, p. {block['page']}, panels {', '.join(labels)}."
                             if slide.get("english_notes") else f"\n原图 {src['path']} 第 {block['page']} 页，分图 {'、'.join(labels)}。")
            return updated
    except (ValueError,RuntimeError,OSError) as exc:
        row["reason"]=str(exc)
        slide.pop("figure",None)
        slide["figure_issue"]="unverified_pdf_panels"
        slide["notes"]+=("\nPanel assignment is ambiguous. Verify the original graphic."
                         if slide.get("english_notes") else "\n复合图面板未能唯一匹配，已保留文字，须回查原图。")
        return None

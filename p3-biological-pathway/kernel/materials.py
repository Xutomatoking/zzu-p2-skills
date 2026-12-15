"""Material parsing: every format collapses into locatable text blocks.

Design rule: a *block* is the smallest citable unit.  A locator is
``<source>:p<page>#b<idx>`` (or ``<source>:r<row>`` for tabular sources) and a
char range is always zero-based, left-closed, right-open inside that block's
text.  Nothing downstream is allowed to quote text that did not come from here.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
from collections import Counter
from zipfile import BadZipFile

from lxml.etree import XMLSyntaxError
from pymupdf import FileDataError

from .util import log, sha256_file

TEXT_EXT = {".md", ".txt", ".tex", ".html", ".htm", ".xml", ".jats", ".csv", ".tsv", ".json", ".bib"}
DOC_EXT = {".pdf", ".docx", ".xlsx", ".xls"}
# Soft page cap: a 200-page thesis would eat the 900 s budget. Truncation is recorded
# as a warning (and therefore as uncertainty) instead of failing.
MAX_PAGES = int(os.environ.get("SCI_MAX_PAGES", "80"))
SKIP_NAMES = {"case.json", "task.md", "readme.md", "gold.json", "expected.json",
              "cim.json", "cim.agent.json", "deck.agent.json", "model.example.json",
              "deck.json", "selfcheck.json", "result.json"}


def discover_files(input_dir: str) -> list[str]:
    out = []
    for name in sorted(os.listdir(input_dir)):
        if name.startswith(".") or name.startswith("_"):
            continue
        path = os.path.join(input_dir, name)
        if not os.path.isfile(path):
            continue
        low = name.lower()
        if low in SKIP_NAMES or low.startswith(("gold", "cim", "expected")):
            continue
        ext = os.path.splitext(low)[1]
        if ext in TEXT_EXT or ext in DOC_EXT:
            out.append(path)
    return out


def load(input_dir: str, quiet: bool = True, verbatim_csv: bool = False, pdf_tables: bool = True,
         filenames=None) -> dict:
    """Parse every material file under input_dir into sources + tables."""
    sources, tables, warnings = [], [], []
    if filenames is None:
        paths=discover_files(input_dir)
    else:
        # Preserve sorted source IDs while allowing two folders to contain the same basename.
        from pathlib import Path
        root=Path(input_dir).resolve()
        paths=[]
        for name in sorted(set(filenames)):
            rel=Path(name.replace("\\","/"))
            resolved=(root/rel).resolve()
            if rel.is_absolute() or ".." in rel.parts or not resolved.is_relative_to(root) or not resolved.is_file():
                warnings.append({"file":name,"issue":"declared_material_missing","detail":"Required input not found under the input root."})
                continue
            if rel.suffix.lower() not in TEXT_EXT|DOC_EXT:
                if rel.suffix.lower() not in {".jpeg",".jpg",".png",".tif",".tiff",".webp",".gif",".svg",".pptx",".potx",".bmp",".emf",".wmf"}:
                    warnings.append({"file":name,"issue":"unsupported_material","detail":"No available reader for this declared format."})
                continue  # handled independently by the native image/deck readers
            if len(rel.parts)==1 and rel.name.lower() in SKIP_NAMES:
                warnings.append({"file":name,"issue":"declared_material_missing","detail":"Reserved workflow file is not a source."})
                continue
            filename=str(Path(input_dir)/rel)
            if filename not in paths:
                paths.append(filename)
    for path in paths:
        try:
            src = _load_one(path, len(sources) + 1, warnings, verbatim_csv, pdf_tables)
        except (OSError, ValueError, csv.Error, FileDataError, BadZipFile, XMLSyntaxError) as exc:
            warnings.append({"file": os.path.basename(path), "issue": "parse_failed",
                             "detail": str(exc)[:300]})
            log("material parse failed: %s (%s)" % (path, exc), quiet)
            continue
        if src:
            src["path"]=os.path.relpath(path,input_dir).replace(os.sep,"/")
            sources.append(src)
            tables.extend(src.pop("_tables", []))
    if not sources:
        warnings.append({"file": "*", "issue": "no_readable_material",
                         "detail": "no pdf/docx/csv/md/json material found in input dir"})
    return {"sources": sources, "tables": tables, "warnings": warnings}


def _load_one(path: str, index: int, warnings: list, verbatim_csv=False, pdf_tables=True) -> dict:
    ext = os.path.splitext(path)[1].lower()
    source_id = "S%d" % index
    base = {"source_id": source_id, "path": os.path.basename(path), "ext": ext,
            "sha256": sha256_file(path), "size": os.path.getsize(path)}
    if ext == ".pdf":
        base.update(_load_pdf(path, source_id, warnings, pdf_tables))
    elif ext == ".docx":
        base.update(_load_docx(path, source_id))
    elif ext in (".xlsx", ".xls"):
        base.update(_load_xlsx(path, source_id))
    elif ext in (".csv", ".tsv"):
        base.update(_load_csv(path, source_id, delimiter="\t" if ext == ".tsv" else ",",
                              verbatim=verbatim_csv))
    elif ext in (".md", ".txt", ".tex"):
        base.update(_load_text(path, source_id))
    elif ext in (".xml", ".jats", ".html", ".htm"):
        base.update(_load_xml(path, source_id))
    elif ext == ".json":
        base.update(_load_json(path, source_id))
    elif ext == ".bib":
        base.update(_load_text(path, source_id))
    else:
        base.update({"kind": "unsupported", "blocks": [], "pages": []})
    base["kind"] = base.get("kind") or ext.lstrip(".")
    blocks = base.get("blocks", [])
    base["char_count"] = sum(len(b["text"]) for b in blocks)
    if base["kind"] == "pdf" and base["char_count"] < 40:
        warnings.append({"file": base["path"], "issue": "no_text_layer",
                         "detail": "PDF text layer empty; scanned page or vector-only text. "
                                   "Blocks are image-only; no quote can be produced."})
    return base


# --------------------------------------------------------------------- pdf
def _inline_statistics(raw, details):
    """Restore separately positioned statistics only inside a unique same-line gap."""
    # Text in a PDF may have been appended in a later editing pass. Avoid
    # sorting columns or attaching a detached table cell to a claim.
    candidates = []
    cols = {r[5]:i for i,r in enumerate(raw) if r[6]==0}
    for b in details:
        if b.get("number") not in cols or len(b.get("lines",[]))!=1:
            continue
        idx=cols[b["number"]]
        text=raw[idx][4].strip()
        if not re.fullmatch(r"(?:[pPqQ]\s*[=<>≤≥]\s*(?:0?\.\d+|1(?:\.0+)?)|"
                            r"[+−-]?\d+(?:\.\d+)?\s*(?:%|k?Wh|MW|mW|kg|km|mm|cm|°C))",text):
            continue
        candidates.append((idx,text,b["lines"][0]))
    if not candidates:
        return raw
    proposals = {}
    for b in details:
        lines=b.get("lines",[])
        if len(lines)!=2 or b.get("number") not in cols:
            continue
        i=cols[b["number"]]
        left,right=lines
        if not left.get("spans") or not right.get("spans"):
            continue
        if any(t.get("dir",(1,0))[0]<.999 for t in lines):
            continue
        y=left["spans"][-1]["origin"][1]
        if abs(y-right["spans"][0]["origin"][1])>1:
            continue
        x1,x2=left["bbox"][2],right["bbox"][0]
        fields=raw[i][4].rstrip("\n").split("\n")
        if len(fields)!=2 or len(raw[i][4])<30 or x2-x1<=1:
            continue
        for j,txt,line in candidates:
            if not line.get("spans") or line.get("dir",(1,0))[0]<.999:
                continue
            size=left["spans"][-1]["size"]
            box=line["bbox"]
            if (abs(y-line["spans"][0]["origin"][1])>min(2,size*.18)
                    or abs(box[0]-x1)>size*.5 or abs(x2-box[2])>size*.85
                    or box[0]<x1-1 or box[2]>x2+1):
                continue
            if txt[0] in "pPqQ" and not (fields[0].rstrip().endswith((",", ";", "，","；","("))
                                          and fields[1].lstrip().startswith((")", "）",",",";","."))):
                continue
            proposals.setdefault(i,[]).append((j,txt,fields))
    result=list(raw)
    removed=set()
    for i,options in proposals.items():
        if len(options)!=1:
            continue
        j,txt,fields=options[0]
        if sum(1 for rows in proposals.values() for r in rows if r[0]==j)!=1:
            continue
        first=fields[0].rstrip()
        last=fields[1].lstrip()
        text=first+("" if first.endswith("(") else " ")+txt+("" if last.startswith((")", "）",",",";",".")) else " ")+last+"\n"
        r=raw[i]
        result[i]=(r[0],min(r[1],raw[j][1]),r[2],max(r[3],raw[j][3]),text,*r[5:])
        removed.add(j)
    return [r for i,r in enumerate(result) if i not in removed]


def _continued_list_rows(lines, previous, page, width):
    """Use an explicit continuation and both inherited column origins."""
    from .cim import _list_entry, _LIST_TITLE, _title_text
    if not previous or not lines:
        return None
    markers=[a for a in lines if re.fullmatch(
        r"(?i)[(（]?\s*(?:(?:lists?|links?)\s+continued|continued|cont[.]|续表|续页|续上页|接上页|续)\s*[)）]?",a["text"])]
    if not markers:
        # Without a continuation cue, geometric alignment alone cannot
        # carry forward the previous page's decisions.
        if (len(lines)<2 or not all(_list_entry(a["text"]) for a in lines)
                or not all(any(abs(a["bbox"][0]-x)<=18 for a in lines) for x in previous["origins"])):
            return None
        for a in lines:
            a.update(review_columns_from=previous["group"])
        return lines
    content=[a for a in lines if a not in markers]
    if not content or any(_LIST_TITLE.fullmatch(_title_text(a["text"])) for a in content):
        return None
    if max(m["bbox"][3] for m in markers)>min(a["bbox"][1] for a in content):
        return None
    cols=[[],[]]
    for a in content:
        x,_,r,_=a["bbox"]
        possible=[i for i,origin in enumerate(previous["origins"]) if abs(origin-x)<=18]
        if (len(possible)!=1 or not _list_entry(a["text"]) or
                (possible[0]==0 and r>previous["origins"][1]-10)):
            break
        cols[possible[0]].append(a)
    if (abs(previous["width"]-width)>2 or not all(cols) or
            sum(map(len,cols))!=len(content)):
        # Never let the last column's title silently govern an uncertain next page.
        marker=markers[0]
        marker.update(kind="heading",heading_level=1,heading_source="uncertain_continuation")
        for m in markers[1:]:
            m["kind"]="page_marker"
        return [*markers,*content]
    for m in markers:
        m["kind"]="page_marker"
    result=list(markers)
    for i,c in enumerate(cols,1):
        for a in sorted(c,key=lambda v:v["bbox"][1]):
            a.update(column=i,column_group=previous["group"],continued_from=page-1)
            result.append(a)
    return result


def _number_blocks(rows,source_id,page):
    for i,a in enumerate(rows,1):
        parts=[a["source_line"],*a.get("continuations",[])]
        a.update(idx=i,locator=f"{source_id}:p{page}#para{i:02d}",source_blocks=parts,block_ids=parts[:])
    return rows


def _paired_lists(details, width, page, source_id, height=0, previous=None):
    """Read two independently titled lists down each column, even in row-major PDFs."""
    from .cim import _LIST_TITLE, _title_text, _list_entry, _QUALIFIER
    lines=[]
    for block in details:
        if block.get("type")!=0:
            continue
        for j,line in enumerate(block.get("lines",[]),1):
            spans=line.get("spans",[])
            text=_clean_text("".join(sp.get("text","") for sp in spans))
            if not text:
                continue
            if line.get("dir",(1,0))[0]<.999:
                return None
            x,y,r,b=line["bbox"]
            lines.append(dict(text=text,bbox=[round(v,2) for v in (x,y,r,b)],page=page,
                             font_size=round(max(sp["size"] for sp in spans),2),
                             source_line=f"{source_id}:p{page}#b{block['number']+1:02d}.l{j}",
                             kind="para"))
    # Retain page numbering for provenance but exclude it from list membership.
    numbers=[a for a in lines if height and (a["bbox"][1]>.88*height or a["bbox"][3]<.09*height)
             and re.fullmatch(r"(?i)(?:page\s*)?\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?|第\s*\d+\s*页(?:\s*共\s*\d+\s*页)?",a["text"])]
    for a in numbers:
        a["kind"]="page_marker"
    lines=[a for a in lines if a.get("kind")!="page_marker"]
    continued=_continued_list_rows(lines,previous,page,width)
    if continued:
        return _number_blocks(continued+numbers,source_id,page)
    titles=[a for a in lines if _LIST_TITLE.fullmatch(_title_text(a["text"]))]
    # A page title may itself mention lists. Only headings on the same
    # horizontal band with a visible gutter can establish a pair.
    if not 2<=len(titles)<=12:
        return None
    pairs=[]
    for left in titles:
        x,y,r,b=left["bbox"]
        for right in titles:
            u,v,z,w=right["bbox"]
            if u-x>=width*.25 and u-r>=12 and abs(y-v)<=max(b-y,w-v):
                pairs.append((left,right))
    if len(pairs)!=1:
        return None
    left,right=pairs[0]
    x,y,r,b=left["bbox"]
    u,v,z,w=right["bbox"]
    preamble=[]
    columns=[[left],[right]]
    for a in lines:
        if a is left or a is right:
            continue
        l,top,end,bottom=a["bbox"]
        if bottom<min(y,v):
            preamble.append(a)
            continue
        # Do not split mixed layouts, overlapping rows or full-width paragraphs.
        if end<=u-10 and l>=x-25 and top>=b-1:
            columns[0].append(a)
        elif l>=u-10 and top>=w-1:
            columns[1].append(a)
        else:
            return None
    if any(len(c)<2 for c in columns):
        return None
    ordered=sorted(preamble,key=lambda a:a["bbox"][1])
    for a in preamble:
        if a["font_size"]>=max(left["font_size"],right["font_size"]) and (
                _LIST_TITLE.fullmatch(_title_text(a["text"])) or
                (_QUALIFIER.search(a["text"]) and not re.search(r"[.!?。！？]$",a["text"]))):
            a.update(kind="heading",heading_level=1,heading_source="page_title")
    for col,items in enumerate(columns,1):
        items[0].update(kind="heading",heading_level=2,heading_source="column_title")
        for a in sorted(items,key=lambda a:a["bbox"][1]):
            a.update(column=col,column_group=page)
            previous=ordered[-1] if ordered else None
            if (previous and previous.get("column")==col and previous["kind"]=="para" and
                not _list_entry(previous["text"]) and not _list_entry(a["text"]) and
                not re.search(r"[.!?。！？]$",previous["text"]) and
                abs(a["font_size"]-previous["font_size"])<.8 and
                -2<=a["bbox"][1]-previous["bbox"][3]<1.2*a["font_size"] and
                abs(a["bbox"][0]-previous["bbox"][0])<=2*a["font_size"] and
                (_list_entry(previous["text"]+" "+a["text"]) or
                 re.fullmatch(r"[\w-]+\s+connects to\s+[\w-]+\.?",previous["text"]+" "+a["text"]))):
                previous["text"]+=" "+a["text"]
                previous.setdefault("continuations",[]).append(a["source_line"])
                l,t,r,b=previous["bbox"]
                previous["bbox"]=[min(l,a["bbox"][0]),t,max(r,a["bbox"][2]),a["bbox"][3]]
            else:
                ordered.append(a)
    return _number_blocks(ordered+numbers,source_id,page)


def _load_pdf(path: str, source_id: str, warnings: list, pdf_tables: bool = True) -> dict:
    import pymupdf as fitz
    doc = fitz.open(path)
    pages, blocks, tables = [], [], []
    total_pages = doc.page_count
    read_pages = min(total_pages, MAX_PAGES)
    if total_pages > read_pages:
        warnings.append({"file": os.path.basename(path), "issue": "truncated_pages",
                         "detail": "read %d of %d pages (soft cap %d); the rest is recorded as "
                                   "uncertainty instead of silently ignored"
                                   % (read_pages, total_pages, MAX_PAGES)})
    meta = {"page_count": total_pages, "pages_read": read_pages,
            "title": (doc.metadata or {}).get("title") or ""}
    previous_lists=None
    for pno in range(read_pages):
        page = doc[pno]
        pblocks = []
        raw = page.get_text("blocks")
        # font size per block for heading detection
        sizes = {}
        details = []
        try:
            details=page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)["blocks"]
            raw = _inline_statistics(raw, details)
            for blk in details:
                if blk.get("type") != 0:
                    continue
                mx = 0.0
                for line in blk.get("lines", []):
                    for span in line.get("spans", []):
                        mx = max(mx, float(span.get("size", 0)))
                sizes[blk.get("number")] = mx
        except Exception:
            pass
        img_count = 0
        for bi, blk in enumerate(raw):
            x0, y0, x1, y1, text, _bno, btype = blk[:7]
            if btype == 1:
                img_count += 1
                continue
            text = _clean_text(text)
            if not text:
                continue
            pblocks.append({
                "locator": "%s:p%d#b%02d" % (source_id, pno + 1, len(pblocks) + 1),
                "page": pno + 1,
                "idx": len(pblocks) + 1,
                "text": text,
                "bbox": [round(float(x0), 2), round(float(y0), 2),
                         round(float(x1), 2), round(float(y1), 2)],
                "font_size": round(sizes.get(_bno, 0.0), 2),
                "kind": "para",
            })
        # tables (best effort; block text keeps working when this fails)
        try:
            found = page.find_tables().tables if pdf_tables else []
            for ti, tab in enumerate(found):
                rows = tab.extract()
                if not rows:
                    continue
                tid = "%s:p%d#t%d" % (source_id, pno + 1, ti + 1)
                tables.append({"table_id": tid, "page": pno + 1,
                               "bbox": [round(v, 2) for v in tab.bbox],
                               "rows": rows})
        except Exception:
            pass
        pages.append({"page": pno + 1, "block_count": len(pblocks),
                      "image_count": img_count, "chars": sum(len(b["text"]) for b in pblocks)})
        paired = _paired_lists(details, page.rect.width, pno+1, source_id,page.rect.height,previous_lists)
        if paired and any(b.get("heading_source")=="column_title" for b in paired):
            previous_lists=dict(group=pno+1,width=page.rect.width,
                origins=[b["bbox"][0] for b in paired if b.get("heading_source")=="column_title"])
        elif not paired or not any(b.get("continued_from") for b in paired):
            previous_lists=None
        if paired:
            pages[-1].update(reading_order="independent_columns" if previous_lists else "review_continuation",
                             block_count=len(paired))
            blocks.extend(paired)
        else:
            _mark_headings(pblocks)
            blocks.extend(_merge_paragraphs(pblocks, pno + 1, source_id, warnings))
    if blocks and blocks[0].get("font_size"):
        med = _median([b["font_size"] for b in blocks if b["font_size"] > 0] or [0])
        for b in blocks:
            if b.get("kind")=="page_marker":
                continue
            if b["font_size"] and med and b["font_size"] >= med * 1.25 and len(b["text"]) < 160:
                b["kind"] = "heading"
            elif re.match(r"^(Fig(ure)?\.?\s*\d|Table\s*\d|图\s*\d|表\s*\d)", b["text"]):
                b["kind"] = "caption"
    # Bind a bookmark only to an exact, unique heading on the declared page.
    # Text size alone cannot establish nesting across pages or columns.
    index = {}
    for block in blocks:
        index.setdefault((block["page"], " ".join(block["text"].split())), []).append(block)
    try:
        toc = doc.get_toc()
    except (RuntimeError, ValueError):
        toc = []
        warnings.append({"file":os.path.basename(path),"issue":"unreadable_outline"})
    ranks = {}
    for level, title, page_number in toc:
        ranks.setdefault((page_number, " ".join(title.split())),set()).add(level)
    for key, levels in ranks.items():
        matches = index.get(key, [])
        if len(levels)==1 and len(matches)==1 and not matches[0].get("column_group") and matches[0].get("kind")!="page_marker" and 0<len(key[1])<=160:
            matches[0].update(kind="heading", heading_level=next(iter(levels)), heading_source="pdf_outline")
    if not toc:
        # Only use relative sizes when repeated section headings frame smaller
        # sentence text. Ignore isolated display titles, page numbers and captions.
        bodies = [b["font_size"] for b in blocks if b.get("font_size")
                  and re.search(r"[.。!?！？]$",b["text"]) and b["kind"]!="caption"]
        if len(bodies)>=2:
            size=_median(bodies)
            titles=[b for b in blocks if b.get("kind")!="page_marker" and not b.get("heading_level") and not b.get("column") and b.get("font_size",0)>=1.24*size and
                    b["kind"]!="caption" and 2<len(b["text"])<=80 and
                    re.fullmatch(r"[^\d\W][\w /-]*[:：]?",b["text"])]
            levels=sorted({b["font_size"] for b in titles},reverse=True)
            if levels and sum(b["font_size"]==levels[0] for b in titles)>=2:
                for b in titles:
                    b.update(kind="heading",heading_level=levels.index(b["font_size"])+1,
                             heading_source="relative_size")
    doc.close()
    return {"kind": "pdf", "pages": pages, "blocks": blocks,
            "meta": meta, "_tables": tables}


def _mark_headings(pblocks: list[dict]) -> None:
    sizes = [b.get("font_size") or 0 for b in pblocks if (b.get("font_size") or 0) > 0]
    med = _median(sizes)
    for b in pblocks:
        size = b.get("font_size") or 0
        if med and size >= med * 1.25 and len(b["text"]) < 160:
            b["kind"] = "heading"
        elif re.match(r"^(Fig(ure)?\.?\s*\d|Table\s*\d|图\s*\d|表\s*\d)", b["text"]):
            b["kind"] = "caption"


def _merge_paragraphs(pblocks: list[dict], page: int, source_id: str,
                      warnings: list) -> list[dict]:
    """PDF text comes out one block per visual line.  Citations need paragraph-sized
    units, so consecutive lines of the same column and font size are joined with a
    single space.  The original block ids are kept in `block_ids`."""
    merged: list[dict] = []
    for blk in pblocks:
        if not merged:
            merged.append(_as_para(blk, len(merged) + 1, page, source_id))
            continue
        prev = merged[-1]
        same_col = abs((blk["bbox"][0] if blk["bbox"] else 0) -
                       (prev["bbox"][0] if prev["bbox"] else 0)) < 8
        gap = ((blk["bbox"][1] - prev["bbox"][3]) if (blk["bbox"] and prev["bbox"]) else 0)
        size = max(blk.get("font_size") or 0, prev.get("font_size") or 0) or 10
        same_size = abs((blk.get("font_size") or 0) - (prev.get("font_size") or 0)) < 1.2
        ends_open = not re.search(r"[.!?:]$", prev["text"].strip())
        if same_col and same_size and gap < size * 1.35 and prev["kind"] != "heading":
            prev["text"] = (prev["text"].rstrip() + " " + blk["text"].lstrip()).strip()
            prev["block_ids"].append(blk["locator"])
            if blk["bbox"] and prev["bbox"]:
                prev["bbox"][2] = max(prev["bbox"][2], blk["bbox"][2])
                prev["bbox"][3] = max(prev["bbox"][3], blk["bbox"][3])
            prev["font_size"] = max(prev.get("font_size") or 0, blk.get("font_size") or 0)
            continue
        del ends_open
        merged.append(_as_para(blk, len(merged) + 1, page, source_id))
    for para in merged:
        para["locator"] = "%s:p%d#para%02d" % (source_id, page, para["idx"])
    return merged


def _as_para(blk: dict, idx: int, page: int, source_id: str) -> dict:
    return {"locator": "%s:p%d#para%02d" % (source_id, page, idx), "page": page,
            "idx": idx, "text": blk["text"], "bbox": list(blk["bbox"]) if blk["bbox"] else None,
            "font_size": blk.get("font_size"), "kind": blk.get("kind", "para"),
            "block_ids": [blk["locator"]],
            "source_blocks": [blk["locator"]]}


def _median(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    n = len(ordered)
    return ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2


# -------------------------------------------------------------------- docx
def _load_docx(path: str, source_id: str) -> dict:
    import docx
    from docx.opc.exceptions import PackageNotFoundError
    try:
        doc = docx.Document(path)
    except (PackageNotFoundError, KeyError) as exc:
        raise ValueError("invalid DOCX package") from exc
    blocks, tables = [], []
    pi = 0
    for para in doc.paragraphs:
        text = _clean_text(para.text)
        if not text:
            continue
        pi += 1
        style = (getattr(para.style,"name","") or "").lower()
        # Word gives direct outline formatting precedence over inherited style levels.
        from docx.oxml.ns import qn
        nodes = [para._p]
        seen = set()
        current = para.style
        while current is not None and current.style_id not in seen:
            seen.add(current.style_id)
            nodes.append(current.element)
            current = current.base_style
        rank = None
        for node in nodes:
            outline = node.find(qn("w:pPr")+"/"+qn("w:outlineLvl"))
            if outline is not None:
                raw = outline.get(qn("w:val"), "")
                if raw in "0123456789" and len(raw)==1:
                    rank = int(raw)+1
                    break
        if rank is None and (level:=re.fullmatch(r"(?:heading|标题)\s*([1-9])",style)):
            rank=int(level[1])
        # w:outlineLvl=9 is body text even on a styled paragraph.
        kind = "heading" if rank and rank<=9 else "para"
        blocks.append({"locator": "%s:p1#b%02d" % (source_id, pi), "page": 1, "idx": pi,
                       "text": text, "bbox": None, "kind": kind})
        if kind=="heading":
            blocks[-1]["heading_level"]=rank
    for ti, table in enumerate(doc.tables):
        rows = [[_clean_text(c.text) for c in row.cells] for row in table.rows]
        if rows:
            tid = "%s:p1#t%d" % (source_id, ti + 1)
            tables.append({"table_id": tid, "page": 1, "bbox": None, "rows": rows})
            for ri, cells in enumerate(rows, 1):
                text = " | ".join(c for c in cells if c)
                if text:
                    blocks.append({"locator": f"{tid}#row{ri}", "page": 1, "idx": len(blocks)+1,
                                   "text": text, "bbox": None, "kind": "table_row", "cells": cells})
    return {"kind": "docx", "pages": [{"page": 1, "block_count": len(blocks)}],
            "blocks": blocks, "meta": {}, "_tables": tables}


# ------------------------------------------------------------------- xlsx
def _load_xlsx(path: str, source_id: str) -> dict:
    import openpyxl
    from openpyxl.utils.exceptions import InvalidFileException
    try:
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    except (InvalidFileException, KeyError) as exc:
        raise ValueError("invalid or unsupported workbook") from exc
    blocks, tables = [], []
    for si, sheet in enumerate(wb.worksheets):
        rows = []
        row_numbers = []
        for row_number, row in enumerate(sheet.iter_rows(values_only=True), 1):
            cells = ["" if v is None else str(v) for v in row]
            if any(c.strip() for c in cells):
                rows.append(cells)
                row_numbers.append(row_number)
        if not rows:
            continue
        tid = "%s:sh%d" % (source_id, si + 1)
        tables.append({"table_id": tid, "page": si + 1, "bbox": None,
                       "rows": rows, "sheet": sheet.title})
        for row_number, cells in zip(row_numbers, rows):
            text = " | ".join(c for c in cells if c.strip())
            blocks.append({"locator": "%s:sh%d#r%02d" % (source_id, si + 1, row_number),
                           "page": si + 1, "idx": row_number, "text": text,
                           "bbox": None, "kind": "table_row", "cells": cells})
    wb.close()
    return {"kind": "xlsx", "pages": [], "blocks": blocks, "meta": {}, "_tables": tables}


# -------------------------------------------------------------------- csv
def _load_csv(path: str, source_id: str, delimiter: str = ",", verbatim=False) -> dict:
    blocks, tables, rows, record_text = [], [], [], []
    with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        lines = fh.readlines()
        reader = csv.reader(lines, delimiter=delimiter)
        start = 0
        for row in reader:
            if any(c.strip() for c in row):
                rows.append([c.strip() for c in row])
                record_text.append("".join(lines[start:reader.line_num]).rstrip("\r\n"))
            start = reader.line_num
    for ri, cells in enumerate(rows):
        blocks.append({"locator": "%s:r%02d" % (source_id, ri + 1), "page": 1, "idx": ri + 1,
                       "text": record_text[ri] if verbatim else " | ".join(c for c in cells if c),
                       "bbox": None,
                       "kind": "table_row", "cells": cells})
    if rows:
        tables.append({"table_id": "%s:t1" % source_id, "page": 1, "bbox": None,
                       "rows": rows, "header": rows[0] if rows else []})
    return {"kind": "csv", "pages": [{"page": 1, "block_count": len(blocks)}],
            "blocks": blocks, "meta": {"columns": rows[0] if rows else []}, "_tables": tables}


# -------------------------------------------------------------- text / xml
def _load_text(path: str, source_id: str) -> dict:
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        raw = fh.read()
    blocks = _paragraph_blocks(raw, source_id)
    return {"kind": "text", "pages": [{"page": 1, "block_count": len(blocks)}],
            "blocks": blocks, "meta": {}}


def _load_xml(path: str, source_id: str) -> dict:
    from lxml import etree
    is_html=os.path.splitext(path)[1].lower() in (".html",".htm")
    with open(path, "rb") as fh:
        raw=fh.read()
    if is_html:
        # HTML permits void tags and omitted end tags. Never merge head or script text with a list.
        try:
            raw.decode("utf-8-sig")
            encoding="utf-8"
        except UnicodeError:
            encoding=None
        tree=etree.fromstring(raw,etree.HTMLParser(encoding=encoding,no_network=True))
    else:
        tree=etree.fromstring(raw,etree.XMLParser(resolve_entities=False,no_network=True))
    if tree is None:
        raise ValueError("empty document")
    blocks=[]
    headings={"h"+str(i):i for i in range(1,7)}
    containers={"html","body","article","section","div","ul","ol","list","sec","abstract",
                "caption","td","th","li","list-item","p","title","heading","blockquote","main",*headings}
    def append(text,level):
        text=_clean_text(text)
        if not text:
            return
        i=len(blocks)+1
        row=dict(locator=f"{source_id}:p1#b{i:02d}",page=1,idx=i,text=text,bbox=None,
                 kind="heading" if level else "para")
        if level:
            row["heading_level"]=level
        blocks.append(row)
    def tag(el):
        return etree.QName(el).localname.lower() if isinstance(el.tag,str) else ""
    def visit(el,depth):
        key=tag(el)
        if not key or key in {"head","script","style","template","noscript"}:
            return
        depth+=int(key=="sec")
        level=headings.get(key,max(1,depth) if key in ("title","heading") else 0)
        parts=[el.text or ""]
        def collect(node):
            for child in node:
                t=tag(child)
                if t in containers:
                    if key in containers:
                        append("".join(parts),level)
                    parts.clear()
                    visit(child,depth)
                elif t=="br":
                    parts.append("\n")
                elif t and t not in {"head","script","style","template","noscript"}:
                    parts.append(child.text or "")
                    collect(child)
                parts.append(child.tail or "")
        collect(el)
        if key in containers:
            append("".join(parts),level)
    visit(tree,0)
    return {"kind":"xml","pages":[{"page":1,"block_count":len(blocks)}],"blocks":blocks,"meta":{}}


def _load_json(path: str, source_id: str) -> dict:
    data = json.load(open(path, "r", encoding="utf-8"))
    blocks = []

    def walk(node, path):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, "%s.%s" % (path, k) if path else k)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, "%s[%d]" % (path, i))
        else:
            text = str(node)
            if text.strip():
                blocks.append({"locator": "%s:%s" % (source_id, path), "page": 1,
                               "idx": len(blocks) + 1, "text": text, "bbox": None,
                               "kind": "json_leaf", "json_path": path})

    walk(data, "")
    return {"kind": "json", "pages": [{"page": 1, "block_count": len(blocks)}],
            "blocks": blocks, "meta": {}}


def _paragraph_blocks(raw: str, source_id: str) -> list[dict]:
    blocks = []
    # An ATX heading ends at the line break even without a blank line.
    raw = re.sub(r"(?m)^([ \t]{0,3}#{1,6}[ \t]+[^\n]*)$", r"\n\n\1\n\n", raw)
    for para in re.split(r"\n\s*\n", raw):
        text = _clean_text(para)
        if not text:
            continue
        kind = "heading" if re.match(r"^#{1,6}\s", para.strip()) or (
            len(text) < 90 and not re.search(r"[。.!?！？；;]$", text)) else "para"
        blocks.append({"locator": "%s:p1#b%02d" % (source_id, len(blocks) + 1), "page": 1,
                       "idx": len(blocks) + 1, "text": text, "bbox": None, "kind": kind})
    return blocks


def _clean_text(text: str) -> str:
    text = (text or "").replace("\u00a0", " ").replace("\u200b", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ------------------------------------------------------------------ helpers
def all_blocks(materials: dict):
    for src in materials["sources"]:
        for blk in src["blocks"]:
            yield src, blk


def canonical_text(materials: dict, source_id: str, page: int | None = None) -> str:
    parts = []
    for src in materials["sources"]:
        if src["source_id"] != source_id:
            continue
        for blk in src["blocks"]:
            if page is None or blk.get("page") == page:
                parts.append(blk["text"])
    return "\n".join(parts)


def brief(materials: dict, max_chars: int = 1200) -> str:
    lines = []
    for src in materials["sources"]:
        pages = len(src.get("pages", []))
        lines.append("%s  %s  (%s, %d page(s), %d chars, %d blocks)" % (
            src["source_id"], src["path"], src["kind"], pages,
            src.get("char_count", 0), len(src["blocks"])))
    if materials.get("tables"):
        lines.append("tables: %d" % len(materials["tables"]))
    return "\n".join(lines)[:max_chars]


def stats(materials: dict) -> dict:
    kinds = Counter(src["kind"] for src in materials["sources"])
    return {"files": len(materials["sources"]), "kinds": dict(kinds),
            "blocks": sum(len(s["blocks"]) for s in materials["sources"]),
            "chars": sum(s.get("char_count", 0) for s in materials["sources"]),
            "tables": len(materials.get("tables", [])),
            "warnings": len(materials.get("warnings", []))}

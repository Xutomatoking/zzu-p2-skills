"""Run this package's local example and a controlled ablation in fresh directories."""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kernel import ab


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def save(p, data):
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def inventory(folder):
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def invoke(src, folder, base=None):
    folder.mkdir()
    args = [sys.executable, "-B", "-X", "utf8", str(ROOT/"src/reproduce.py"),
            "--input", str(src), "--out", str(folder/"out"), "--work", str(folder/"work")]
    if base:
        args += ["--profile", str(base)]
    with (folder/"run.log").open("wb") as log:
        subprocess.run(args, cwd=folder, stdout=log, stderr=log, check=True)
    return read(folder/"out/result.json")


def measure_native(task, src, out, scores):
    from pptx import Presentation
    from kernel import materials, evidence
    case = read(src/"case.json")
    actual = Presentation(out/"deck.pptx")
    slides = list(actual.slides)
    sources = materials.load(str(src))
    rows = read(out/"slide_evidence.json")["slides"] if (out/"slide_evidence.json").exists() else []
    scores["slide_evidence"] = sum(bool(evidence.verify(r.get("evidence"), sources)["ok"])
                                   for r in rows) / max(1, len(slides))
    if task == "p8":
        outline = read(out/"outline.json") if (out/"outline.json").exists() else {}
        scores["anchored_backup_answers"] = sum(bool(row.get("question")) and
            evidence.verify(row.get("evidence"), sources)["ok"] for row in outline.get("qa_backup", []))
    if task == "p9":
        scores["requested_layouts_used"] = sum(s.slide_layout.name == name for s, name in
                                                 zip(slides, case["constraints"]["layouts"]))
    if task == "p7":
        actual_by_id = {s.slide_id:s for s in slides}
        hits = 0
        for edit in case["edits"]:
            if edit["op"] == "reorder":
                hits += list(actual_by_id) == edit["order"]
            elif edit["slide_id"] in actual_by_id:
                frames = [s.text_frame for s in actual_by_id[edit["slide_id"]].shapes if s.has_text_frame]
                page=actual_by_id[edit["slide_id"]]
                if edit.get("target")=="notes":
                    frames=[page.notes_slide.notes_text_frame] if page.has_notes_slide else []
                if edit["op"]=="write_notes":
                    prefix=edit["before"]+"\n" if edit["mode"]=="append" and edit["before"] else ""
                    hits+=int(bool(frames and frames[0] and frames[0].text==prefix+edit["replacement"]))
                elif edit["op"] == "emphasis":
                    hits += any(edit["text"] == r.text and r.font.bold
                                 for f in frames for p in f.paragraphs for r in p.runs)
                else:
                    hits += (any(edit["replacement"] in f.text for f in frames) and
                             not any(edit["text"] in f.text for f in frames))
        scores["edits_applied"] = hits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="New directory outside the package")
    dest = parser.parse_args().out.resolve()
    if ROOT in dest.parents or dest == ROOT or dest.exists():
        parser.error("Choose a new directory outside the skill folder.")
    cfg = read(ROOT/"docs/control.json")
    task = cfg["task"]
    dest.mkdir(parents=True)
    src = dest/"input"
    src.mkdir()
    for filename in cfg["inputs"]:
        shutil.copyfile(ROOT/"examples"/filename, src/filename)
    if task in ("p7","p9"):
        subprocess.run([sys.executable,"-B",str(ROOT/"examples/make_input.py"),str(src)],check=True)
    before = inventory(src)
    save(dest/"base.json",cfg["control"])
    rows = {}
    is_deck = cfg["control"]["kind"] == "deck"
    measure = ab.score_deck if is_deck else ab.score_figure
    for label, base in [("BASE",dest/"base.json"),("SKILL",None)]:
        folder = dest/label
        result = invoke(src, folder, base)
        if before != inventory(src):
            raise ValueError("Source changed during replay")
        if result.get("status") == "failed":
            raise RuntimeError(str(folder/"out/result.json"))
        scores = measure(str(folder/"out"), cfg["reference"], str(folder/"work"))
        if task in ("p7","p8","p9"):
            measure_native(task,src,folder/"out",scores)
        rows[label] = scores
    bad = dest/"missing"
    bad.mkdir()
    shutil.copyfile(src/"case.json",bad/"case.json")
    negative = invoke(bad,dest/"negative")
    protected = negative.get("status") in ("partial","failed") and negative.get("reason_code") not in (None,"internal_error")
    summary = {"task":task,"inputs":before,"rows":rows,"delta":ab.compare(rows),
               "missing_material":{"status":negative.get("status"),"code":negative.get("reason_code"),
                                   "detected":protected}}
    save(dest/"report.json",summary)
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    return 0 if protected and rows["SKILL"]["status"]=="success" else 1


import json,sys,re
from pathlib import Path
from xml.etree import ElementTree as ET

def inspect_delivery(root):
    def read(name):
        return json.loads((root/name).read_text(encoding="utf-8-sig"))
    r=read("result.json")
    a=r.get("artifacts") or {}
    q=r.get("qa") or {}
    issues=[]
    counts={}
    def check(ok,key):
        if not ok: issues.append(key)
    check(r.get("status")=="success","status")
    exports=a.get("exports") or []
    check(bool(exports),"no exports")
    import hashlib
    declared=[e if isinstance(e,str) else e["path"] for e in exports]
    inventory=a.get("delivery_sha256")
    if inventory is not None:
        check(set(declared)==set(inventory) and len(declared)==len(inventory),"export inventory")
    if a.get("pdf"):
        check(a["pdf"] in declared,"PDF manifest")
    for rel,entry in zip(declared,exports):
        f=root/rel
        if not f.is_file():
            issues.append(rel)
            continue
        meta=entry if isinstance(entry,dict) else {}
        size=f.stat().st_size
        check(size and meta.get("bytes",size)==size and meta.get("all_checks_ok") is not False,rel)
        if inventory is not None:
            digest=hashlib.sha256()
            with f.open("rb") as stream:
                for chunk in iter(lambda:stream.read(1048576),b""):
                    digest.update(chunk)
            check(digest.hexdigest()==inventory.get(rel),"content "+rel)
        if rel.lower().endswith(".pdf"):
            import pymupdf
            try:
                with pymupdf.open(f) as doc:
                    check(len(doc)==meta.get("pages",1)==q.get("deck",{}).get("slides",1),"PDF pages")
            except (RuntimeError,ValueError,pymupdf.FileDataError):
                issues.append("PDF unreadable")
    counts["exports"]=len(exports)
    if not a.get("editable") or not (root/a["editable"]).is_file():
        return dict(issues=issues+["editable"],counts=counts)
    path=root/a["editable"]
    if path.suffix.lower()==".svg":
        svg=ET.parse(path)
        ids={x.get("data-el") for x in svg.iter() if x.get("data-el")}
        for k in ("overlaps","offcanvas","text_overflow","unfitted_panels","edge_crossings"):
            check(not q.get("geometry",{}).get(k),k)
        check(q.get("legend_consistent") is not False,"legend")
        if (root/"provenance.json").exists():
            elements=read("provenance.json").get("elements",[])
            main=[e for e in elements if re.fullmatch(r"(?:n_E|e_R)\d+",e.get("element",""))]
            counts["mapped"]=len(main)
            for e in main:
                check(e["element"] in ids and e.get("locator") and e.get("quote"),e["element"])
        if "edge_readback" in q:
            edges=q["edge_readback"]
            drawn={i for i in ids if re.fullmatch(r"e_R\d+",i)}
            check(drawn=={e["edge"] for e in edges},"edge inventory")
            for e in edges:
                check(e.get("ok"),e["edge"])
            counts["edges"]=len(edges)
            labels={''.join(x.itertext()).strip() for x in svg.iter() if re.fullmatch(r"n_E\d+_t0",x.get("data-el",""))}
            counts["labels"]=sorted(labels)
        if "data_binding" in q:
            marks=q["data_binding"]["marks"]
            counts["marks"]=len(marks)
            for m in marks:
                check(m["mark"] in ids and m.get("values") and m.get("source",{}).get("locator"),m["mark"])
        if "step_sequence" in q:
            steps=q["step_sequence"]["steps"]
            counts["steps"]=len(steps)
            for s in steps:
                check(s.get("source",{}).get("locator"),s["id"])
        check(q.get("source_rows_match") is not False,"source rows")
        if "three_act" in q:
            for k in ("question","method","result"):
                rows=q["three_act"].get(k,[])
                counts[k]=len(rows)
                check(rows and all(e.get("row_matches") is not False for e in rows),k)
            check(not q.get("comparison_issues"),"comparison")
    elif path.suffix.lower()==".pptx":
        from pptx import Presentation
        slides=list(Presentation(path).slides)
        counts["pages"]=len(slides)
        check(len(slides)==q.get("deck",{}).get("slides"),"page count")
        if a.get("selection"):
            sel=read(a["selection"])
            for i,row in enumerate(sel["selected"],1):
                loc=row.get("locator")
                check(loc and loc not in sel.get("excluded_reference_blocks",[]),f"source {i}")
            counts["claims"]=len(sel["selected"])
        if a.get("edit_log"):
            log=read(a["edit_log"])
            check(not log.get("rejected"),"rejected edits")
            check([s.slide_id for s in slides]==[s["slide_id"] for s in sorted(log["slides"],key=lambda x:x["after_position"])],"page order")
            by_id={s.slide_id:s for s in slides}
            final_edits={}
            for c in log.get("text_changes",[]):
                final_edits[tuple(c.get(k) for k in ("slide_id","target","shape","paragraph", "cell") if k!="cell") + (str(c.get("cell")),)]=c
            for change in final_edits.values():
                if change.get("target")!="slide" or change.get("cell") is not None or not change.get("after"):
                    continue
                slide=by_id.get(change["slide_id"])
                hits=[shape for shape in slide.shapes if shape.name==change["shape"] and shape.has_text_frame] if slide else []
                if len(hits)!=1:
                    check(False,f'ambiguous shape {change["slide_id"]} {change["shape"]}')
                else:
                    j=change.get("paragraph",1)-1
                    pars=hits[0].text_frame.paragraphs
                    check(0<=j<len(pars) and change["after"]==pars[j].text,f'edited text {change["slide_id"]} {change["shape"]}')
            for s in log["slides"]:
                check(s["targeted"] or s["before"]==s["after"],f'unrequested edit {s["slide_id"]}')
        if a.get("outline"):
            rows=read(a["outline"])["slides"]
            duration=sum(s["minutes"] for s in rows)
            counts["talk_minutes"]=round(duration,2)
            check(abs(duration-q["deck"]["talk_minutes"])<=.01*len(rows),"timing")
            for s in rows:
                check(s.get("question") and s.get("evidence",{}).get("locator"),f'outline {s["no"]}')
        if a.get("template_report"):
            rows=read(a["template_report"]).get("slides",[])
            counts["layouts"]=len(rows)
            check(len(rows)==len(slides),"layout count")
            for pos,s in enumerate(rows,1):
                i=s.get("slide",pos)
                check(1<=i<=len(slides) and slides[i-1].slide_layout.name==s["layout"] and s.get("required_placeholders_inherited") is not False and not s.get("fallbacks"),f"layout {i}")
    return dict(issues=issues,counts=counts,uncertainty=len(r.get("uncertainty") or []))


if __name__ == "__main__":
    if len(sys.argv) in (3,4) and sys.argv[1]=='--verify-delivery':
        result=inspect_delivery(Path(sys.argv[2]))
        if len(sys.argv)==4:
            spec=read(Path(sys.argv[3]))
            actual=read(Path(sys.argv[2])/'result.json')
            errors=result['issues']
            if 'case_id' in spec and spec['case_id']!=actual.get('case_id'):
                errors.append('case_id mismatch')
            fields=spec.get('output_contract') or []
            if isinstance(fields,dict):
                fields=fields.get('fields',list(fields))
            if not isinstance(fields,list) or not all(isinstance(k,str) for k in fields):
                errors.append('review output_contract format')
            else:
                for k in fields:
                    if k not in actual or actual[k] is None:
                        errors.append('missing field '+k)
                    elif isinstance(actual[k],dict) and actual[k].get('status')=='unresolved':
                        errors.append('unresolved field '+k)
            for k in (actual.get('_contract_report') or {}).get('unresolved',[]):
                errors.append('review '+str(k))
        print(json.dumps(result,ensure_ascii=False))
        sys.exit(int(bool(result['issues'])))
    sys.exit(main())

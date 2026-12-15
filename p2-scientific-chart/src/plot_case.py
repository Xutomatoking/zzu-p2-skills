"""Draw from a work-directory recipe, or verify a saved interval figure against the original case."""
import argparse
from functools import partial
import hashlib
import json
from pathlib import Path
import sys
import tempfile


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replay(input_dir, directory, work, execute):
    """Rebuild in isolation. Compare scientific records, provenance and rendered files separately."""
    import pymupdf
    from PIL import Image, ImageChops
    from interval_chart import audit_marks
    original=read(directory/"result.json")
    stats=read(directory/"statistics.json")
    recipe=directory/"chart_recipe.json"
    report=dict(case_id=original["case_id"],status=original["status"],checks={},changed_groups=[],
                scope="核对本环境下重新读取的源表、统计口径、图元和成品。不能独立证明统计方法或选表正确。")
    checks=report["checks"]
    checks["recipe"]=digest(recipe)==original.get("recipe_sha256")
    binding=audit_marks(directory/"figure.svg",stats["groups"])
    checks["saved_geometry"]=binding["ok"]
    if not binding["ok"]:
        report["geometry_issues"]=binding["failed"]
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        out=Path(tmp)/"rebuilt"
        fresh=execute(input_dir,out,Path(tmp)/"work",recipe)
        if fresh["status"]=="failed":
            report.update(ok=False,rebuild_reason=fresh["reason"])
            return report
        checks["case"]=fresh["case_id"]==original["case_id"] and fresh["case_files"]==original["case_files"]
        checks["source_files"]=fresh["sources"]==original["sources"]
        checks["status"]=fresh["status"]==original["status"]
        checks["statistics"]=stats==read(out/"statistics.json")
        checks["mapping"]=fresh["export_checks"]["binding"]==original["export_checks"]["binding"]
        checks["contract"]=all(original.get(k)==fresh.get(k) for k in fresh["_contract_report"]["mapped"])
        checks["svg"]=digest(directory/"figure.svg")==digest(out/"figure.svg")
        checks["notes"]=digest(directory/"notes.md")==digest(out/"notes.md")
        before={r["group"]:r for r in stats["groups"]}
        after={r["group"]:r for r in read(out/"statistics.json")["groups"]}
        by_group={r["group"]:r for r in fresh["export_checks"]["binding"]["groups"]}
        for key in dict.fromkeys([*before,*after]):
            a,b=before.get(key,{}),after.get(key,{})
            fields=["mean","lower","upper","error","n","unit","error_kind","rows",
                    "missing_rows","source_fields","source_cells","x_value","category_index","series_index"]
            diff={k:dict(saved=a.get(k),current=b.get(k)) for k in fields if a.get(k)!=b.get(k)}
            if diff:
                report["changed_groups"].append(dict(group=key,changes=diff,
                    svg_ids=by_group.get(key,{}).get("svg_ids",[]),source_rows=b.get("rows",a.get("rows"))))
        # PDF file IDs may vary; compare the actual page, vector content and live text.
        with pymupdf.open(directory/"figure.pdf") as saved, pymupdf.open(out/"figure.pdf") as new:
            def signature(doc):
                page=doc[0]
                return (len(doc),page.rect,page.get_text("words"),page.get_drawings(),
                        page.get_pixmap(dpi=150,alpha=False).digest)
            checks["pdf"]=signature(saved)==signature(new)
        for suffix in ("png","tif","tiff"):
            path=out/("figure."+suffix)
            if path.exists():
                with Image.open(path) as new, Image.open(directory/path.name) as saved:
                    checks[suffix]=(saved.mode==new.mode and saved.size==new.size
                                    and saved.info.get("dpi")==new.info.get("dpi")
                                    and ImageChops.difference(saved,new).getbbox() is None)
    report["ok"]=all(checks.values())
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--plan",type=Path,help="JSON: interval_chart and optional constraints")
    mode.add_argument("--verify",type=Path,help="saved output directory to compare against a fresh build")
    parser.add_argument("--input",type=Path,default="/input")
    parser.add_argument("--work",type=Path,default="/app/work")
    parser.add_argument("--out",type=Path,default="/app/output")
    args=parser.parse_args()
    sys.dont_write_bytecode=True
    root=Path(__file__).resolve().parents[1]
    sys.path.insert(0,str(root))
    from kernel import runner
    from interval_chart import run_case
    profile=read(root/"profiles/p2_chart.json")
    def execute(source,out,work,plan):
        return runner.guard(partial(run_case,plan_file=plan),profile,str(source),str(out),str(work),"auto",None,True)
    if args.verify:
        try:
            if (args.work.resolve().is_relative_to(args.input.resolve())
                    or args.work.resolve().is_relative_to(args.verify.resolve())):
                raise ValueError("验证时 work 需与输入和交付目录分开。")
            args.work.mkdir(parents=True,exist_ok=True)
            report=replay(args.input,args.verify,args.work,execute)
        except (OSError,ValueError,KeyError,TypeError,IndexError,RuntimeError,AttributeError) as exc:
            report=dict(ok=False,reason=str(exc))
        print(json.dumps(report,ensure_ascii=False,indent=2))
        return 0 if report["ok"] else 1
    result=execute(args.input,args.out,args.work,args.plan)
    print(json.dumps({k:result.get(k) for k in ("case_id","status","reason")}))


if __name__=="__main__":
    sys.exit(main())


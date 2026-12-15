#!/usr/bin/env python3
"""Entry point installed at /skills/weekly-skill.

Reads /input (case.json + task.md + material), writes /app/output, always exits 0:
a crash scores zero, an honest partial result can still be reviewed.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.dont_write_bytecode = True
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from kernel import runner  # noqa: E402
from kernel.util import read_json  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default=os.environ.get("INPUT_DIR", "/input"))
    ap.add_argument("--out", default=os.environ.get("OUTPUT_DIR", "/app/output"))
    ap.add_argument("--work", default=os.environ.get("WORK_DIR", "/app/work"))
    ap.add_argument("--stage", default="auto", choices=["auto", "prepare", "build"])
    ap.add_argument("--cim", default=None, help="agent-authored content model / deck spec")
    ap.add_argument("--profile", default=None, help="override profile json")
    ap.add_argument("--source-svg", help="original SVG path relative to input")
    ap.add_argument("--revision-plan", help="edit JSON under the work directory")
    args = ap.parse_args()

    profile_path = args.profile or os.path.join(ROOT, "profiles", 'p3_pathway' + ".json")
    profile = read_json(profile_path)
    if profile is None:
        print("profile missing: %s" % profile_path, file=sys.stderr)
        return 1
    if profile.get("id") in ("p1", "p2", "p3", "p4", "p5"):
        from kernel.reliability import load_case, InputIssue
        try:
            case = load_case(args.input)
        except InputIssue:
            case = None
        if args.source_svg or args.revision_plan:
            from pathlib import Path
            import tempfile, shutil
            def apply_revision(*unused, **kwargs):
                config = load_case(args.input)
                base = Path(args.input).resolve()
                work = Path(args.work).resolve()
                out = Path(args.out).resolve()
                src = (base / (args.source_svg or "")).resolve()
                plan = Path(args.revision_plan or "").resolve()
                if (not src.is_relative_to(base) or src.suffix.lower() != ".svg" or not src.is_file()
                        or not plan.is_relative_to(work) or not plan.is_file() or plan.suffix.lower() != ".json"
                        or out.is_relative_to(base) or work.is_relative_to(base)):
                    raise InputIssue("constraint_conflict", "原图应位于输入目录，计划应位于独立的工作目录。")
                given = config.get("svg_revision") or {}
                if given.get("source") and (base/given["source"]).resolve()!=src:
                    raise InputIssue("constraint_conflict", "工单指定的原图与参数不一致。")
                # Keep inputs read-only. The staged tree preserves paths for all evidence and table lookups.
                with tempfile.TemporaryDirectory(dir=work) as folder:
                    root = Path(folder)
                    for f in base.rglob("*"):
                        if f.is_file() and f.resolve().is_relative_to(base):
                            dst=root/f.relative_to(base)
                            dst.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copyfile(f, dst)
                    import uuid
                    name = "plan_"+uuid.uuid4().hex+".json"
                    shutil.copyfile(plan,root/name)
                    config["svg_revision"]=dict(given,source=src.relative_to(base).as_posix(),plan=name)
                    if profile["id"]=="p2":
                        from chart_revision import run_case
                    else:
                        from edit_svg import run_case
                    return run_case(config,str(root),args.out,args.stage)
            result = runner.guard(apply_revision,profile,args.input,args.out,args.work,args.stage,args.cim,True)
            print(json_brief(result))
            return 0
        if isinstance(case, dict) and "svg_revision" in case:
            if profile.get("id")=="p2":
                from chart_revision import run_case
            else:
                from edit_svg import run_case
            result = run_case(case, args.input, args.out, args.stage)
            print(json_brief(result))
            return 0
    case_config = read_json(os.path.join(args.input, "case.json"), {}) if profile.get("id") == "p2" else {}
    if isinstance(case_config, dict) and "interval_chart" in case_config and args.stage == "auto" and not args.cim:
        from interval_chart import run_case
        result = runner.guard(run_case, profile, args.input, args.out, args.work, args.stage, args.cim, True)
    elif profile.get("kind") == "deck":
        from kernel import deck
        result = deck.run(profile, args.input, args.out, args.work,
                          stage=args.stage, cim_path=args.cim, quiet=True)
    else:
        result = runner.guard(runner.run_figure, profile, args.input, args.out, args.work,
                              args.stage, args.cim, True)
    if args.stage != 'prepare' and result.get('qa',{}).get('edge_readback'):
        try:
            from edge_proof import build
            build(args.out,args.work,result)
        except (OSError,ValueError,KeyError,TypeError,AttributeError,ArithmeticError,IndexError,SyntaxError) as err:
            print("Optional review unavailable:",type(err).__name__,file=sys.stderr)
    print(json_brief(result))
    return 0


def json_brief(result: dict) -> str:
    import json
    return json.dumps({"case_id": result.get("case_id"), "status": result.get("status"),
                       "contract_fields": (result.get("_contract_report") or {}).get("fields"),
                       "contract_covered": (result.get("_contract_report") or {}).get("covered")},
                      ensure_ascii=False)


if __name__ == "__main__":
    sys.exit(main())

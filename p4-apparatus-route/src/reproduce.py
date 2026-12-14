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
    args = ap.parse_args()

    profile_path = args.profile or os.path.join(ROOT, "profiles", 'p4_apparatus' + ".json")
    profile = read_json(profile_path)
    if profile is None:
        print("profile missing: %s" % profile_path, file=sys.stderr)
        return 1
    if profile.get("id") in ("p1", "p2", "p3", "p4", "p5"):
        case = read_json(os.path.join(args.input, "case.json"), default={})
        if isinstance(case, dict) and "svg_revision" in case:
            if profile.get("id")=="p2":
                from chart_revision import run_case
            else:
                from revise_route import run_case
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
        from footprint import run_figure
        result = runner.guard(run_figure, profile, args.input, args.out, args.work,
                              args.stage, args.cim, True)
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

"""Run a work-directory interval chart plan against an unmodified case directory."""
import argparse
from functools import partial
import json
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True, help="JSON: interval_chart and optional constraints")
    parser.add_argument("--input", default="/input")
    parser.add_argument("--work", default="/app/work")
    parser.add_argument("--out", default="/app/output")
    args = parser.parse_args()
    sys.dont_write_bytecode = True
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    from kernel import runner
    from interval_chart import run_case
    profile = json.loads((root / "profiles/p2_chart.json").read_text(encoding="utf8"))
    result = runner.guard(partial(run_case, plan_file=args.plan), profile, args.input,
                          args.out, args.work, "auto", None, True)
    print(json.dumps({k: result.get(k) for k in ("case_id", "status", "reason")}))


if __name__ == "__main__":
    main()

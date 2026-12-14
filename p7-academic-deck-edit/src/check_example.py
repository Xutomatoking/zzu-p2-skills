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
                if edit["op"] == "emphasis":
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


if __name__ == "__main__":
    sys.exit(main())

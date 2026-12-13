"""Budget checks and a local stopwatch. The clock measures presses, never speech quality."""
import hashlib
from decimal import Decimal
import json
import math
import re
import time


def estimate(text):
    han = len(re.findall(r"[一-鿿]", text))
    words = len(re.findall(r"[a-zA-Z]+|\d+(?:\.\d+)?", text))
    return math.ceil(han * 60 / 220 + words * 60 / 120 + 3)


def fingerprint(slides):
    return hashlib.sha256(json.dumps([s["claim"] for s in slides],ensure_ascii=False).encode()).hexdigest()


def plan(slides, constraints, budget, weights):
    key = fingerprint(slides)
    laps = constraints.get("rehearsal_seconds")
    if laps is not None:
        if (not isinstance(laps,list) or len(laps)!=len(slides) or
            any(type(v) not in (int,float) or not 0<v<86400 for v in laps) or
            constraints.get("rehearsal_sha256",key)!=key):
            raise ValueError("排练计时需按当前主张顺序逐页填写正秒数，且与所给摘要一致。")
    rows=[]
    for i,s in enumerate(slides):
        text=s["claim"]
        minimum=estimate(text)
        rows.append(dict(page=i+1,estimated_seconds=minimum,
                         required_seconds=laps[i] if laps else minimum))
    # The presentation planner stores centiminutes. Keep per-page minima when feasible.
    units=[math.ceil(Decimal(str(r["required_seconds"]))/Decimal("0.6")) for r in rows]
    slack=budget-sum(units)
    if slack>=0:
        schedule=[u+round(slack*sum(weights[:i+1])/sum(weights))-round(slack*sum(weights[:i])/sum(weights))
                  for i,u in enumerate(units)]
    else:
        schedule=[1+round((budget-len(rows))*sum(units[:i+1])/sum(units))-
                  round((budget-len(rows))*sum(units[:i])/sum(units)) for i in range(len(rows))]
    elapsed=0
    for i,(s,r,u) in enumerate(zip(slides,rows,schedule)):
        s.update(no=i+1,minutes=u/100,start_min=elapsed/100,end_min=(elapsed+u)/100)
        elapsed+=u
        cut=max(0,round(r["required_seconds"]-u*.6,2))
        r.update(target_seconds=round(u*.6,2),cut_seconds=cut)
        label="输入排练记录" if laps else "主张朗读估算"
        s["notes"]+=f"\n{label} {r['required_seconds']:g} 秒，目标 {r['target_seconds']:g} 秒。"
        if cut:
            s["notes"]+=f"需压缩约 {cut:g} 秒，保留主张和限定条件，将展开讨论放入备答。"
    return dict(source="provided_laps" if laps else "claim_estimate",rehearsal_sha256=key,
                page_count=len(rows),pages=rows,budget_seconds=round(budget*.6,2),
                required_seconds=round(sum(r["required_seconds"] for r in rows),2),fits=slack>=0)


def short_script(slides,backup,pace,role,question,citation):
    """Keep cited wording intact. Never replace a recorded overrun with an estimate."""
    def source(row):
        return row["evidence"].get("locator","").split(":")[0]
    if not all(s["evidence"].get("checked") for s in slides):
        return
    script=[]
    placed={s["evidence"]["quote"] for s in slides}
    for i,(slide,timing) in enumerate(zip(slides,pace["pages"])):
        lines=[slide]
        candidates=[b for b in backup if b["evidence"].get("checked") and
                    source(b)==source(slide) and b["evidence"]["quote"] not in placed]
        if i==0 and slide["narrative_role"] in ("method","progress"):
            questions=[b for b in candidates if question.search(b["evidence"]["quote"])]
            if len(questions)==1:
                lines.insert(0,questions[0])
        if slide["narrative_role"]=="result":
            limits=[b for b in candidates if role(b["evidence"]["quote"])=="limit"]
            if len(limits)==1:
                lines.append(limits[0])
        quotes=[s["evidence"]["quote"] for s in lines]
        placed.update(quotes)
        text=" ".join(quotes)
        sources=[citation(s["evidence"]) for s in lines]
        script.append(dict(page=i+1,text=text,sources=sources,target_seconds=timing["target_seconds"],
                           estimated_seconds=estimate(text),needs_rehearsal=True))
        slide["notes"]+="\n压缩试讲稿（待复测）\n"+text+"\n依据 "+"、".join(sources)
    pace["short_script"]=script
    pace["short_script_verified"]=False
    pace["script_sha256"]=script_hash(script)


def script_hash(script):
    content=[[r["page"],r["text"],r["sources"],r["target_seconds"]] for r in script]
    return hashlib.sha256(json.dumps(content,ensure_ascii=False).encode()).hexdigest()


def recheck_short(slides,pace,record):
    check=pace["recheck"]={"reason":"压缩稿或计时记录不匹配"}
    script=pace.get("short_script")
    if not script or not isinstance(record,dict) or record.get("script_sha256")!=script_hash(script):
        return
    seconds=record.get("seconds")
    source=record.get("source")
    if (source not in ("stopwatch","synthetic_audio","simulation","manual") or
        not isinstance(seconds,list) or len(seconds)!=len(script) or
        any(type(t) not in (int,float) or not 0<t<86400 for t in seconds)):
        check["reason"]="无效计时来源或逐页秒数"
        return
    pages=[dict(page=r["page"],seconds=t,over_seconds=max(0,t-r["target_seconds"])) for r,t in zip(script,seconds)]
    ok=all(p["over_seconds"]==0 for p in pages) and math.fsum(seconds)<=pace["budget_seconds"]
    check.update(source=source,script_sha256=script_hash(script),pages=pages,seconds=math.fsum(seconds),
                 reason="逐页计时均符合预定时段" if ok else "仍有超时页面")
    pace["short_script_verified"]=ok
    pace["original_fits"]=pace["fits"]
    pace["fits"]=ok
    for s,r,p in zip(slides,script,pages):
        r["needs_rehearsal"]=not ok
        label="压缩试讲稿（复测通过）" if ok else "压缩试讲稿（仍需重测）"
        s["notes"]=s["notes"].replace("压缩试讲稿（待复测）",label)
        s["notes"]+=f"\n本页复测 {p['seconds']:g} 秒（{source}），目标 {r['target_seconds']:g} 秒。"



if __name__=="__main__":
    import sys
    from pathlib import Path
    spec=json.loads(Path(sys.argv[1]).read_text(encoding="utf8"))
    slides=spec["slides"]
    script=spec["pacing"].get("short_script") if "--short" in sys.argv else None
    if "--short" in sys.argv and not script:
        raise SystemExit("当前提纲没有待复测的压缩稿。")
    durations=[]
    input("回车开始，每页讲完按回车。")
    start=time.monotonic()
    for s in slides:
        prompt=script[len(durations)]["text"] if script else s["claim"]
        input(f"{s['no']}  {prompt}")
        now=time.monotonic()
        durations.append(round(now-start,3))
        start=now
    if script:
        print(json.dumps(dict(short_rehearsal=dict(source="stopwatch",seconds=durations,script_sha256=script_hash(script)))))
    else:
        print(json.dumps(dict(rehearsal_seconds=durations,rehearsal_sha256=fingerprint(slides))))

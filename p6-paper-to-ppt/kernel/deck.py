"""Deck pipeline: paper -> slide specs -> vector pages -> PPTX + PDF + PNG.

The deck spec is authored by the agent (`work/deck.json`) from prompts/deck.md and
then *verified* here: every slide claim needs a quotable source, the notes must not
repeat the slide, the slide count and the time budget must match the case
constraints, and the PPTX has to reopen cleanly.
"""
from __future__ import annotations

import io
import os
import re
import math
import time

from . import figures
from . import evidence as ev_mod
from . import fonts as fonts_mod
from . import materials as mat_mod
from . import exportcheck, pdfout, pptxout, raster, scene as scene_mod
from .reliability import InputIssue, explain, load_case, material_issue, require_material
from .textfit import TextEngine
from .util import ensure_dir, now_iso, read_json, write_json, write_text

INK = "#1A1A1A"
MUTED = "#5B6472"
CARD = "#F2F5F9"
LINE = "#D7DEE8"


# --------------------------------------------------------------- deck spec
def load_spec(work_dir: str, materials: dict, constraints: dict, profile: dict,
              explicit: str | None = None, stage: str = "build") -> dict:
    if profile.get("spec_mode") == "rules":
        return rules_spec(materials, constraints, profile)
    path = explicit or os.path.join(work_dir, "deck.json")
    if os.path.exists(path):
        spec = read_json(path, None)
        if spec and spec.get("slides"):
            meta = dict(spec.get("meta") or {})
            if not explicit and stage == "auto" and meta.get("producer") == "rules":
                return rules_spec(materials, constraints, profile)
            if explicit or not meta.get("producer"):
                meta["producer"] = "agent"
            spec["meta"] = meta
            return spec
    return rules_spec(materials, constraints, profile)


_CI_LABEL = r"(?:\bCI\b|\bconfidence\s+interval\b|置信区间)"
_SIDE_RESULT = re.compile(r"探索性|次要(?:结局|指标|终点)|exploratory|secondary (?:outcome|endpoint)", re.I)
_EXPENSE = re.compile(r"投入|工时|预算|成本|工作量|workload|staff time|cost|budget|expenses?", re.I)


def _compatible_detail(claim, detail):
    """Avoid attaching other outcomes, populations or costs purely by proximity."""
    if bool(_SIDE_RESULT.search(detail)) != bool(_SIDE_RESULT.search(claim)):
        return False
    if bool(_EXPENSE.search(detail)) != bool(_EXPENSE.search(claim)):
        return False
    if _priority(detail) == 3 and _priority(claim) != 3:
        return False
    return True


def _citation(ev):
    locator = ev.get("locator") or ""
    if locator and ev.get("checked") and all(isinstance(ev.get(k), int) for k in ("char_start", "char_end")):
        return f'{locator}[{ev["char_start"]}:{ev["char_end"]}]'
    return locator


def _discussion(claim, role):
    """A question, never an inferred finding. Keep the language of the source slide."""
    prompts = [
        ("contribution", r"estimator.*(?:irregular|uneven)|估计量.*不等间隔", "How does the estimator handle uneven sampling?", "估计量如何处理不等间隔的观测？"),
        ("contribution", r".", "What changes compared with the existing approach?", "这项贡献改变了已有方法的哪个环节？"),
        ("context", r"whether|是否", "Which outcome would answer this question?", "用哪个指标检验这一问题？"),
        ("method", r"random|assign|分组|分配", "What was assigned, and what was measured?", "分配单位与观测单位是否一致？"),
        ("method", r"calibrat|校准", "How sensitive is the comparison to the reference standard?", "改变校准基准会怎样影响比较？"),
        ("result", _CI_LABEL, "Which effects remain consistent with the interval?", "区间允许哪些方向和幅度的差异？"),
        ("limit", r"only|仅|不宜推广", "Where would this finding need independent validation?", "推广到哪些场景还要重新验证？")]
    for target,pattern,en,zh in prompts:
        if role == target and re.search(pattern, claim, re.I):
            return zh if re.search(r"[一-鿿]", claim) else en
    return ""


_PAPER_PRIMARY = re.compile(
    r"\b(?:primary|main) (?:results?|outcomes?|end ?points?|estimates?)\b|主要(?:结果|结局|指标|终点)", re.I)
_PAPER_REFERENCE = re.compile(r"(?:\bfig(?:ure)?\.?|\btable|[图表])\s*\d+[a-z]?", re.I)


def _paper_body_result(text, section):
    """A result needs an observation or an explicit source visual, not a plan."""
    if section not in ("body", "result", "results", "结果", "discussion", "讨论", "conclusion", "conclusions", "结论"):
        return False
    if not _PAPER_PRIMARY.search(text) or _SIDE_RESULT.search(text):
        return False
    if (_RESEARCH_QUESTION.search(text) or _priority(text) == 3 or _cited_report(text)
            or re.search(r"\b(?:defined as|planned|would|will|power calculation|earlier|previous|prior|protocol|targeted|"
                         r"sensitivity analys\w*|as a sensitivity check|post[- ]hoc|consistent with the primary|"
                         r"(?:primary|main) results? (?:was|were|remained) unchanged)\b"
                         r"|定义为|计划|拟采用|预期|样本量|敏感性分析|事后分析|与主要结果一致", text, re.I)):
        return False
    return bool(_PAPER_REFERENCE.search(text) or
                re.search(r"\b(?:did not differ|no (?:significant )?difference|not significant|no effect)\b"
                          r"|未见显著|差异不显著|无显著|未观察到", text, re.I) or
                (re.search(r"\d", text) and _talk_role(text) == "result"))


def _paper_story(materials, sents, target, constraints):
    """Reserve evidential slots for one full paper. Keep original PDF spans intact."""
    if not 4 <= target <= 14 or constraints.get("figure_map"):
        return
    # Both standalone headings and IEEE-style inline abstracts occur in PDFs.
    markers=re.compile(r"^(?:abstract|摘要)(?:\s*[:：—–-]\s*|\s*$)",re.I)
    papers=[(src,i) for src in materials["sources"] for i,b in enumerate(src["blocks"])
            if b.get("page",1) in (1,2,None) and markers.match(b["text"].strip())]
    if len(papers)!=1:
        return
    src,idx=papers[0]
    blocks=src["blocks"]
    if re.fullmatch(r"abstract|摘要",blocks[idx]["text"].strip(),re.I):
        idx+=1
    if idx>=len(blocks) or len(sents)<target:
        return
    key=blocks[idx]["locator"]
    headings={}
    part="body"
    for block in blocks:
        label=" ".join(block["text"].split())
        match=re.match(r"^(?:\d+(?:\.\d+)*\.?\s+)?(limitations?(?: and conclusion)?|conclusions?|discussion|methods?|results?|局限性|结论|讨论|方法|结果)(?: and discussion|与讨论)?(?:[.:：。]|$)",label,re.I)
        if match:
            part=match[1].lower()
        headings[block["locator"]]=part
    abstract=[i for i,r in enumerate(sents) if r["locator"]==key]
    if len(abstract)<2:
        return
    body=[i for i,r in enumerate(sents) if r["locator"] in headings and i>abstract[-1]
          and _priority(r["text"])!=3 and not _cited_report(r["text"]) and not re.match(r"^[a-z]",r["text"])]
    body_results = [i for i in body if _paper_body_result(
        " ".join(sents[i]["text"].split()), headings[sents[i]["locator"]])]
    if not body_results and (len(abstract)<4 or len(sents)<target*3):
        return
    def hits(pattern,indices):
        return [i for i in indices if re.search(pattern," ".join(sents[i]["text"].split()),re.I)]
    numeric=hits(r"\bp\s*[=<>≤≥]\s*0?\.\d+|\d+(?:\.\d+)?\s*[%％]|\d+\.\d+\s+[a-zA-Z]{2,}|(?:accuracy|score|mean|平均|得分|准确率).{0,35}\d+\.\d+",abstract)
    # PDF line breaks may split "primary outcome". Normalize for selection only.
    labels = {i: " ".join(sents[i]["text"].split()) for i in abstract + body_results}
    primary = {i for i, text in labels.items() if _PAPER_PRIMARY.search(text)}
    results = list(body_results)
    for i in abstract:
        text = labels[i]
        if _priority(text) == 3 or _cited_report(text) or _RESEARCH_QUESTION.search(text) or re.search(
                r"^.{0,20}(?:training examples|were enrolled)|\b(?:earlier|prior|previous) (?:review|meta-analysis|study|trial)\b",
                text, re.I):
            continue
        if i in primary and _talk_role(text) == "method":
            continue
        if i in numeric or (i in primary and _talk_role(text) == "result"):
            results.append(i)
    if not results:
        return
    # Keep a secondary finding from displacing the primary estimate. Within a
    # tier still report failed replication before follow-up power calculations.
    nulls=hits(r"\b(?:did not replicate|not replicated|no significant|not significant|failed to replicate)\b|未能复现|无显著",results)
    def result_rank(i):
        text = labels[i]
        # A precise estimate beats a bare pointer. Keep the plot/table when
        # that's the only place the main outcome was actually reported.
        estimate = re.search(r"\bCI\b|置信区间|[%％]|\d+\.\d+|\bp\s*[=<>]", text, re.I)
        replication=re.search(r"\b(?:did not replicate|failed to replicate|not replicated)\b|未能复现",text,re.I)
        return (bool(_SIDE_RESULT.search(text)), not replication, i not in primary, i not in nulls,
                i in primary and not estimate, i in primary and not _PAPER_REFERENCE.search(text))
    results.sort(key=result_rank)
    questions=hits(r"[?？]$|\bwe (?:ask|investigate|examine|study)\b|研究问题|是否",abstract)
    methods=hits(r"\bwe (?:propose|design|compare|test|introduce|use|develop|present|apply|train|evaluate|extract|measure)|is trained|本研究采用|我们提出",abstract+body)
    if body_results:
        methods=[i for i in methods if i not in body_results]
        methods += [i for i in body if headings[sents[i]["locator"]] in ("method","methods","方法")
                    and i not in methods and _talk_role(sents[i]["text"])=="method"]
    limits=hits(r"\b(?:analysis is limited|study is only|does not mean|we do not claim|is limited to|only applies|we did not|we leave|only tested)\b|不能推断|仅限于",body)
    limits=hits(r"\b(?:could not rule out|cannot rule out|limited to|cannot exclude|not generalizable)\b|无法排除|仅限于",abstract)+limits
    limits.extend(i for i in body if headings[sents[i]["locator"]].startswith(("limitation","局限"))
                  and len(sents[i]["text"])>48)
    limits+=hits(r"\blimitation\b|\bcannot (?:infer|establish|exclude|generalize)|\bdoes not (?:establish|imply|show)|\bwe (?:plan|intend) to|仅限于|无法推断|不能推广",body)
    conclusions=hits(r"\b(?:these findings|our results|we found|we show|in this work|in conclusion)\b|本研究表明|结果提示",abstract+body)
    captions=hits(r"^(?:Figure|Fig\.|图)\s*\d+[a-z]?[:：. ]",body)
    story=[]
    def choose(ids,role):
        if len(story)>=target:
            return
        for n in ids:
            row=sents[n]
            if not any(r["text"]==row["text"] for r in story):
                story.append(dict(row,story_role=role))
                return
    choose(questions or abstract,"context")
    context=[n-1 for n in nulls if n == results[0] and n-1 in abstract and re.match(r"^(?:It|This)\b",sents[n]["text"],re.I)]
    choose(context or methods,"method")
    choose(results,"result")
    choose(limits,"limit")
    choose(results,"result")
    choose(captions,"diagram")
    choose(conclusions,"result")
    choose(methods,"method")
    for n in results:
        choose([n],"result")
    for n in abstract+body:
        if len(story)>=target:
            break
        if not _cited_report(sents[n]["text"]) and _talk_role(sents[n]["text"]) in ("result","method") and not re.match(
                r"^(?:Table|表)\s*\d",sents[n]["text"],re.I):
            choose([n],_talk_role(sents[n]["text"]))
    if len(story)==target:
        story.sort(key=lambda row:("context","method","diagram","result","limit").index(row["story_role"]))
        if any(sents[i]["text"]==r["text"] for i in body_results for r in story):
            on_screen={r["text"] for r in story}
            for row in story:
                row["paper_report"] = True
                if row["story_role"]=="method":
                    # Let the speaker give a concrete design detail from the same paper.
                    detail=next((sents[i] for i in body if
                        headings[sents[i]["locator"]] in ("method","methods","方法")
                        and sents[i]["text"] not in on_screen and len(sents[i]["text"])<=150
                        and not _PAPER_REFERENCE.search(sents[i]["text"])
                        and _compatible_detail(row["text"],sents[i]["text"])
                        and re.search(r"\b(?:measured|matched|assigned|paired|recorded|sampled|randomi[sz]ed)\b|测量|配对|随机|采样|记录",sents[i]["text"],re.I)),None)
                    if detail:
                        row["speaker_detail"]=detail
                        on_screen.add(detail["text"])
        return [[r] for r in story]


def rules_spec(materials: dict, constraints: dict, profile: dict) -> dict:
    """Group source sentences by paragraph, then apply the slide budget."""
    use_evidence = profile["deck"].get("evidence", True)
    paper = use_evidence and profile.get("id") == "p6"
    boundary = r"(?<=[.!?])(?<!\bFig\.)(?<!\bTab\.)"
    if paper:
        boundary += r"(?<!\bet\sal\.)"
    boundary += r"\s+|(?<=[。！？])"
    sents = []
    excluded = []
    for src in materials.get("sources", []):
        bibliography = False
        for blk in src.get("blocks", []):
            if use_evidence:
                label = blk["text"].strip().strip("# ：:。.")
                if re.fullmatch(r"(?:[0-9.]+\s*)?(?:references|bibliography|works cited|literature cited|参考文献|引用文献)",label,re.I):
                    bibliography = True
                elif bibliography and re.match(r"^(?:appendix|supplementary|附录|补充材料)",label,re.I):
                    bibliography = False
                if bibliography:
                    excluded.append(blk["locator"])
                    continue
            if blk.get("kind") not in ("para", "heading", "caption") or (
                    use_evidence and blk.get("kind") == "heading"):
                continue
            body = blk["text"]
            prose = paper and src.get("ext") in (".txt",".md",".markdown",".docx")
            if prose and re.search(r"自建(?:同构)?(?:示例|案例)|仅供测试|sample (?:document|fixture)",body,re.I) and re.search(
                    r"官方案例|正式答案|测试说明|not (?:an? )?official",body,re.I):
                excluded.append(blk["locator"])
                continue
            if use_evidence and (blk["kind"] == "caption" or prose):
                # Keep the figure/table identifier with its caption title, verbatim.
                title = re.match(r"(?:fig(?:ure)?\.?|table)\s+\d+[a-z]?\.\s+[^.!?]+[.!?]", body, re.I)
                if title:
                    sents.append({"text": title[0], "locator": blk["locator"]})
                    body = body[title.end():]
            for s in re.split(boundary, body, flags=re.I):
                s = s.strip()
                min_length = 8 if re.search(r"[\u3400-\u9fff]", s) else 22
                if min_length <= len(s) <= (310 if profile.get("id")=="p6" and blk.get("page")==1 else 240):
                    sentence={"text": s, "locator": blk["locator"]}
                    # A result with its own uncertainty belongs to a separate
                    # claim even when a text export merged the whole paragraph.
                    if prose and re.search(rf"\bp\s*[=<>≤≥]\s*0?\.\d+|\d+(?:\.\d+)?[%％]\s*{_CI_LABEL}",s,re.I) and not _cited_report(s):
                        sentence["standalone_result"]=True
                    sents.append(sentence)
    target = int(constraints.get("slide_count") or 10)
    if use_evidence:
        # Reserve space for reported observations, then restore the paper's order.
        # Headings and damaged text do not make independent scientific claims.
        sents = [s for s in sents if re.search(r"[^.!?。！？][.!?。！？]$", s["text"])
                 and re.search(r"[^\W\d_]", s["text"]) and "??" not in s["text"]]
        cited = re.compile(r"(?:\bfig(?:ure)?\.?|\btable|图|表)\s*\d|\b[np]\s*[=<>]\s*\d|\d+(?:\.\d+)?[- ]fold", re.I)
    # One slide carries a claim plus up to two following sentences from the SAME
    # paragraph. Sentences are never stitched across paragraphs and never rewritten.
    pages: list[list[dict]] = []
    i = 0
    while i < len(sents):
        group = [sents[i]]
        j = i + 1
        while (j < len(sents) and sents[j]["locator"] == sents[i]["locator"]
               and not sents[j].get("standalone_result") and not sents[i].get("standalone_result")
               and len(group) < 3):
            group.append(sents[j])
            j += 1
        pages.append(group)
        i = j
    while use_evidence and pages and len(pages) < target:
        widest = max(range(len(pages)), key=lambda index: len(pages[index]))
        if len(pages[widest]) < 2:
            break
        pages.insert(widest + 1, [pages[widest].pop()])
    audience = str(constraints.get("audience") or "")
    specialist = _technical_audience(audience)
    decision_maker = bool(re.search(r"manage|decision|committee|executive|管理|领导|决策|委员会", audience, re.I))
    # Dense abstracts can hide the main estimate behind prior work or a diagram.
    # Promote independent sentences before the paragraph budget is applied.
    dense = False
    if use_evidence and target > 1 and len(sents) > target:
        distinct = {}
        for item in sents:
            distinct.setdefault(" ".join(item["text"].split()), item)
        paragraph_roles = {}
        for item in distinct.values():
            paragraph_roles.setdefault(item["locator"], set()).add(_talk_role(item["text"]))
        dense = len(distinct) >= target and (bool(excluded) or any(
            "result" in roles and len(roles) >= 3 for roles in paragraph_roles.values()))
        if dense:
            pages = [[item] for item in distinct.values()]
    if use_evidence and len(pages) > target:
        mapping = constraints.get("figure_map") or {}
        def rank_group(group):
            text = group[0]["text"]
            requested = isinstance(mapping,dict) and any(
                re.search(re.escape(label)+r"(?![a-z0-9])",text,re.I) for label in mapping)
            # Prefer an explicit sampling restriction over a general mention of uncertainty.
            scope = _talk_role(text)=="limit" and re.search(
                r"\bonly\b|single[- ]site|limited to|not randomi[sz]ed|仅限|仅来自|不宜推广|未随机",text,re.I)
            return (_priority(text)==3 or (paper and _cited_report(text)), not requested, _priority(text),not scope,
                    not any(cited.search(s["text"]) for s in group))
        ranked = sorted(range(len(pages)),key=lambda i:rank_group(pages[i]))
        roles = {i: "context" if paper and _cited_report(page[0]["text"]) else _talk_role(page[0]["text"])
                 for i, page in enumerate(pages)}
        order = ("result","decision","limit","method","context") if decision_maker else ("result","method","limit","context")
        selected = []
        if specialist or decision_maker or any(roles[i] == "result" for i in ranked):
            for role in order:
                matches = [i for i in ranked if roles[i] == role]
                if matches:
                    selected.append(matches[0])
        selected += [i for i in ranked if i not in selected]
        kept = selected[:target]
        if dense and not decision_maker and {"method", "result", "limit"} <= {roles[i] for i in kept}:
            sequence = ("context", "method", "result", "limit", "decision")
            kept.sort(key=lambda i: (sequence.index(roles[i]), i))
        elif not decision_maker:
            kept.sort()
        pages = [pages[i] for i in kept]
    else:
        pages = pages[:target]
    if use_evidence and profile.get("id")=="p6" and not decision_maker:
        story=_paper_story(materials,sents,target,constraints)
        if story:
            pages=story
    scope_targets = None
    if paper and (constraints.get("_display_refs") or (
            not constraints.get("figure_map") and any(re.search(
                r"\bCI\b|confidence\s+interval|置信区间",r["text"],re.I) for r in sents))):
        if os.path.isfile(os.path.join(os.path.dirname(__file__), "..", "src", "paper_sources.py")):
            from src.paper_sources import reserve_references, refine_sections
        else:
            from package_src.p6.src.paper_sources import reserve_references, refine_sections
        reserve_references(pages, sents, constraints.get("_display_refs",[]), target, _priority, _talk_role, _cited_report)
        if not decision_maker:
            scope_targets=refine_sections(pages, sents, materials, _cited_report,
                                          interval_only=not constraints.get("_display_refs"))
    per = round(float(constraints.get("duration_min") or 12) / max(1, target), 2)
    slides = []
    visible = {item["text"] for group in pages for item in group}
    noted = set()
    for i, group in enumerate(pages):
        s = group[0]
        claim = s["text"] if use_evidence else s["text"][:110]
        locator = s["locator"]
        support = [g["text"] for g in group[1:]]
        # the note must add something the slide does not already say: where the claim
        # comes from, what boundary it has, and what the audience may ask.  Copying the
        # sentence would fail the note-vs-body check (and would be useless on stage).
        note = ("本页主张来自 %s 的这一句；讲的时候先给结论，再补一句它的边界——"
                "原文只在这里支持这个说法，超出这句的推断不要讲。可能被问：这句的证据"
                "在哪一段、有没有对照组。" % locator)
        note_evidence = None
        if use_evidence:
            support = [t for t in support if _compatible_detail(claim, t)]
            same_block = [t for t in sents if t["locator"] == locator and t != s
                          and not (paper and scope_targets and any(t["text"]==entry["quote"]
                                   for entry in scope_targets.get("unresolved_interval",[])))
                          and _compatible_detail(claim, t["text"])
                          and _topic_overlap(claim, t["text"])
                          and (t["text"] not in visible or t["text"] in support)
                          and t["text"] not in noted and _priority(t["text"]) < 3
                          and (not dense or _talk_role(t["text"]) == _talk_role(claim))
                          and not (t["text"] in support and _result_number(t["text"]))]
            if len(pages) == 1:
                # A one-slide summary needs its supporting observations on the slide.
                # Only use additional, undisplayed evidence in its speaker notes.
                same_block = [t for t in same_block if t["text"] not in support]
            focus = min(same_block, key=lambda t: (
                t["text"] in support,
                {"limit": 0, "method": 1, "result": 2}.get(_talk_role(t["text"]), 3)),
                default=None)
            role = s.get("story_role") or _talk_role(claim)
            if role=="diagram":role="method"
            instruction = {"limit": "说明材料给出的适用范围，并指出尚未检验的条件。",
                           "method": "介绍观测或校准方式，再解释它如何限定本页比较。",
                           "result": "请听众核对原文的观测、数值及比较对象。",
                           "decision": "对照材料区分已经取得的结果与尚待决定的下一步。",
                           "context": "用原段落交代本页结论的背景。"}[role]
            question = ("在现有证据下可以作出哪项决定，哪些范围还需验证？" if decision_maker else
                        "如果重复这项观测，哪些方法或条件需要与原文一致？" if specialist else
                        "哪个观测支持本页结论，哪些条件限定它？")
            if role == "context" and (re.search(r"是否|whether", claim, re.I) or (paper and "能否" in claim)):
                instruction = "先界定要检验的问题，暂不预设效果。"
                question = "哪一个结局指标能够直接回答这个问题？"
            if role == "method" and re.search(r"分配|分组|assign|randomi[sz]", claim, re.I):
                instruction = "指出分配单位，再说明两组如何形成。"
                question = "分配单位和分析单位是否一致？"
            if role == "limit":
                question = "哪些人群或场景还需要独立验证？"
            if role == "result" and re.search(_CI_LABEL, claim, re.I):
                instruction = "先读出估计值和单位，再说明区间两端允许的效应。"
                question = "区间能排除对实际应用有影响的差异吗？"
            if role=="result" and (re.search(r"no (?:statistically )?significant difference|无显著差异|差异不显著",claim,re.I)
                                   or (paper and "差异无统计学意义" in claim)):
                instruction="同时读出比较值与原文的不显著结论，不能由此宣称两组等效。"
                question="现有数据能排除多大的差异，是否事先定义了等效界值？"
            if paper and s.get("paper_report"):
                if role=="method" and re.search(r"match|pair|配对|匹配",claim,re.I):
                    instruction="指出每一对观测是如何形成的，说明配对要控制的变异来源。"
                    question="配对后还有哪些差异会影响比较？"
                if role=="method" and re.search(r"not randomly assigned|not randomi[sz]ed|未随机|非随机",claim,re.I):
                    instruction="交代组间匹配的依据，说明非随机分配仍可能留下混杂。"
                    question="哪些未观测因素还可能影响组间差异？"
                if role=="result" and _PAPER_REFERENCE.search(claim) and not re.search(
                        r"\bCI\b|置信区间|significant|显著|无统计学意义", claim, re.I):
                    instruction="先说明结局怎样测量，再请听众在原始图表里找到对应读数。"
                    if re.search(r"\bsecondary\b|次要",claim,re.I):
                        instruction="明确这是次要结局。对照原表中的组名和单位，单独说明它与主要结局的方向。"
                    question="比较对象和计量单位是否一致，能否判断估计的不确定性？"
                if role=="limit":
                    instruction="回到开场问题，把回答限定在已观察的人群、时间和场景中。"
                    question="若要推广结论，下一次研究应优先改变哪个条件？"
            if i + 1 < len(pages):
                next_role = pages[i+1][0].get("story_role") or _talk_role(pages[i+1][0]["text"])
                if next_role=="diagram":next_role="method"
                instruction += {"method": "下面说明如何进行比较。",
                                "result": "接着看观察结果。",
                                "limit": "下一页说明结论适用于哪些条件。",
                                "decision": "接下来讨论可以采取的行动。",
                                "context": "下面补充研究背景。"}[next_role]
            if s.get("story_role")=="diagram":
                instruction="核对图号，区分图中编码与作者的解释。"
                question="图注说明的是研究设计还是实际观测？"
            if s.get("story_role")=="limit" and re.search(r"we (?:plan|intend) to",claim,re.I):
                instruction="把计划中的扩展与本次已经验证的结果分开。"
                question="有哪些后续任务尚未验证？"
            note = instruction + " 准备回答：" + question
            if paper and s.get("speaker_detail"):
                focus=s["speaker_detail"]
            rec = {"quote": focus["text"], "locator": focus["locator"]} if focus else {}
            checked = ev_mod.verify(rec, materials) if focus else {"ok": False}
            if checked["ok"]:
                noted.add(focus["text"])
                note_evidence = dict(rec, checked=True, char_start=checked["char_start"],
                                     char_end=checked["char_end"])
                support = [b for b in support if b != focus["text"]]
                label=s.get("detail_label","方法补充") if paper and s.get("speaker_detail") else "同段补充"
                if label=="先导研究归属":
                    note += f"\n先导研究（{_citation(note_evidence)}）只用于交代研究背景，不能将其结果当作本次试验的观察值。"
                else:
                    note += f"\n{label}（{_citation(note_evidence)}）：{focus['text']}"
                if label=="次要结局限定":
                    note += "\n表中次要结局单独解读，不能替代主要终点。"
        slides.append({"no": i + 1, "kind": "claim", "claim": claim,
                       **({"story_role":s["story_role"]} if "story_role" in s else {}),
                       **({"paper_report":True} if paper and s.get("paper_report") else {}),
                       **({"note_evidence": note_evidence} if note_evidence else {}),
                       "bullets": support,
                       "evidence": {"quote": s["text"], "locator": locator},
                       **({"question": question, "discussion": _discussion(claim, role)} if use_evidence else {}),
                       "notes": note, "minutes": per})
    if use_evidence and slides and (specialist or decision_maker):
        main_role = "result" if decision_maker else "method"
        weights = [2 if _talk_role(s["claim"]) == main_role else 1 for s in slides]
        _allocate_minutes(slides, round(float(constraints.get("duration_min") or 12)*100), weights)
    return {"title": "Automatic deck", "slides": slides,
            "meta": {"producer": "rules", "minutes": constraints.get("duration_min"), "excluded_reference_blocks":excluded,
                     **({"scope_targets":scope_targets} if scope_targets else {})}}


# ------------------------------------------------------------------ layout
# Body geometry is shared by the editable deck and the vector preview.
MARGIN = 56
GUTTER = 16
STEP = 8
CLAUSE = re.compile(r"[,;，；](?!\d)")
_NUMBER = r"[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?"
_QUALIFIER = r"(?:[<>]=?|[≤≥≈~]|at (?:least|most)|(?:less|more) than|up to)"
_RANGE = r"(?:–|—|-|to\b|through\b|±|至|到)"
MEASURE = re.compile(
    r"(?<![A-Za-z0-9_.,])(?:" + _QUALIFIER + r"\s*)?" + _NUMBER
    + r"(?:\s*[%％]?\s*" + _RANGE + r"\s*" + _NUMBER + r")?"
    + r"(?:[-‑ ]fold\b|\s*[%％×倍])", re.I)
CONDITION = re.compile(
    r"\s*(?:(?:O2|CO2|oxygen|serum|FCS|FBS|air|CI|confidence|credible|prediction)\b"
    r"|置信|可信区间|预测区间)", re.I)
CAPTION = re.compile(r"^(?:figure|fig\.?|table)\s*\d+[a-z]?\.", re.I)


def _result_number(claim):
    for match in MEASURE.finditer(claim):
        if not CONDITION.match(claim[match.end():]):
            return match.group()
    return ""


def _measure_caption(sentence):
    # Preserve a contiguous quote. Never turn a negated change into a headline.
    value=_result_number(sentence)
    if not value:
        return value
    if re.search(r"\b(?:no|not|without|may|might|could|if|neither|expected|predicted)\b|无|未|不|可能|预计",sentence,re.I):
        return value
    suffix=sentence.partition(value)[2]
    match=re.match(r"\s+(?:drop|increase|decrease|decline|reduction|rise|gain|loss)\b",suffix,re.I)
    return value+match[0] if match else value


def _parts(text):
    # Parenthetical statistics belong with their qualifiers, including their commas.
    start = depth = 0
    pieces = []
    for i, char in enumerate(text):
        if char in "(（[":
            depth += 1
        elif char in ")）]":
            depth = max(0, depth - 1)
        elif not depth and CLAUSE.match(text, i):
            if text[start:i].strip():
                pieces.append(text[start:i + 1].strip())
            start = i + 1
    if text[start:].strip():
        pieces.append(text[start:].strip())
    return pieces


def _figure_caption(slide, materials):
    """Use the actual panel legend when the cited caption contains paired panels."""
    ev = slide.get("evidence") or {}
    title = ev.get("quote") or ""
    if not CAPTION.match(title):
        return
    for _, block in mat_mod.all_blocks(materials):
        if block["kind"] != "caption" or not block["text"].startswith(title):
            continue
        if ev.get("locator") and block["locator"] != ev["locator"]:
            continue
        panels = re.match(r"\s*(\(A\)\s+.+?[.!?])\s+(\(B\)\s+.+?[.!?])(?=\s|$)",
                          block["text"][len(title):])
        if panels:
            slide["caption_heading"] = title
            slide["caption_panels"] = list(panels.groups())
            ev.update(quote=block["text"][:len(title) + panels.end()], locator=block["locator"])
            ev.pop("char_start", None)
            ev.pop("char_end", None)
        return


def _page_content(slide):
    ev = slide.get("evidence") or {}
    claim = slide.get("claim") or ""
    quote = ev.get("quote") or ""
    # A supplied paraphrase stays in the outline. Typeset the cited wording.
    if slide.get("caption_panels") and (slide.get("caption_heading") or "") in quote and all(
            panel in quote for panel in slide["caption_panels"]):
        return slide["caption_heading"], slide["caption_panels"]
    text = quote or claim
    body = [b for b in slide.get("bullets", []) if b and b != text]
    return text, body


def _choose_layout(slide, history, figure):
    if figure:
        left = slide.get("layout") == "figure_left" or history[-1:] == ["figure_right"]
        return ["figure_left" if left else "figure_right"]
    text, body = _page_content(slide)
    choices = []
    if any(_result_number(s) for s in [text, *body]):
        choices.append("number")
    if _talk_role(text) == "limit" or re.search(r"\bbut was not\b", text, re.I):
        choices.append("quote")
    if body or _parts(text)[1:] or _talk_role(text) == "method":
        choices.append("list")
    if body or (figures.REFERENCE.search(text) and _short_title(text, compact=True) != text):
        choices.append("two_col")
    choices.append("statement")
    requested = slide.get("layout")
    if requested in choices:
        choices.remove(requested)
        choices.insert(0, requested)
    return sorted(choices, key=lambda c: history[-1:] == [c])


class _DeckMetrics(TextEngine):
    """Use the actual embedded face and advance widths, including bold."""
    def __init__(self, engine):
        super().__init__(engine.fontset)
        self.faces = {}

    def face(self, text, weight):
        path = self.path_for(text)
        if weight == "bold":
            key = "cjk_bold" if re.search(r"[\u3000-\u9fff\uff00-\uffef]", text) else "latin_bold"
            path = self.fontset.get(key) or path
        if path not in self.faces:
            import pymupdf
            self.faces[path] = pymupdf.Font(fontfile=path)
        return self.faces[path]

    def width(self, text, size_pt, weight="regular"):
        return self.face(text, weight).text_length(text, fontsize=size_pt)

    def lines(self, text, size, width, weight):
        lines = []
        for paragraph in text.splitlines():
            line = ""
            for token in re.findall(r"[\u3000-\u9fff\uff00-\uffef]|[^\s\u3000-\u9fff\uff00-\uffef]+|[^\S\n]+", paragraph):
                if line.strip() and self.width((line + token).rstrip(), size, weight) > width:
                    lines.append(line.rstrip())
                    line = ""
                line += token if line else token.lstrip()
            if line.strip():
                lines.append(line.rstrip())
        return lines


def _short_title(claim: str, limit: int = 12, compact: bool = False) -> str:
    """Keep an exact prefix ending at punctuation or before a trailing modifier."""
    if re.search(r"[一-鿿]", claim) and re.search(r"置信区间|可信区间|\bCI\b", claim, re.I):
        return claim
    if not compact and len(claim.split()) <= limit:
        return claim
    # Parenthetical statistics, units and compound identifiers stay together.
    depth = 0
    cuts = []
    for match in re.finditer(r"[()（）\[\]]|[,;:，；：](?!\d)|\s+(?=(?:at|in|during|for|by|but|where|when)\s)", claim, re.I):
        token = match.group()
        if token in ("(", "（", "["):
            depth += 1
        elif token in (")", "）", "]"):
            depth = max(0, depth - 1)
        elif not depth:
            cut = match.start()
            prefix = claim[:cut]
            if re.search(r"[一-鿿]", prefix) and len(prefix.strip()) < 9:
                continue
            if 3 <= len(prefix.split()) <= limit and claim[cut:].strip():
                cuts.append((not token.isspace(), cut))
    if cuts:
        return claim[:max(cuts)[1]]
    # An indivisible clause stays intact. Its word count is reported in uncertainty.
    return claim


class _Page:
    def __init__(self, canvas, profile, metrics):
        self.w, self.h = canvas["w"], canvas["h"]
        self.pitch = (self.w - 2 * MARGIN + GUTTER) / 12
        self.top = 48
        self.bottom = STEP * math.floor((self.h - 56) / STEP)
        self.accent = profile["deck"].get("accent", "#12355B")
        self.min_pt = profile["deck"].get("min_pt", 9)
        self.base_pt = profile["deck"].get("body_pt", 20)
        self.metrics = metrics
        self.items = []
        self.omissions = []

    def box(self, col=0, span=12, top=None, bottom=None):
        y = self.top if top is None else top
        return (MARGIN + col * self.pitch, y, span * self.pitch - GUTTER,
                (self.bottom if bottom is None else bottom) - y)

    def rect(self, name, box, fill):
        self.items.append(scene_mod._rect_item(name, *box, fill=fill, sw=0))

    ROLE_CAP = {"claim": 28, "lead": 28, "heading": 28, "quote": 22, "measure": 28,
                "clause": 16, "detail": 16, "conditions": 16, "panel": 16,
                "reference": 16}

    def text(self, name, text, box, size, bold=False, color=INK, panel=None, inset=0,
             whole=False, min_size=0, cjk_spacing=False):
        if not text:
            return
        cap = next((v for k, v in self.ROLE_CAP.items() if name.startswith(k)), 16)
        size = min(size, cap)
        x, y, w, h = box
        weight = "bold" if bold else "regular"
        available = w - 2 * inset
        source = text
        minimum = max(self.min_pt, min_size, 16 if whole else 0)
        if whole:
            while size > minimum and any(self.metrics.width(line, size, weight) > available - 1
                                         for line in text.splitlines()):
                size -= 1
        face = self.metrics.face(text, weight)

        def measure(pt):
            lines = self.metrics.lines(text, pt, available - 1, weight)
            asc = math.ceil(face.ascender * pt / STEP) * STEP
            desc = math.ceil(-face.descender * pt / STEP) * STEP
            leading = max(1, round(1.04 * pt / STEP)) * STEP
            if cjk_spacing:
                leading = math.ceil(1.22 * pt / STEP) * STEP
            height = asc + desc + max(0, len(lines) - 1) * leading
            if lines and height <= h - 2 * inset and all(
                    self.metrics.width(line, pt, weight) <= available - 1 for line in lines):
                return lines, asc, leading, height
            return None

        while True:
            low, high = minimum, max(size, minimum)
            plan = measure(low)
            if plan:
                while high - low >= 1:
                    trial = math.ceil((low + high) / 2)
                    candidate = measure(trial)
                    if candidate:
                        low, plan = trial, candidate
                    else:
                        high = trial - 1
                lines, asc, leading, height = plan
                pt = low
                break
            clauses = _parts(text)
            if whole or min_size or len(clauses) < 2:
                raise InputIssue("constraint_conflict", "完整分句在最小字号下仍放不进文本框。", text=source)
            text = text[:text.rfind(clauses[-1])].rstrip(" ,;，；")
        if not whole and text != source:
            self.omissions.append(source[len(text):])
        start = y + STEP * math.floor((h - height) / (2 * STEP))
        if panel:
            # The coloured cell hugs its contents (one baseline of padding per side).
            pad = min(start - y, inset)
            self.rect(name + "_panel", (x, start - pad, w, height + 2 * pad), panel)
        for j, line in enumerate(lines):
            item = scene_mod._text_item(name + "_" + str(j), x + inset,
                                        start + asc + leading * j, line, pt,
                                        fill=color, weight=weight)
            family = "cjk_family" if re.search(r"[\u3000-\u9fff\uff00-\uffef]", line) else "latin_family"
            item.update(w=available, font_name=self.metrics.fontset[family], box=list(box))
            if whole and j == 0:
                # PDF uses measured baselines; PowerPoint wraps the same source in one frame.
                item.update(frame_text=text, frame_leading=leading,
                            frame_height=(len(lines) - 1) * leading + pt * 1.6)
            elif whole:
                item["frame_continuation"] = True
            self.items.append(item)

    def compose(self, layout, text, body, figure):
        x, y, w, h = self.box()
        def rows(contents, left, top, width, bottom, bullets=False, panel=None, min_size=0):
            if not contents:
                return
            height = STEP * math.floor((bottom - top) / (STEP * len(contents)))
            for i, clause in enumerate(contents):
                row_y = top + i * height
                indent = 24 if bullets else 0
                self.text("detail%d" % i, clause, (left + indent, row_y, width - indent, height),
                          16, panel=panel, inset=8 if panel else 0, min_size=min_size)
                if bullets:
                    first = next(it for it in self.items if it["id"] == "detail%d_0" % i)
                    self.rect("bullet%d" % i, (left + 8, first["y"] - 8, 4, 4), self.accent)

        if layout.startswith("figure_"):
            if figure.get("mapped") and not body:
                # Preserve the paper's observation as a single editable title.
                title_h = 64 if len(self.metrics.lines(text, 20, w-1, "bold")) <= 2 else 104
                self.text("claim", text, (x,y,w,title_h), 24, True, min_size=18)
                space = h - title_h - GUTTER
                scale = min(w / figure["width"], space / figure["height"])
                if scale <= 0:
                    raise InputIssue("constraint_conflict", "模板不足以同时容纳原图和主张。")
                iw, ih = scale * figure["width"], scale * figure["height"]
                self.items.append(dict(t="image", id="figure", src=figure["src"],
                    x=x+(w-iw)/2,y=y+title_h+GUTTER+(space-ih)/2,w=iw,h=ih))
                return
            caption = figure["caption"]
            prose = [s for s in [text, *body] if s not in caption]
            # Keep short supporting sentences beside their nearest paragraph.
            # If the caption is the only paragraph, attach them to it.
            paragraphs = []
            for sentence in prose:
                if len(sentence.split()) < 6:
                    if paragraphs:
                        paragraphs[-1] += " " + sentence
                    else:
                        caption += " " + sentence
                else:
                    paragraphs.append(sentence)
            if len(caption.split()) < 6 and paragraphs:
                caption += " " + paragraphs.pop(0)
            fw = STEP * round(w * (.5 if paragraphs else .75) / STEP)
            left = layout == "figure_left"
            tx, tw = (x + fw + GUTTER if left else x), w - fw - GUTTER
            fx = x if left else x + tw + GUTTER
            # Measure the entire legend before allocating the rest of the column to art.
            lines = self.metrics.lines(caption, 16, fw - 1, "regular")
            face = self.metrics.face(caption, "regular")
            caption_h = STEP * (math.ceil(face.ascender * 16 / STEP)
                                + math.ceil(-face.descender * 16 / STEP)) + 16 * (len(lines) - 1)
            art_h = h - caption_h - GUTTER
            if art_h <= 0:
                raise InputIssue("constraint_conflict", "完整图注与图片无法在同一栏放下。")
            scale = min(fw / figure["width"], art_h / figure["height"])
            iw = scale * figure["width"]
            ih = iw * figure["height"] / figure["width"]
            self.items.append(dict(t="image", id="figure", src=figure["src"],
                                   x=fx + (fw-iw)/2, y=y + art_h-ih, w=iw, h=ih))
            if paragraphs:
                height = h / len(paragraphs)
                for i, paragraph in enumerate(paragraphs):
                    self.text("claim" if i == 0 else "detail%d" % i, paragraph,
                              (tx, y + i * height, tw, height), 16, whole=True)
            self.text("caption", caption, (fx, self.bottom-caption_h, fw, caption_h),
                      16, whole=True)
            return
        if layout == "number":
            sentences = [text, *body]
            measured = next(i for i, sentence in enumerate(sentences) if _result_number(sentence))
            if len(sentences)==1 and len(text)<105 and h>240:
                y+=STEP*math.floor((h-192)/(2*STEP))
                h=192
            height = STEP * math.floor((h - 80) / (STEP * len(sentences)))
            for i, sentence in enumerate(sentences):
                if i == measured:
                    # A result in a supporting observation belongs beside that observation.
                    self.text("measure", _measure_caption(sentence), (x, y, w, 72), 28, True,
                              self.accent, panel=CARD, inset=8)
                    y += 80
                name = "claim" if i == 0 else "detail%d" % (i - 1)
                self.text(name, sentence, (x, y, w, height), 16 if body else self.base_pt,
                          whole=i == 0, min_size=16)
                y += height
            return

        title = _short_title(text, compact=not body and layout in ("quote", "two_col", "list"))
        remainder = text[len(title):].lstrip(" ,;:，；：")
        support = ([text if body else remainder] if remainder else []) + list(body)
        if layout == "quote":
            if not body and not remainder:
                raise InputIssue("constraint_conflict", "引文缺少可独立展示的限定条件。")
            self.text("claim", title, (x, y, w, 128), 28, True)
            self.rect("quote_rule", (x, y + 152, 4, self.bottom - y - 184), self.accent)
            rows(support if body else [text], x + 16, y + 144, w - 16, self.bottom, panel=CARD)
        elif layout == "two_col":
            if not support:
                raise InputIssue("constraint_conflict", "双栏缺少第二栏内容。")
            lw = STEP * round(.46 * w / STEP)
            self.text("claim", title, (x, y + 48, lw, 144), 28, True)
            rows(support, x + lw + GUTTER, y + 48, w - lw - GUTTER,
                 self.bottom - 48, panel=CARD)
        elif layout == "list":
            if not support:
                raise InputIssue("constraint_conflict", "列表缺少条目。")
            self.text("claim", title, (x, y, w, 96), 28, True)
            rows(support, x, y + 104, w, self.bottom, bullets=True, panel=CARD)
        else:
            height = 112 if support else h
            self.text("claim", title, (x, y, w, height), 28, True, panel=CARD, inset=16)
            rows(support, x, y + height, w, self.bottom)

    def locate(self, locator):
        if locator:
            item = scene_mod._text_item("locator", MARGIN, self.bottom + 32, locator, 11 if locator.startswith(("Source ","材料 ")) else 9, fill=MUTED)
            width = self.w - 2 * MARGIN
            if self.metrics.width(locator, 11 if locator.startswith(("Source ","材料 ")) else 9) > width:
                raise InputIssue("constraint_conflict", "证据定位超出页脚宽度。", locator=locator)
            item.update(w=width, box=[MARGIN, self.bottom + 16, width, 24])
            self.items.append(item)


def _ink_area(page):
    """Union of painted content bounds. Empty text frame area is never counted."""
    boxes = []
    for item in page.items:
        if item["t"] == "text":
            face = page.metrics.face(item["s"], item["weight"])
            width = page.metrics.width(item["s"], item["size"], item["weight"])
            boxes.append((item["x"], item["y"] - item["size"] * face.ascender,
                          item["x"] + width, item["y"] - item["size"] * face.descender))
        elif item["t"] == "image" or (item["t"] == "rect" and item.get("fill")):
            boxes.append((item["x"], item["y"], item["x"] + item["w"], item["y"] + item["h"]))
    xs = sorted({x for left, _, right, _ in boxes for x in (left, right)})
    area = 0
    for left, right in zip(xs, xs[1:]):
        last = page.top
        for top, bottom in sorted((t, b) for x, t, end, b in boxes if x < right and end > left):
            area += (right - left) * max(0, bottom - max(top, last))
            last = max(last, bottom)
    return area / ((page.w - 2 * MARGIN) * (page.bottom - page.top))


def _paper_heading(page, text, width, size):
    """Wrap before the estimate or its qualifier, never at the number/unit boundary."""
    measure = lambda s: page.metrics.width(s, size, "bold")
    if measure(text) < width-2:
        return text
    if re.search(r"[一-鿿]",text):
        pairs=[(text[:m.end()],text[m.end():]) for m in re.finditer(r"[，；。]",text)]
        choices=[(abs(measure(a)-measure(b)),a+"\n"+b) for a,b in pairs
                 if b and max(measure(a),measure(b))<width-2]
        return min(choices)[1] if choices else text
    if not re.search(r"[A-Za-z]", text):
        return text
    choices=[]
    for m in re.finditer(r" ",text):
        a,b=text[:m.start()],text[m.end():]
        if re.search(r"(?:\d[%]?|\bFig\.|\bFigure|\bTable)$",a,re.I) or a.count("(")!=a.count(")"):
            continue
        if re.search(r"\b(?:no|not|without|95%|vs\.?|non)\s*$",a,re.I) or re.match(r"^[.,;:)]",b):
            continue
        left,right=measure(a),measure(b)
        if max(left,right)<width-2:
            penalty = 0 if re.match(r"[-+(\d]|(?:in|by|of|for|was|were)\b",b,re.I) else 32
            choices.append((abs(left-right)+penalty,a+"\n"+b))
    return min(choices)[1] if choices else text


def _tie_statement(page):
    """Balance short statements and their qualification without reflowing a template."""
    panel=next((o for o in page.items if o["id"]=="discussion_panel"),None)
    claim=[o for o in page.items if o["id"].startswith("claim_") and o["t"]=="text"]
    if not claim or not panel:
        return
    end=max(o["y"]+.38*o["size"] for o in claim)
    gap=panel["y"]-end
    shift=max(0,STEP*int((gap-34)/(2*STEP)))
    for o in page.items:
        if o in claim or o["id"].startswith("discussion_"):
            dy=shift if o in claim else -shift
            o["y"]+=dy
            if "box" in o:
                o["box"][1]+=dy
    panel["fill"]="#EFF4F8"
    page.rect("scope_rule",(panel["x"],panel["y"],3,panel["h"]),page.accent)


def _paper_page(page, slide, idx, text, figure):
    """Compose a short paper report with a common baseline for the section header."""
    x,y,w,h = page.box()
    role = slide.get("story_role")
    zh=bool(re.search(r"[一-鿿]",text))
    en_labels={"context":"Research question","method":"Study design","result":"Results","limit":"Scope"}
    zh_labels={"context":"研究问题","method":"研究设计","result":"研究结果","limit":"适用范围"}
    label=(zh_labels if zh else en_labels).get(role)
    if not label or (figure and role!="result"):
        return
    if role=="result" and re.search(r"\bsecondary\b|次要",text,re.I):
        label="次要结局" if zh else "Secondary outcome"
    if role=="result" and slide.get("paper_report") and re.search(r"\bexploratory\b|探索性",text,re.I):
        label="探索性分析" if zh else "Exploratory analysis"
    if role=="result" and _PAPER_PRIMARY.search(text) and not _SIDE_RESULT.search(text):
        label="主要结局" if zh else "Primary outcome"
    page.text("section", f"{idx:02d}    /    {label}", (x,y,w,32), 16, True, color=page.accent)
    page.rect("section_rule",(x,y+40,w,2),page.accent)
    y+=56
    h-=56
    claim=" ".join(text.split())
    if not figure:
        prompt=slide.get("discussion")
        if role=="method" and re.search(r"not randomly assigned|not randomi[sz]ed|未随机|非随机",text,re.I):
            prompt="哪些差异可能在匹配后仍然存在？" if zh else "Which differences could remain after matching?"
            if not re.search(r"match|配对|匹配",text,re.I):
                prompt="观察性比较能支持哪些推断？" if zh else "What can an observational comparison establish?"
        if role in ("method","limit") and slide.get("bullets"):
            prompt=slide["bullets"][0]
        if slide.get("figure_warning"):
            prompt=slide["figure_warning"]
        if not prompt:
            prompts = {"method":("Which observations form the comparison?", "哪些观测构成比较？"),
                       "context":("What would count as evidence?", "用哪一项观测回答问题？"),
                       "limit":("Where would the finding need independent validation?", "在哪些场景中需要独立验证？")}
            if role in prompts:
                prompt=prompts[role][int(zh)]
        split=STEP*int(.63*h/STEP) if prompt else h
        page.text("claim",_paper_heading(page,claim,w,28),(x,y,w,split),28,True,whole=True,min_size=20,cjk_spacing=zh)
        if prompt:
            page.text("discussion",prompt,(x,y+split,w,h-split),16,color=page.accent,
                      panel=CARD,inset=16,whole=True)
            _tie_statement(page)
        return "statement"
    caption="" if figure.get("mapped") else " ".join(figure["caption"].split())
    if len(caption)>170 or caption==claim:
        return
    title_h=80 if len(page.metrics.lines(claim,20,w-1,"bold"))<=3 else 104
    page.text("claim",_paper_heading(page,claim,w,22),(x,y,w,title_h),22,True,whole=True,min_size=18,cjk_spacing=zh)
    y+=title_h+8
    h-=title_h+8
    table=figure.get("table") or {}
    if table.get("selected_row"):
        header=table["rows"][0]
        row=table["rows"][table["selected_row"]-1]
        widths=[max(page.metrics.width(" ".join(c["text"].split()),16,weight) for c,weight in
                    ((k,"regular"),(v,"bold")))+20 for k,v in zip(header,row)]
        if sum(widths)<=w and h>=204:
            page.rect("table_strip",(x,y+h-80,w,80),CARD)
            left=x
            for j,(key,val,width) in enumerate(zip(header,row,widths)):
                size=width+(w-sum(widths))/len(widths)
                page.text(f"head{j}"," ".join(key["text"].split()),(left+8,y+h-76,size-16,32),
                          16,color=page.accent,min_size=16)
                page.text(f"cell{j}"," ".join(val["text"].split()),(left+8,y+h-44,size-16,40),
                          16,True,min_size=16)
                left+=size
            h-=96
    caption_h=0 if not caption else (40 if len(page.metrics.lines(caption,14,w-1,"regular"))==1 else 64)
    detail = slide.get("interval_detail")
    if detail and h-caption_h >= 230 and len(page.metrics.lines(detail,16,w-32,"regular")) <= 2:
        page.text("interval_detail",detail,(x,y+h-64,w,64),16,color=page.accent,
                  panel=CARD,inset=8,whole=True,min_size=16)
        h -= 72
    art_h=h-caption_h-8
    if art_h<80:
        return
    ratio=min(w/figure["width"],art_h/figure["height"])
    iw,ih=figure["width"]*ratio,figure["height"]*ratio
    page.items.append(dict(t="image",id="figure",src=figure["src"],x=x+(w-iw)/2,
                           y=y+(art_h-ih)/2,w=iw,h=ih))
    page.text("caption",caption,(x,y+art_h+8,w,caption_h),14,color=MUTED,min_size=13)
    return "figure_center"


def _outline_page(page, slide, idx, text):
    """Keep the estimate and its qualifications together inside the native template."""
    role=slide["narrative_role"]
    zh=bool(re.search(r"[一-鿿]",text))
    titles={"context":("研究问题","Research question"),"contribution":("研究贡献","Contribution"),
            "conclusion":("研究结论","Conclusion"),
            "method":("研究设计","Study design"),"limit":("适用范围","Scope"),
            "decision":("待讨论的建议","Recommendation"),"resource":("已记录的投入","Resources"),
            "resource_gap":("尚待核算","Open costs"),"result":("观察结果","Findings"),
            "progress":("当前进展","Progress")}
    title=titles[role][0 if zh else 1]
    if slide.get("pilot_comparison"):
        title="先导试点" if zh else "Pilot study"
    elif role=="decision" and re.search(r"下一步|计划|将要|next steps?|plan to",text,re.I):
        title="下一步计划" if zh else "Next steps"
    elif role=="resource" and "schedule" in slide.get("cost_topics",[]):
        title="预计实施周期" if zh else "Estimated timeline"
    elif role=="resource" and "budget" in slide.get("cost_topics",[]):
        title="项目预算" if zh else "Project budget"
    if role=="result" and _SIDE_RESULT.search(text):
        title="探索性分析" if zh else "Exploratory analysis"
    if role=="context" and not slide.get("pilot_comparison") and not _RESEARCH_QUESTION.search(text) and not re.search(r"whether|能否|是否|[？?]",text,re.I):
        title="研究背景" if zh else "Background"
    x,y,w,h=page.box()
    prompt=slide.get("discussion") or slide["question"]
    if zh and not re.search(r"[一-鿿]",prompt):
        prompt=slide["question"]
    if not zh and re.search(r"[一-鿿]",prompt):
        prompt=_discussion(text,role) if role in ("context","method","limit","result","decision") else ""
        if not prompt or re.search(r"[一-鿿]",prompt):
            prompt={"resource":"Which costs were recorded and for what period?",
                    "resource_gap":"Which costs still need to be measured?",
                    "progress":"Which milestones have been reached?",
                    "conclusion":"What does the evidence establish, and what remains unresolved?",
                    "contribution":"How was this contribution evaluated?"}.get(role,"What evidence supports this statement?")
    page.text("section",f"{idx:02d}    /    {title}",(x,y,w,40),16,True,color=page.accent,whole=True)
    page.rect("rule",(x,y+48,w,1.5),page.accent)
    question_h=max(88,STEP*int(h*.25/STEP))
    area=h-64-question_h
    # Choose the largest type that fits. A little reserve accommodates the
    # difference between desktop line wrapping and local character metrics.
    for size in range(28,17,-1):
        width=w-24
        lines=_paper_heading(page,text,width,size)
        if zh and "\n" not in lines and page.metrics.width(text,size,"bold")>width:
            # Keep the entire confidence interval together on the next line.
            stops=[m.start() for m in re.finditer(r"[（(](?=\s*\d+(?:\.\d+)?\s*%)",text)]
            cuts=[i for i in stops if i and max(page.metrics.width(part,size,"bold")
                      for part in (text[:i],text[i:]))<=width]
            if cuts:
                lines=text[:cuts[0]]+"\n"+text[cuts[0]:]
        if len(lines.splitlines())==1 and page.metrics.width(lines,size,"bold")>width:
            if zh:
                continue
            lines="\n".join(page.metrics.lines(text,size,width,"bold"))
        chunks=lines.splitlines()
        if any(len(t.strip())<3 or re.match(r"^[，。；、！？,.!?:;)]",t.strip()) for t in chunks):
            continue
        if any(re.search(r"\d(?:[.]\d+)?$",a) and re.match(r"^(?:%|°|[mk]?[gsW]|seconds?|minutes?)\b",b,re.I)
               for a,b in zip(chunks,chunks[1:])):
            continue
        if "".join(lines.split())!="".join(text.split()):
            continue
        try:
            page.text("claim",lines,(x,y+64,w,area),size,True,whole=True,min_size=size,cjk_spacing=True)
            break
        except InputIssue:
            continue
    else:
        raise InputIssue("constraint_conflict","该段落需要使用其他版式。")
    page.text("discussion",prompt,(x,y+64+area,w,question_h),16,
              color=page.accent,panel=CARD,inset=16,whole=True,cjk_spacing=True)
    _tie_statement(page)
    return prompt


def _slide_items(slide, idx, profile, metrics, canvas, figure, history, contrast_limit=None):
    ev = slide.get("evidence") or {}
    if ev.get("checked") is False:
        raise InputIssue("missing_input:evidence", "页内主张缺少可逐字定位的引文。",
                         slide=idx, claim=slide.get("claim"))
    text, body = _page_content(slide)
    best = None
    discussion = slide.get("discussion")
    if contrast_limit and not figure and not body:
        candidate = _Page(canvas, profile, metrics)
        try:
            layout = _paper_page(candidate, dict(slide, discussion=contrast_limit), idx, text, None)
            locator = _citation(ev) + "  ·  " + _citation(slide["note_evidence"])
            if layout and not candidate.omissions and metrics.width(locator, 9) <= candidate.w-2*MARGIN:
                best = (True, _ink_area(candidate)), layout, candidate
                slide["discussion"] = contrast_limit
        except InputIssue:
            pass  # Keep the original question and full speaker note on a small canvas.
    if best is None and profile.get("id")=="p6" and slide.get("paper_report") and (
            not body or (slide.get("story_role") in ("method","limit") and len(body)==1 and not figure)):
        candidate = _Page(canvas, profile, metrics)
        try:
            layout=_paper_page(candidate,slide,idx,text,figure)
            if layout and not candidate.omissions:
                best=(True,_ink_area(candidate)),layout,candidate
                if figure and figure.get("table"):
                    slide["figure"]["table"]["editable_extract"]=any(
                        item["id"].startswith("cell") for item in candidate.items)
        except InputIssue:
            pass
    if profile.get("id")=="p8" and figure and not body and slide.get("narrative_role")=="result":
        candidate = _Page(canvas, profile, metrics)
        try:
            layout = _paper_page(candidate, dict(slide, story_role="result"), idx, text, figure)
            if layout and not candidate.omissions:
                best = (True, _ink_area(candidate)), layout, candidate
        except InputIssue:
            pass
    if profile.get("id")=="p8" and slide.get("outline_template") and not body and not figure and slide.get("question"):
        candidate=_Page(canvas,profile,metrics)
        try:
            discussion=_outline_page(candidate,slide,idx,text)
            best=(True,_ink_area(candidate)),"statement",candidate
        except InputIssue:
            pass
    if best is None and profile.get("id")=="p8" and slide.get("decision_brief") and not figure and not body and slide.get("question"):
        candidate = _Page(canvas, profile, metrics)
        x,y,w,h = candidate.box()
        labels = {"context":"研究问题与背景","method":"方法依据","limit":"适用边界",
                  "resource":"投入与周期","resource_gap":"待核算的投入","decision":"待讨论的建议",
                  "result":"观察结果","progress":"当前进度","contribution":"作者提出的贡献"}
        label = labels.get(slide.get("narrative_role"),"讨论要点")
        prompt = discussion or slide["question"]
        try:
            candidate.text("section",f"{idx:02d}   /   {label}",(x,y,w,48),16,True,color=candidate.accent,whole=True)
            candidate.rect("rule",(x,y+56,w,2),candidate.accent)
            split = STEP*int(h*.64/STEP)
            if slide["narrative_role"] in ("resource","resource_gap"):
                left = STEP*int(w*.60/STEP)
                candidate.text("claim",text,(x,y+64,left,h-64),28,True,whole=True,min_size=20)
                discussion_box = (x+left+GUTTER,y+64,w-left-GUTTER,h-64)
            else:
                candidate.text("claim",text,(x,y+64,w,split-64),28,True,whole=True,min_size=20)
                discussion_box = (x,y+split,w,h-split)
            candidate.text("discussion",prompt,discussion_box,16,
                           color=candidate.accent,panel=CARD,inset=16,whole=True)
            if any(item.get("t")=="text" and re.fullmatch(r"[，。；！？：、,.!?;:]+",item["s"].strip())
                   for item in candidate.items):
                raise InputIssue("constraint_conflict","决策页出现孤行标点，回退到通用版式。")
            best = (True,_ink_area(candidate)), ("two_col" if discussion_box[0]>x else "statement"),candidate
            discussion = prompt
        except InputIssue:
            pass
    if slide.get("figure_issue") == "missing_or_invalid_mapped_picture" and not figure and not body and not slide.get("figure_warning"):
        # A withheld figure leaves no second column. Keep the measurement with its verb.
        candidate = _Page(canvas, profile, metrics)
        x,y,w,h = candidate.box()
        try:
            candidate.text("claim",text,(x,y,w,h),28,True,panel=CARD,inset=16,whole=True,min_size=20)
            best = (True, _ink_area(candidate)), "statement", candidate
        except InputIssue:
            pass
    if best is None and discussion and not body and not figure and len(text) <= 140:
        candidate = _Page(canvas, profile, metrics)
        x,y,w,h = candidate.box()
        try:
            candidate.text("claim", text, (x, y, w, int(h*.56)), 28, True, whole=True, min_size=20)
            candidate.text("discussion", discussion, (x, y+int(h*.56), w, int(h*.34)),
                           16, color=candidate.accent, panel=CARD, inset=16, whole=True)
            best = (True, _ink_area(candidate)), "statement", candidate
        except InputIssue:
            pass
    for choice in ([] if best else _choose_layout(slide, history, figure)):
        candidate = _Page(canvas, profile, metrics)
        try:
            candidate.compose(choice, text, body, figure)
        except InputIssue:
            continue
        score = (not candidate.omissions, _ink_area(candidate))
        if best is None or score > best[0]:
            best = score, choice, candidate
        if not candidate.omissions:
            break
    if best is None:
        raise InputIssue("constraint_conflict", "完整分句在最小字号下仍放不进可用版式。", slide=idx)
    (_, coverage), layout, page = best
    slide["body_coverage"] = round(coverage, 4)
    footer = _citation(ev) if discussion or (profile.get("id")=="p6" and slide.get("paper_report")) else ev.get("locator")
    if contrast_limit and slide.get("discussion") == contrast_limit:
        footer += "  ·  " + _citation(slide["note_evidence"])
    # Full machine locators remain in the evidence manifest and speaker notes.
    loc=re.fullmatch(r"S(\d+):p(\d+)#b(\d+)",footer or "")
    if loc and not discussion and not slide.get("paper_report"):
        src_no,page_no,block_no=map(int,loc.groups())
        footer=(f"材料 {src_no}  ·  第 {page_no} 页  ·  第 {block_no} 段" if re.search(r"[一-鿿]",text)
                else f"Source {src_no}  ·  Page {page_no}  ·  Block {block_no}")
    page.locate(footer)
    title = " ".join(it["s"] for it in page.items if it["id"].startswith("claim_") and it["t"] == "text")
    if layout != "number" and len(title.split()) > 12:
        slide["long_title"] = title
    slide["shortened"] = page.omissions
    if page.omissions:
        slide["notes"] += ("\nOmitted for space at minimum font size. " if slide.get("english_notes")
                           else "\n最小字号仍超出文本框，省略完整分句：") + " ".join(page.omissions)
    return {"layout": layout, "items": page.items, "notes": slide.get("notes", ""),
            "claim": slide.get("claim"), "source": slide}


def _interval_difference(text):
    """Read one reported difference with matching units and a complete confidence interval."""
    if (len(re.findall(r"\bdifference\b|差值",text,re.I))!=1 or
            len(re.findall(_CI_LABEL,text,re.I))!=1 or _cited_report(text) or
            re.search(r"\b(?:relative|ratios?|log(?:arithm(?:ic)?)?|odds|fold|hazard|RR|HR|OR|AOR|CIs|"
                      r"confidence intervals|another outcome|another result|another analysis|second outcome|"
                      r"posterior|prediction|predictive|credible|exploratory|secondary|subgroup|"
                      r"prior|previous(?:ly)?|planned|hypothetical|simulated|post[- ]hoc|sensitivity analysis|"
                      r"target(?:ed)?|power calculation|prospective estimate|protocol|expected|would|will)\b|"
                      r"相对|比率|对数|风险比|比值|倍数|后验|预测|探索性|次要|亚组|既往|模拟|敏感性分析|事后分析|"
                      r"另(?:一项|一)?(?:指标|结果|结局)|风险率|可信区间|计划|预期|假定|拟采用",
                      text,re.I)):
        return None
    number = r"[+−-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"
    unit = r"(?:[A-Za-z%µμ°℃]+|个百分点|毫秒|秒|分钟|小时|天|毫米|厘米|米|千克|克|分)"
    lead = r"(?:\bdifference\b\s*(?:(?:was|is|of)\b|[=:：])?|差值\s*(?:为|是|[=:：])?)"
    # One-to-one substitutions keep source offsets intact. Preserve zeroes and explicit signs.
    normalized = text.translate(str.maketrans("＋－％＝","+−%="))
    pattern = (lead + rf"\s*({number})\s*({unit})\s*([（(,，;；])\s*"
               rf"([0-9]{{2}}(?:\.[0-9]+)?)\s*%\s*{_CI_LABEL}\s*[:：=,，]?\s*"
               rf"([\[［（(])?\s*({number})\s*({unit})?\s*(?:to|至|,|，|–)\s*"
               rf"({number})\s*({unit})?")
    m = re.search(pattern,normalized,re.I)
    if not m:
        return None
    point,units,outer,level,inner,low,u1,high,u2 = m.groups()
    if units.casefold() in {"and","or","to","vs","at","for","than","with","was","is","from","in","of","the"}:
        return None
    if (u1 and (u1!=units or not u2)) or (u2 and u2!=units):
        return None
    closing = {"(":")","（":"）","[":"]","［":"］"}
    end = m.end()
    if inner:
        close = re.match(r"\s*"+re.escape(closing[inner]),normalized[end:])
        if not close:
            return None
        end += close.end()
        # A unit following the whole bracket applies to both bounds.
        suffix = re.match(rf"\s*({unit})",normalized[end:])
        if suffix:
            if u1 or u2 or suffix[1]!=units:
                return None
            end += suffix.end()
    p_value = r"[,，;；]\s*[Pp]\s*[=<>≤≥]\s*(?:0?\.\d+|0|1(?:\.0+)?)"
    p_inside = False
    if outer in closing:
        close = re.match(rf"\s*({p_value}\s*)?"+re.escape(closing[outer]),normalized[end:])
        if not close:
            return None
        p_inside = bool(close[1])
        end += close.end()
    # A second observation, unmatched delimiter, or unfinished range cannot share the chart.
    tail = normalized[end:].strip()
    if tail and tail[0] not in ".,，;；。!！?？":
        return None
    if not p_inside:
        tail = re.sub(rf"^{p_value}(?=$|[.,，;；。!！?？])","",tail)
    outside = _PAPER_REFERENCE.sub("",normalized[:m.start()]+" "+tail)
    if (re.search(r"\d",outside) or re.search(r"[\[\]［］()（）]",tail)
            or re.search(r"[,，;；]\s*(?:[Pp]\s*[=<>≤≥]?\s*)?$",tail)
            or re.search(r"^[.。!?！？]\s*\S",tail)):
        return None
    if max(map(len,(point,low,high)))>9 or len(units)>10 or not 0<float(level)<100:
        return None
    a,b,c = [float(t.replace("−","-")) for t in (low,point,high)]
    if not (a<0<c and a<b<c):
        return None
    return dict(estimate=point,unit=units,confidence=level+"%",lower=low,upper=high,
                start=m.start(),end=end,criterion="lower < 0 < upper",
                chart_safe=min(abs(a),abs(b),c,b-a,c-b) >= .11*(c-a))


def _study_scope(slide, slides, materials):
    """A study-wide limitation must have a unique exact source in the same paper."""
    primary = slide.get("evidence") or {}
    doc = primary.get("locator","").split(":")[0]
    claim = primary.get("quote","")
    if (not doc or not primary.get("checked") or _SIDE_RESULT.search(claim)
            or _cited_report(claim) or not _PAPER_PRIMARY.search(claim)
            or re.search(r"\b(?:trial|study|cohort)\s+[A-Z0-9]\b|研究[一二三四五六七八九十0-9]|亚组",claim)):
        return None
    matches = []
    for peer in slides:
        ev = peer.get("evidence") or {}
        quote = ev.get("quote") or ""
        if (peer is slide or not ev.get("checked") or ev.get("locator","").split(":")[0]!=doc
                or len(quote)>145 or bool(re.search(r"[一-鿿]",quote))!=bool(re.search(r"[一-鿿]",claim))
                or _SIDE_RESULT.search(quote) or _cited_report(quote)
                or re.search(r"\b(?:previous|prior|another|other study|subgroup|secondary|pilot)\b|"
                             r"\b(?:trial|study|cohort)\s+[A-Z0-9]\b|研究[一二三四五六七八九十0-9]|试点|亚组|另[一项]|既往",quote,re.I)
                or not re.search(r"^(?:(?:研究)?局限(?:性)?(?:在于|包括|为|[：:])?|本(?:研究|试验))?.{0,10}"
                                 r"(?:仅(?:纳入|包括|覆盖|涉及|来自|限于)|不能外推|不宜推广)|"
                                 r"^only\b.{4,100}\b(?:participated|were (?:included|enrolled|sampled)|took part)\b|"
                                 r"\b(?:limited to (?:one|a single)|limits? generalizability)\b",quote,re.I)):
            continue
        if ev_mod.verify(ev,materials)["ok"]:
            matches.append(ev)
    return dict(matches[0]) if len(matches)==1 else None


def _talk_content(slide, figure, contrast_limit, materials, slides):
    """Use full, sourced clauses inside template slots. Keep rehearsal questions in notes."""
    text, details = _page_content(slide)
    zh = bool(re.search(r"[\u3400-\u9fff]",text))
    role = slide.get("narrative_role") or slide.get("story_role") or _talk_role(text)
    labels = {"context":("研究问题","Research question"),"method":("研究设计","Study design"),
              "result":("研究结果","Findings"),"limit":("适用范围","Scope of the findings"),
              "decision":("建议与决策","Recommendations"),"contribution":("研究贡献","Contribution"),
              "conclusion":("研究结论","Conclusion"),"resource":("投入与周期","Resources"),
              "resource_gap":("待核实的投入","Open costs"),"progress":("当前进展","Progress")}
    label = labels.get(role,("研究概况","Study overview"))
    if role == "context" and not re.search(r"whether|asked|question|能否|是否|[？?]|研究问题",text,re.I):
        label = ("研究背景","Background")
    if role == "result":
        if _SIDE_RESULT.search(text):
            label = (("次要结局","Secondary outcome") if re.search(r"secondary|次要",text,re.I)
                     else ("探索性分析","Exploratory analysis"))
        elif _PAPER_PRIMARY.search(text):
            label = ("主要结果","Primary finding")
    if slide.get("pilot_comparison"):
        label = ("先导试验","Pilot study")
    heading = label[0 if zh else 1]
    interval = _interval_difference(text) if role=="result" and not figure and not details else None
    if interval:
        interval["locator"] = slide["evidence"]["locator"]
        interval["zero_label"] = "0（差值为零）" if zh else "0 (no difference)"
        interval["axis_caption"] = (interval["confidence"]+" 置信区间（"+interval["unit"]+"）" if zh
                                    else interval["confidence"]+" CI ("+interval["unit"]+")")
        slide["interval_reading"] = interval
        heading = (f"{interval['confidence']} 置信区间跨越零点" if zh else
                   f"The {interval['confidence']} CI spans zero")
    if not contrast_limit and role=="result" and not figure and not details:
        scope = _study_scope(slide,slides,materials)
        if scope:
            contrast_limit = scope["quote"]
            slide["scope_evidence"] = scope
            slide["notes"] += ("\n适用范围  " if zh else "\nStudy scope  ") + contrast_limit + "  " + _citation(scope)
    paragraphs = [text, *details]
    if contrast_limit:
        slide["discussion"] = contrast_limit
        paragraphs.append(contrast_limit)
    if slide.get("interval_detail"):
        paragraphs.append(slide["interval_detail"])
    if slide.get("figure_warning"):
        paragraphs.append(slide["figure_warning"])
    caption = (figure or {}).get("caption")
    if caption and not figure.get("mapped") and caption != text:
        paragraphs.append(caption)
    table = (figure or {}).get("table") or {}
    if table.get("selected_row"):
        rows = table["rows"]
        values = rows[table["selected_row"]-1]
        pairs = [k["text"]+" = "+v["text"] for k,v in zip(rows[0],values)]
        paragraphs.append("   ·   ".join(pairs))
        slide["figure"]["table"]["editable_extract"] = True
    # Keep internal identifiers and filenames out of the projection.
    refs = [slide["evidence"]]
    for field in ("scope_evidence","note_evidence"):
        if slide.get(field) and slide[field].get("checked"):
            refs.append(slide[field])
    sources = {s["source_id"]:s for s in materials["sources"]}
    for ev in refs:
        source = sources.get(ev["locator"].split(":")[0]) or {}
        filename = os.path.basename(source.get("path") or "")
        if filename:
            ev["source_file"] = filename
            if filename not in slide["notes"]:
                slide["notes"] += ("\n来源  " if zh else "\nSource  ")+filename+"  "+ev["locator"].split(":")[0]
    paragraphs = list(dict.fromkeys(v for v in paragraphs if v.strip()))
    return dict(title=heading,role=role,body=paragraphs,image=figure,interval=interval,
                emphasis=contrast_limit,caption=caption)


def _speaker_notes(slide):
    ev = slide.get("evidence") or {}
    note = slide.get("notes") or ""
    question = slide.get("question") or "原文的哪些条件限定了这项结论？"
    locator = _citation(ev)
    if slide.get("english_notes"):
        lines = [note, locator]
        if slide.get("end_min") is not None:
            start, end = [round(slide[k] * 60) for k in ("start_min", "end_min")]
            lines.append(f"Timing {start//60}:{start%60:02d}–{end//60}:{end%60:02d}")
        if not slide.get("question") or re.search(r"[一-鿿]", question):
            question = "What limits the interpretation of this evidence?"
        if question not in note:
            lines.append("Audience question · " + question)
        return "\n".join(line for line in lines if line)
    if slide.get("end_min") is not None:
        start, end = [round(slide[k] * 60) for k in ("start_min", "end_min")]
        note += f"\n建议讲解时段 {start//60}:{start%60:02d}–{end//60}:{end%60:02d}"
    lines = [note, locator, "适用边界以所引原文的研究对象和观察条件为限。"]
    if question not in note:
        lines.append("可能提问：" + question)
    return "\n".join(line for line in lines if line)


# -------------------------------------------------------------------- run
def run(profile: dict, input_dir: str, out_dir: str, work_dir: str, stage: str = "auto",
        cim_path: str | None = None, quiet: bool = False) -> dict:
    """Never raises: a deck that cannot be built still writes an honest result."""
    from . import runner as runner_mod
    return runner_mod.guard(_run, profile, input_dir, out_dir, work_dir, stage, cim_path, quiet)


def _budget_part(field,text,match):
    """Distinguish a total from ranges, page references and time allocated to a segment."""
    left=text[max(0,match.start()-70):match.start()].rstrip()
    right=text[match.end():match.end()+45].lstrip()
    unit=r"(?:页|slides?\b)" if field=="slide_count" else r"(?:分钟|min(?:utes?)?\b)"
    if re.match(r"(?:至|到|[-~～—–]|to\b|or\b|and up\b)\s*\d",right,re.I):
        return True
    if re.search(r"(?:\bbetween\s+|从)\d+(?:\.\d+)?\s*(?:"+unit+r")?\s*(?:and|至|到)\s*$",left,re.I):
        return True
    if re.search(r"(?:\d\s*(?:"+unit+r")?\s*(?:[-~～—–]|至|到|to|or)|至少|最多|不超过|不少于|约|不做|不要|\b(?:not|per|about|at most|at least|up to|appendix))\s*[:：]?$",left,re.I):
        return True
    if re.match(r"(?:以内|以上|以下|左右|之内|附录|/|per\b|each\b|or\b)",right,re.I):
        return True
    if field=="slide_count":
        return bool(re.search(r"(?:第|附录|参见|详见|见)\s*(?:\d+\s*页?\s*[、，,和与及]\s*)*$",left))
    segment=r"(?:每页|单页|另加|问答|提问|答疑|讨论环节|q\s*&\s*a|questions?|discussion|each slide|per slide)"
    if re.search(segment+r"\s*(?:(?:时间|环节|时长|部分|预留|留出|需要|安排|用时|用|为|占|共|需|takes?|lasts?|duration|time|for)\s*)*[:：]?$",left,re.I):
        return True
    return bool(re.match(r"(?:(?:的|用于|留给|供|for|of|to|the)\s*)*"+segment,right,re.I))


def _brief_budget(constraints, texts):
    """Fill absent totals only. Keep explicit constraints and retain the text span."""
    filled={}
    for key,pattern in (("slide_count",r"(\d{1,3})[ -]*(?:页|slides?\b)"),
                        ("duration_min",r"(\d{1,3}(?:\.\d+)?)[ -]*(?:分钟|minutes?\b|min\b)")):
        if key in constraints:
            continue
        hits=[]
        for origin,text in texts:
            if not isinstance(text,str):
                continue
            for match in re.finditer(r"(?<![\d.])"+pattern,text,re.I):
                lead=text[max(0,match.start()-25):match.start()].rstrip()
                if _budget_part(key,text,match):
                    continue
                if not (not lead or re.search(r"(?:[、，,;；。\n：:]|总计|共|时长|演讲|主讲|报告|控制在|限时|用时|成|制作|请做|安排|需要|为|用|含|总长|(?:^|\s)(?:a|an|in|of|for|use|make|create|produce|exactly|total|duration|lasts|with|prepare|and))$",lead,re.I)):
                    continue
                value=int(match[1]) if key=="slide_count" else float(match[1])
                if value>0:
                    hits.append(dict(value=value,source=origin,quote=match[0],start=match.start(),end=match.end()))
        if len({h["value"] for h in hits})==1:
            constraints[key]=hits[0]["value"]
            filled[key]=hits
    return filled


def _reserve_qa(constraints,texts,origins):
    """Treat explicit inclusive and additional Q&A requests differently."""
    if "duration_min" not in constraints:
        return None
    minutes=r"(?P<num>\d{1,3}(?:\.\d+)?)\s*(?:分钟|minutes?\b|min\b)"
    questions=r"(?:问答|提问|答疑|q\s*&\s*a\b|questions?\b)"
    requests=[]
    for source,text in texts:
        if not isinstance(text,str):
            continue
        for pattern in (minutes+r"\s*(?:的|用于|用于现场|for\s+|of\s+)?"+questions,
                        questions+r"\s*(?:时间|环节)?\s*(?:用|为|时长|占|预留|:|：)?\s*"+minutes):
            for m in re.finditer(pattern,text,re.I):
                lead=text[max(0,m.start()-48):m.start()].rstrip()
                if re.search(r"\d\s*(?:至|到|[-–~]|to|or)$|(?:不含|不包括|不设|no|without|up to|at least|最多|至少)$",lead,re.I):
                    continue
                if re.match(r"\s*(?:以内|左右|以上|以下|至|到|[-–~])",text[m.end():]):
                    continue
                extra=bool(re.search(r"(?:另加|另留|另用|外加|另|另外|再加|plus|additional|extra|\+)\s*$",lead,re.I))
                inclusive=bool(re.search(r"(?:包括|包含|含|其中|预留|including|includes|with)\s*$",lead,re.I))
                if not extra and not inclusive:
                    inclusive=bool(re.search(r"总时长|总共|共计|\btotal\b",lead,re.I))
                if extra or inclusive or ("duration_min" in origins and re.search(r"演讲|主讲|\btalk\b",lead,re.I)):
                    requests.append(dict(value=float(m['num']),source=source,start=m.start(),end=m.end(),quote=m[0],
                        scope="extra" if extra else "included" if inclusive else "unclear"))
    if not requests:
        return None
    origins["qa_request"]=requests
    values={(r["scope"],r["value"]) for r in requests}
    if len(values)!=1 or requests[0]["scope"]=="unclear":
        return "工单未明确问答是否计入总时长，或存在多种安排。请核对主讲时间，并用 duration_min 指定含问答总时长、qa_minutes 指定问答时长。"
    scope,value=values.pop()
    if "qa_minutes" in constraints:
        try:
            if float(constraints["qa_minutes"])!=value:
                return "文字问答时长与 qa_minutes 不符。本稿按显式配置编排。"
        except (ValueError,TypeError):
            return "请确认 qa_minutes 的数值。"
    constraints.setdefault("qa_minutes",value)
    if scope=="extra" and "duration_min" in origins:
        origins["talk_minutes"]=origins.pop("duration_min")
        constraints["duration_min"]=round(constraints["duration_min"]+value,6)
    return None


def _named_presentations(root, case, constraints, mode):
    """Bind explicit filenames before guessing by generic master names."""
    from pathlib import Path
    from .runner import _read_text
    folder=Path(root).resolve()
    texts=[case.get("task"),_read_text(os.path.join(root,"task.md"))]
    brief="\n".join(t for t in texts if isinstance(t,str)).replace("\\","/")
    preferred={}
    excluded=set()
    files=[]
    for path in folder.rglob("*"):
        if (path.suffix.lower() not in (".pptx",".potx") or path.name.startswith("~$")
            or not path.is_file() or not path.resolve().is_relative_to(folder)):
            continue
        files.append(path.relative_to(folder).as_posix())
    # Resolve named inputs even if they are absent. A different file is never a substitute.
    directive = (r"(?P<role>原稿|初稿|原件|原始文件|编辑|保留|套用模板|模板|母版|套用|使用|"
                 r"\b(?:original(?: deck)?|source(?: deck)?|edit|master|template|apply|use|migrate|adapt))"
                 r"[\s:：]*(?:[“‘《「『【\x60\"'](?P<quoted>[^”’》」』】\x60\"'\n]+?\.p[op]tx)[”’》」』】\x60\"']|"
                 r"(?P<simple>[\w./-]+?\.p[op]tx)(?![A-Za-z0-9_/-]))")
    for hit in re.finditer(directive,brief,re.I):
        if re.search(r"(?:禁止|不要|勿|不用|避免|忽略|无需|do not|don't|avoid)\s*$",brief[:hit.start()],re.I):
            continue
        raw=hit["quoted"] or hit["simple"]
        path=raw.removeprefix("./")
        if any(re.match(re.escape(name)+r"(?![A-Za-z0-9_/-])",brief[hit.start("simple"):],re.I)
               for name in files) and hit["simple"]:
            continue
        candidates=[f for f in files if f.casefold()==path.casefold() or
                    (not raw.startswith("./") and Path(f).name.casefold()==path.casefold())]
        if len(candidates)>1:
            raise InputIssue("constraint_conflict","存在同名演示文稿，请写出相对路径。",candidates=candidates)
        if not candidates:
            source=mode=="edit" or re.fullmatch(r"原稿|初稿|原件|原始文件|编辑|保留|original.*|source.*|edit|migrate|adapt",hit["role"],re.I)
            code="missing_input:starting_deck" if source else "missing_input:template"
            raise InputIssue(code,"工单指定的文件不存在，请补齐原件或更正路径。",file=path)
    named=set()
    for name in files:
        aliases=[name]
        if "/" in name and sum(Path(f).name.casefold()==Path(name).name.casefold() for f in files)==1:
            aliases.append(Path(name).name)
        for alias in aliases:
            # Match ./ only on the exact relative path, never a basename shortcut.
            prefix=r"(?:\./)?" if alias==name else ""
            for m in re.finditer(r"(?<![A-Za-z0-9_./-])"+prefix+re.escape(alias)+r"(?![A-Za-z0-9_/-])",brief,re.I):
                left=brief[max(0,m.start()-50):m.start()].rstrip(" \t:：\x60\"'“‘《「『【")
                right=brief[m.end():m.end()+34].lstrip(" \t\x60\"'”’》」』】")
                if re.search(r"(?:不要使用|不用|不要用|禁止使用|勿用|忽略|无需|do not use|ignore|avoid|instead of)$",left,re.I):
                    excluded.add(name)
                    continue
                named.add(name)
                role=None
                if re.search(r"(?:原稿|原件|初稿|原始文件|保留|编辑|source(?: deck)?|original(?: deck)?|edit|migrate|adapt)$",left,re.I):
                    role="source_deck"
                elif (name.lower().endswith(".potx") or re.search(r"(?:模板|母版|套用|template|master|apply)$",left,re.I)
                      or re.match(r"(?:作为|为|作)(?:目标)?(?:模板|母版)|as (?:the )?(?:template|master)\b",right,re.I)):
                    role="template"
                if role:
                    preferred.setdefault(role,set()).add(name)
    roles=("source_deck",) if mode=="edit" else ("template","source_deck") if mode=="template" else ("template",)
    for role in roles:
        if constraints.get(role):
            requested=str(constraints[role]).replace("\\","/").removeprefix("./")
            named_role=preferred.get(role,set())
            if requested in excluded or (named_role and named_role!={requested}):
                raise InputIssue("constraint_conflict","工单与配置指定的文件不一致。",candidates=sorted(named_role|{requested}))
            continue
        other="template" if role=="source_deck" else "source_deck"
        choices=preferred.get(role,set())-{constraints.get(other)}
        if not choices and role=="template" and mode!="edit":
            choices=named-excluded-preferred.get(other,set())-{constraints.get(other)}
        elif not choices and role=="source_deck" and (mode=="edit" or (mode=="template" and constraints.get("template"))):
            choices={n for n in named-excluded-preferred.get(other,set())-{constraints.get(other)} if n.lower().endswith(".pptx")}
        if len(choices)==1 and not choices & excluded:
            constraints[role]=next(iter(choices))
        elif len(choices)>1 or (choices & excluded) or (excluded and not choices and role==roles[0]):
            raise InputIssue("constraint_conflict",f"无法唯一确认 {role}，请在 constraints 中指定文件。",candidates=sorted(choices))
    if mode=="template" and constraints.get("source_deck") and constraints.get("source_deck")==constraints.get("template"):
        raise InputIssue("constraint_conflict","原始文件和目标模板不能相同。")
    case["constraints"]=constraints
    return excluded


def _run(profile, input_dir, out_dir, work_dir, stage, cim_path, quiet):
    t0 = time.time()
    ensure_dir(out_dir)
    ensure_dir(work_dir)
    case = load_case(input_dir)
    constraints = case.get("constraints") or {}
    mode = profile.get("deck_mode")
    if profile.get("id")=="p6" and (constraints.get("source_deck") or case.get("source_deck")):
        constraints.setdefault("source_deck",case.get("source_deck"))
        mode = "edit"
    budget_sources={}
    budget_warning=None
    if profile.get("id")=="p6" and not mode:
        from .runner import _read_text
        texts=[("case.task",case.get("task")),("task.md",_read_text(os.path.join(input_dir,"task.md")))]
        budget_sources=_brief_budget(constraints,texts)
        budget_warning=_reserve_qa(constraints,texts,budget_sources)
        case["constraints"]=constraints
    excluded = _named_presentations(input_dir,case,constraints,mode)
    # An explicit revision must never silently select the default plan.
    if cim_path is not None:
        key="edits" if mode=="edit" else "slides"
        if not os.path.isfile(cim_path):
            raise InputIssue("missing_input:cim","指定的校订文件不存在，未使用默认方案。请核对 --cim 的绝对路径。")
        try:
            reviewed=read_json(cim_path,None)
        except (ValueError,OSError):
            reviewed=None
        rows=reviewed.get(key) if isinstance(reviewed,dict) else None
        if not isinstance(rows,list) or not rows or not all(isinstance(r,dict) and r for r in rows):
            raise InputIssue("parse_error:cim",f"校订文件需提供非空 {key} 对象列表。已停止，未替换原稿。")
    if mode in ("edit", "template"):
        from . import native_tasks
        from .runner import _read_text
        brief = _read_text(os.path.join(input_dir, "task.md"))
        native_tasks.resolve(input_dir, constraints, mode, brief, excluded)
        case["constraints"] = constraints
    cached = os.path.isfile(os.path.join(work_dir, "deck.json")) and profile.get("spec_mode") != "rules"
    text_only = not (mode or cim_path or cached) and stage == "auto"
    selected_files = case.get("materials") or None
    materials = mat_mod.load(input_dir, quiet=quiet, pdf_tables=not text_only,
                             filenames=selected_files)
    source = os.path.join(input_dir, constraints.get("source_deck") or "deck.pptx")
    if mode == "edit" and os.path.isfile(source):
        pages = native_tasks.index_original(source, materials)
        write_json(os.path.join(work_dir, "original_pages.json"), pages)
    migration = (native_tasks.migrate(source, materials, constraints, work_dir)
                 if mode == "template" and constraints.get("source_deck") and not cim_path else None)
    require_material(materials)
    issue = material_issue(materials)
    if budget_warning and not issue:
        issue=InputIssue("constraint_conflict",budget_warning)
    try:
        count = float(constraints.get("slide_count", 1))
        minutes = float(constraints.get("duration_min", 1))
        if not count.is_integer() or count < 1 or not math.isfinite(minutes) or minutes <= 0:
            raise ValueError
        if "slide_count" in constraints:
            constraints["slide_count"] = int(count)
    except (ValueError, TypeError, OverflowError) as exc:
        raise InputIssue("constraint_conflict", "页数必须是正整数，时长必须为有限正数。") from exc
    fontset = fonts_mod.discover(quiet=quiet)
    engine = TextEngine(fontset, quiet=quiet)
    pptx_path = os.path.join(out_dir, "deck.pptx")
    reports, native = {}, None
    metrics = _DeckMetrics(engine)
    designed = []
    edited_pages = {}
    edit_replay = None
    paper = figures.PaperFigures(materials, input_dir, work_dir, out_dir)

    mapped = None
    panel_rows=[]
    if profile.get("id") == "p6":
        if os.path.isfile(os.path.join(os.path.dirname(__file__), "..", "src", "paper_map.py")):
            from src.paper_map import MappedFigures, check_panels
            from src import paper_sources
        else:
            from package_src.p6.src.paper_map import MappedFigures, check_panels
            from package_src.p6.src import paper_sources
        if mode != "edit":
            paper = paper_sources.SourceFigures(materials, input_dir, work_dir, out_dir)
            from .runner import _read_text
            brief = _read_text(os.path.join(input_dir,"task.md"))
            required = paper_sources.required_references(constraints,brief)
            notes_lang = paper_sources.notes_language(constraints,brief)
            constraints = dict(constraints, _display_refs=required)
        if "figure_map" in constraints or "figure_map" in case:
            mapped = MappedFigures(constraints.get("figure_map",case.get("figure_map")),input_dir)

    def source_page(slide, idx, theme, canvas, history):
        for derived in ("scope_evidence","interval_reading"):
            slide.pop(derived,None)
        ev = slide.get("evidence") or {}
        anchored = paper.blocks.get(ev.get("locator"))
        if anchored and ev.get("checked"):
            paragraph = anchored[1]["text"]
            if slide.get("claim") != ev["quote"] and not slide.get("caption_panels"):
                slide["supplied_claim"] = slide["claim"]
                slide["claim"] = ev["quote"]
            bullets = slide.get("bullets") or []
            rejected = [b for b in bullets if b not in paragraph]
            if rejected:
                slide["unsupported_bullets"] = rejected
            slide["bullets"] = [b for b in bullets if b in paragraph]
        slide.pop("figure", None)
        slide.pop("figure_issue", None)
        if profile.get("id")=="p6" and not paper_sources.compatible(slide):
            figure = None
        else:
            figure = mapped.resolve(slide, idx, paper) if mapped else paper.for_slide(slide)
        if profile.get("id")=="p6":
            figure = check_panels(slide,figure,paper,panel_rows,idx)
            figure = paper_sources.bind(slide,figure,paper)
            if (constraints.get("citation_only") is True and not mapped and
                    not slide.get("require_figure") and slide.get("kind")!="figure" and
                    slide.get("figure_issue")=="no_matching_source_graphic" and
                    not slide.get("evidence_issues")):
                slide.pop("figure_issue")
                slide["citation_only"]=True
                slide["notes"]+=("\nCitation only. The source graphic was unavailable." if slide.get("english_notes")
                                 else "\n本页仅引用图号和原文，材料中未匹配到图像。")
            if not figure and slide.get("figure_issue") and not slide.get("citation_only"):
                warning = ("Graphic unavailable for verification. Check the original before presenting."
                           if slide.get("english_notes") else "原图缺失或无法核验，放映前请复核原件。")
                slide["figure_warning"] = slide["discussion"] = warning
                slide["notes"] += "\n" + warning

        limit = None
        if (profile.get("id") == "p6" and not figure and not cim_path
                and (spec.get("meta") or {}).get("producer") == "rules"
                and slide.get("discussion") == _discussion(slide["claim"], "result")):
            limit = paper_sources.contrast_limit(slide, spec["meta"].get("scope_targets") or {}, materials)
        if template and generated:
            if ev.get("checked") is False:
                raise InputIssue("missing_input:evidence","模板页主张缺少原文定位。",slide=idx)
            content = _talk_content(slide, figure, limit, materials, slides)
            if constraints.get("interval_chart") is False or re.search(
                    r"(?:仅用|只用|仅限|只保留)(?:原图|原文|文字)|(?:勿|不|禁止)(?:自行)?(?:绘制|重绘|画|添加|新增).{0,6}图|"
                    r"\b(?:no (?:new |additional )?(?:charts?|figures?|graphics?)|text[ -]only|do not (?:draw|add|redraw))\b",
                    brief,re.I):
                content["interval"] = None
            visible = [content["title"], *content["body"]]
            return dict(layout=None, talk=content, source=slide, notes=slide["notes"],
                        items=[dict(t="text",id=f"content_{i}",s=value) for i,value in enumerate(visible)])
        return _slide_items(slide, idx, theme, metrics, canvas, figure, history, limit)

    authored = read_json(cim_path) if mode and cim_path else None
    if mode == "edit" and os.path.isfile(source):
        if os.path.realpath(source) == os.path.realpath(pptx_path):
            raise InputIssue("constraint_conflict", "输出文件与原始幻灯片路径冲突。")
        edits = (authored or case).get("edits")
        if edits is None:
            edits, pending = native_tasks.compile_edits(brief, pages)
            if pending:
                raise InputIssue("missing_input:edits", "无法完整解析编辑要求，请对照工作目录 original_pages.json 提供 edits。", pending=pending)
        if not edits:
            raise InputIssue("missing_input:edits", "编辑现有幻灯片需要编辑指令。")
        if not isinstance(edits, list) or not all(isinstance(edit, dict) for edit in edits):
            raise InputIssue("parse_error:json", "编辑指令必须是对象列表。")
        for edit in edits:
            op = edit.get("op")
            if op == "reorder":
                order = edit.get("order")
                if not isinstance(order, list) or not all(isinstance(i, int) for i in order):
                    raise InputIssue("constraint_conflict", "重排指令需要幻灯片编号列表。")
            elif not isinstance(edit.get("slide_id"), int):
                raise InputIssue("constraint_conflict", "编辑指令需要目标页编号。")
            elif op == "bar_axis" and profile.get("id")=="p7":
                continue
            elif op == "chart_point":
                from .native_frames import validate
                validate(edit, materials)
                continue
            elif op == "replace_figure" and "image" in edit and "text" not in edit:
                if "replacement" in edit:
                    raise InputIssue("constraint_conflict", "同时更新图号时需要指定原图号 text。")
                continue
            elif not isinstance(edit.get("text"), str):
                raise InputIssue("constraint_conflict", "编辑指令需要目标页编号和原始文字。")
            if op in ("replace_figure", "shorten") and not isinstance(edit.get("replacement"), str):
                raise InputIssue("constraint_conflict", "替换指令需要有效的替换文字。")
            if op == "replace_figure" and "image" not in edit:
                ref = edit["replacement"]
                if not ref or not any(ref in b["text"] for _, b in mat_mod.all_blocks(materials)):
                    raise InputIssue("missing_input:figure", "替换操作引用的图未在材料中找到。")
            elif op == "replace_figure" and not edit["replacement"].strip():
                raise InputIssue("constraint_conflict", "更新图号需要提供新图号。")
        def format_edits(prs, touched):
            if not constraints.get("reflow", False):
                return {}
            source_specs = _edited_specs(prs, case, materials, edits)
            pages = {}
            canvas = {"w": prs.slide_width.pt, "h": prs.slide_height.pt}
            for original, spec_slide in zip(prs.slides, source_specs):
                if original.slide_id not in touched:
                    continue
                try:
                    page = _edited_page(original, spec_slide, canvas, profile, metrics)
                except InputIssue:
                    # An optional reflow must not swallow the requested native edit.
                    page = None
                if page:
                    edited_pages[original.slide_id] = page
                    pages[original.slide_id] = page["layout"]
            return pages

        edit_options = {}
        if profile.get("id") == "p7":
            if os.path.isfile(os.path.join(os.path.dirname(__file__), "..", "src", "edit_review.py")):
                from src.edit_review import Review
            else:
                from package_src.p7.src.edit_review import Review
            edit_options["review"] = Review(materials)
        native, reports["edit_log"] = pptxout.edit_deck(source, pptx_path, edits, format_edits, input_dir,
                                                       **edit_options)
        reports["edit_log"]["source"] = os.path.basename(source)
        rejected = reports["edit_log"]["rejected"]
        if rejected:
            message = "缩写改变了原文的数字、单位、比较方向、否定、因果、语气或适用范围，已保留对应原文。"
            if profile.get("id") == "p7":
                message = "编辑未通过原意、完整图号或数据类别核对，已保留对应内容。请核查 edit_log.rejected。"
            issue = InputIssue("unsupported_edit", message, rejected=rejected)
        with io.BytesIO() as replay_file:
            _, replay = pptxout.edit_deck(source, replay_file, edits, format_edits, input_dir, **edit_options)
        saved_rows = reports["edit_log"]["slides"]
        edit_replay = {"scope": reports["edit_log"]["hash_scope"] + ", slide order",
                       "first": [r["after"] for r in saved_rows],
                       "replay": [r["after"] for r in replay["slides"]]}
        edit_replay["ok"] = saved_rows == replay["slides"]
        spec = {"slides": _edited_specs(native, case, materials, reports["edit_log"]["operations"])}
        if profile.get("id") == "p7":
            edit_options["review"].anchor_edits(spec["slides"], reports["edit_log"]["operations"],
                                                case.get("slide_evidence") or {})
        for spec_slide, row in zip(spec["slides"], saved_rows):
            spec_slide["rendered_layout"] = row.get("composition", "original")
    elif mode == "outline":
        from .runner import _read_text
        if os.path.isfile(os.path.join(os.path.dirname(__file__), "..", "src", "outline_figures.py")):
            from src import outline_figures
        else:
            from package_src.p8.src import outline_figures
        brief = _read_text(os.path.join(input_dir,"task.md"))
        paper = outline_figures.OutlineFigures(materials, input_dir, work_dir, out_dir)
        requested_figures = outline_figures.required(constraints, brief)
        spec = _outline_spec(materials, constraints, authored, brief)
        reports["outline"] = spec
        missing_slots=(spec.get("brief_coverage") or {}).get("unresolved")
        if missing_slots:
            issue=issue or InputIssue("semantic_incomplete","主讲仍缺材料或页数不足，请复核 "+", ".join(missing_slots))
        if not spec["pacing"]["fits"] or (spec["pacing"].get("recheck") and not spec["pacing"].get("short_script_verified")):
            issue = InputIssue("constraint_conflict", "主讲时间不足，详见 outline.json 的 pacing 逐页压缩建议。")
        if len({s["claim"] for s in _candidates(materials, include_heading_fallback=False)}) < 2:
            issue = InputIssue("missing_input:claims", "材料不足以支持多条独立主张，已生成简要提纲。")
    elif mode in ("edit", "template"):
        template_path = os.path.join(input_dir, constraints.get("template") or "template.pptx")
        template = template_path if mode == "template" and os.path.isfile(template_path) else None
        if authored and mode == "template":
            spec = authored
            for page in spec.get("slides", []):
                page.pop("data_frames", None)
        elif migration:
            spec = migration
        else:
            candidates = _candidates(materials)
            default_count = len(candidates) if template else min(10, len(candidates))
            count = int(constraints.get("slide_count") or default_count)
            if mode == "template":
                first = next((b for _, b in mat_mod.all_blocks(materials)), None)
                heading = first if first and first["kind"] == "heading" else None
                spec = {"slides": native_tasks.template_plan(candidates, constraints, brief, _talk_role, heading)}
            else:
                spec = {"slides": candidates[:count]}
        if not spec["slides"]:
            raise InputIssue("missing_input:claims", "模板填充需要至少一条主张。")
        for i, s in enumerate(spec["slides"], 1):
            s["no"] = i
            if not authored or mode == "edit":
                s["minutes"] = float(constraints.get("duration_min", 0)) / len(spec["slides"])
                s.setdefault("notes", "展示原文后，请听众根据页内定位核对这一主张的适用条件。")
            _anchor(s, materials)
        if template and os.path.realpath(template) == os.path.realpath(pptx_path):
            raise InputIssue("constraint_conflict", "输出文件与模板路径冲突。")
        if migration and os.path.realpath(source) == os.path.realpath(pptx_path):
            raise InputIssue("constraint_conflict", "套版输出与原稿路径冲突。")
        def template_page(slide):
            nonlocal issue
            ev = slide.get("evidence") or {}
            if ev.get("checked") is False:
                raise InputIssue("missing_input:evidence", "模板页的主张缺少可定位的引文。")
            block = paper.blocks.get(ev.get("locator"))
            title = slide.get("claim") or ""
            quote = ev.get("quote") or ""
            if (migration and not authored and ev.get("checked") and block
                    and block[0].get("kind") == "pptx" and block[1].get("page") == slide["no"]
                    and block[1].get("original_title") == title and quote == block[1]["text"]):
                # A full original title may contain punctuation, e.g. "Table 2. Results".
                support = "verbatim"
            else:
                support = pptxout.template_title_support(title, quote, block[1]["text"] if block else quote)
            if not authored and slide.get("section_heading"):
                title = slide["section_heading"]
                support = "section_heading"
            slide["title_support"] = support
            if support == "unverified":
                slide["supplied_claim"] = title
                slide["claim"] = title = quote
                issue = issue or InputIssue("missing_input:evidence", "所给标题未能从引文核实，已使用可定位原句。",
                                            slide=slide["no"])
            slide["notes"] = _speaker_notes(slide)
            body = [line for line in slide.get("bullets", []) if line and line != title]
            if block:
                slide["unsupported_bullets"] = [line for line in body if line not in block[1]["text"]]
                body = [line for line in body if line in block[1]["text"]]
            figure = native_tasks.original_picture(slide) if migration else paper.for_slide(slide)
            if figure and not migration:
                body = list(dict.fromkeys([*body, figure["caption"]]))
            return title, body, figure

        native, template_report = pptxout.adapt_template(
            template, pptx_path, spec["slides"], constraints.get("layouts", []), template_page,
            use_hans=mode == "template")
        if mode == "template" and template:
            native = native_tasks.handle_partial_geometry(native, pptx_path, template_report)
        if mode == "edit":
            issue = InputIssue("missing_input:starting_deck", "缺少原稿，已根据材料生成基础幻灯片。",
                               starting_deck="generated")
            reports["edit_log"] = {"starting_deck": "generated", "operations": []}
        else:
            reports["template_report"] = template_report
            if migration:
                native_tasks.verify_transfer(native, migration, template_report)
                template_report["migration"] = migration["migration"]
                if migration["migration"]["warnings"]:
                    issue = issue or InputIssue("semantic_incomplete", "部分原稿内容需要复核，详见套版报告。")
            template_report["source"] = os.path.basename(template) if template else "builtin"
            if template is None:
                template_report["fallback"] = "builtin"
                issue = InputIssue("missing_input:template", "缺少模板，已使用内置宽屏母版。")
    else:
        spec = load_spec(work_dir, materials, constraints, profile, explicit=cim_path, stage=stage)
        if profile.get("id") == "p6":
            rows = spec.get("slides") or []
            automatic = (spec.get("meta") or {}).get("producer") == "rules"
            for pos, row in enumerate(rows):
                quote = (row.get("evidence") or {}).get("quote") or row.get("claim", "")
                row.pop("interval_detail", None)
                if automatic and row.get("paper_report"):
                    detail = row.get("note_evidence") or {}
                    targets = (spec.get("meta") or {}).get("scope_targets") or {}
                    if detail.get("checked") and any(
                            target["locator"] == detail["locator"] and target["quote"] == detail["quote"]
                            for target in targets.get("primary_interval", [])):
                        row["interval_detail"] = detail["quote"]
                row["english_notes"] = notes_lang == "en" or (not notes_lang and
                    bool(re.search(r"[A-Za-z]", quote)) and not re.search(r"[一-鿿]", quote))
                if row["english_notes"] and automatic:
                    nxt = rows[pos+1] if pos+1 < len(rows) else {}
                    row["notes"], row["question"] = paper_sources.guidance(
                        row, row.get("story_role") or _talk_role(quote), nxt.get("story_role"), _citation)
        if not spec.get("slides"):
            spec["slides"] = _candidates(materials, preserve_attribution=profile.get("id")=="p6")[:1]
            issue = InputIssue("missing_input:claims", "材料仅支持简要摘录，已生成单页幻灯片。")
    if profile["deck"].get("evidence", True) is False:
        for slide in spec.get("slides", []):
            slide["evidence"] = {}
            slide.setdefault("notes", slide.get("claim"))
    else:
        for slide in spec.get("slides", []):
            if slide.get("kind") == "figure":
                _figure_caption(slide, materials)
            if profile.get("id")=="p6" and mode!="edit" and cim_path:
                _restore_scope(slide,materials,preserve_attribution=True)
            else:
                _anchor(slide, materials)

    slides = spec.get("slides") or []
    if profile.get("id")=="p6" and (spec.get("meta") or {}).get("excluded_reference_blocks"):
        reports["selection"] = dict(excluded_reference_blocks=spec["meta"]["excluded_reference_blocks"],
                                    selected=[dict(claim=s["claim"],role=s.get("story_role") or _talk_role(s["claim"]),
                                                   locator=s["evidence"]["locator"]) for s in slides])
    if not mode and constraints.get("slide_count") and len(slides) > int(constraints["slide_count"]):
        slides = slides[:int(constraints["slide_count"])]
    deck = {"canvas": {"w": 960.0, "h": 540.0},
            "slides": [], "title": spec.get("title") or case.get("title") or ""}
    generated = profile.get("id") in ("p6", "p8") and mode!="edit"
    template = None
    tpl = constraints.get("template")
    if generated and not tpl:
        candidates = [name for name in os.listdir(input_dir) if not name.startswith("~$")
                      and name.lower().endswith((".pptx",".potx"))
                      and re.search(r"template|master|模板|母版|\.potx$",name,re.I)]
        if len(candidates)==1:
            tpl = candidates[0]
            constraints["template"] = tpl
    if generated and tpl:
        cand = os.path.join(input_dir, tpl)
        if os.path.isfile(cand):
            template = cand
            master = pptxout._open_template(template, deck)
            deck["canvas"] = {"w": master.slide_width.pt, "h": master.slide_height.pt}
        else:
            issue = issue or InputIssue("missing_input:template", "指定模板缺失，已使用内置母版。")
    if profile.get("id") == "p6" and constraints.get("qa_minutes") is not None:
        total, reserved, budget = _talk_budget(constraints, len(slides))
        weights = [float(s.get("minutes") or 1) for s in slides]
        if any(not math.isfinite(w) or w <= 0 for w in weights):
            raise InputIssue("constraint_conflict", "逐页讲解时长必须为正数。")
        _allocate_minutes(slides, budget, weights)
        spec.update(talk_minutes=budget/100, qa_minutes=reserved/100,
                    qa_window={"start_min": budget/100, "end_min": total/100} if reserved else None)
    pdf_path = os.path.join(out_dir, "deck.pdf")
    pdf_info, native_render = None, None
    if designed:
        deck.update(canvas={"w": native.slide_width.pt, "h": native.slide_height.pt}, slides=designed)
    elif native is not None:
        from . import office_pdf
        size = (native.slide_width.pt, native.slide_height.pt)
        pdf_info, native_render = office_pdf.render(pptx_path, pdf_path, len(native.slides), size)
        deck.update(canvas=dict(zip(("w", "h"), size)), slides=[{"items": []} for _ in native.slides])
        if pdf_info is None:
            deck.update(_native_scene(native, engine, os.path.join(work_dir, "preview-media")))
            for i, original in enumerate(native.slides):
                page = edited_pages.get(original.slide_id) or deck["slides"][i]
                deck["slides"][i] = page
                page["items"].append(scene_mod._text_item("preview_warning", size[0] - 8,
                    size[1] - 5, "简化预览 · 母版和字体请以 PPTX 为准", 9, anchor="end"))
            issue = issue or InputIssue("missing_input:office_renderer", native_render["detail"])
    else:
        for i, s in enumerate(slides, 1):
            if profile["deck"].get("evidence", True):
                original = s.setdefault("speaker_guidance", s.get("notes") or "")
                s["notes"] = _speaker_notes(dict(s, notes=original))
            built = source_page(s, i, profile, deck["canvas"],
                                 [p["layout"] for p in deck["slides"]])
            deck["slides"].append(built)

    for source_slide, page in zip(slides, deck["slides"]):
        if page.get("layout"):
            source_slide["rendered_layout"] = page["layout"]
            if native is None:
                source_slide["layout"] = page["layout"]
    write_json(os.path.join(work_dir, "deck.json"), spec)

    # ---- render
    if generated and template:
        from . import native_tasks, office_pdf
        template_rows = []
        layout_names = constraints.get("layouts") or []
        if not isinstance(layout_names,list) or not all(isinstance(v,str) for v in layout_names):
            raise InputIssue("constraint_conflict","layouts 需按页提供版式名称列表。")
        for page in deck["slides"]:
            src, planned = page["source"], page["talk"]
            template_rows.append(dict(claim=src.get("claim"),kind=src.get("kind"),
                                      layout=src.get("template_layout"),notes=src["notes"],
                                      evidence=src["evidence"],_talk=planned))
        def talk_page(row):
            plan = row["_talk"]
            return plan["title"], plan["body"], plan["image"]
        native, info = pptxout.adapt_template(template,pptx_path,template_rows,layout_names,talk_page,use_hans=True)
        native = native_tasks.handle_partial_geometry(native,pptx_path,info)
        info.update(source=os.path.basename(template),removed_samples=len(master.slides))
        reports["template_report"] = info
        for src, actual, record in zip(slides,native.slides,info["slides"]):
            src["rendered_layout"] = actual.slide_layout.name
            record["role"] = deck["slides"][record["slide"]-1]["talk"]["role"]
            record["slide_id"] = actual.slide_id
        write_json(os.path.join(work_dir,"deck.json"),spec)
    pptx_info = ({"bytes": os.path.getsize(pptx_path)} if native is not None else
                 pptxout.write_deck(deck, pptx_path, png_dir=None, template=template))
    if generated and template:
        size = (deck["canvas"]["w"], deck["canvas"]["h"])
        pdf_info, native_render = office_pdf.render(pptx_path, pdf_path, len(slides), size)
        if pdf_info is None:
            issue = issue or InputIssue("missing_input:office_renderer", native_render["detail"])
    if pdf_info is None:
        fallback = (_native_scene(native, engine, os.path.join(work_dir, "preview-media"))
                    if generated and template else deck)
        pdf_info = pdfout.write_pages([{"canvas": deck["canvas"], "items": s["items"]}
                                       for s in fallback["slides"]], pdf_path, fontset,
                                      title=deck["title"])
    png_dir = ensure_dir(os.path.join(out_dir, "previews"))
    pngs = []
    for i in range(pdf_info["pages"]):
        png_path = os.path.join(png_dir, "slide-%02d.png" % (i + 1))
        raster.from_pdf_page(pdf_path, png_path, 150, page=i)
        pngs.append(png_path)
    sheet = raster.contact_sheet(pngs, os.path.join(out_dir, "contact-sheet.png"), cols=3)

    reopened = pptxout.reopen_report(pptx_path)
    if native is None:
        reports["template_report"] = {"source": os.path.basename(template) if template else "builtin",
                                      "removed_samples": pptx_info.get("removed_samples", 0),
                                      "slide_size_pt": reopened["slide_size_pt"],
                                      "layouts_found": reopened["layouts_found"],
                                      "slides": reopened["slides"]}

    # ---- checks
    checks = _checks(spec, slides, deck, materials, pdf_info, reopened, constraints,
                     profile, engine)
    checks["pptx"] = {"file": os.path.basename(pptx_path), "bytes": pptx_info["bytes"],
                      "slides": reopened["slide_count"], "shapes": reopened["shape_count"],
                      "notes_chars": reopened["notes_chars"],
                      "checks": {"reopens": reopened["reopened"],
                                 "slide_count_matches": reopened["slide_count"] == len(deck["slides"]),
                                 "has_text_shapes": reopened["text_shapes"] >= len(deck["slides"]) * 2,
                                 "has_notes": reopened["notes_chars"] > 0}}
    checks["pdf"] = {"file": os.path.basename(pdf_path), "bytes": pdf_info["bytes"],
                     "pages": pdf_info["pages"], "fonts": pdf_info["fonts"],
                     "text_chars": pdf_info["text_chars"],
                     "checks": {"page_size_16_9": abs(pdf_info["page_mm"][0] - 338.7) < 1.0,
                                "fonts_embedded": all((f.get("ext") or "n/a") not in ("n/a", "")
                                                      for f in pdf_info["fonts"]),
                                "text_extractable": pdf_info["text_chars"] > 200,
                                "pages_match_slides": pdf_info["pages"] == len(deck["slides"])}}
    checks["png"] = {"files": len(pngs), "dpi": 150,
                     "checks": {"one_per_slide": len(pngs) == len(deck["slides"])}}

    if generated:
        import pymupdf
        editable = pptxout.Presentation(pptx_path)
        aligned = []
        with pymupdf.open(pdf_path) as delivered:
            matched = []
            for spec_page, page, native_page, source in zip(deck["slides"], delivered, editable.slides, slides):
                visible = ["".join(it["s"].split()) for it in spec_page["items"]
                           if it.get("t") == "text" and it.get("s", "").strip() and it["id"] != "locator"]
                actual = "".join(page.get_text().split())
                matched.append(bool(visible) and all(text in actual for text in visible))
                text = "".join("".join(sh.text.split()) for sh in native_page.shapes if sh.has_text_frame)
                note = native_page.notes_slide.notes_text_frame
                locator = (source.get("evidence") or {}).get("locator")
                aligned.append(bool(visible and note and locator and locator in note.text)
                               and all(t in text for t in visible))
        checks["pptx"]["checks"]["aligned_text_notes"] = len(aligned) == len(slides) and all(aligned)
        reports["template_report"]["page_alignment"] = [
            {"slide": n, "pptx_text_and_notes": a, "pdf_text": b}
            for n, (a, b) in enumerate(zip(aligned, matched), 1)]
        if template:
            if native_render:
                reports["template_report"]["render"] = native_render
                checks["pdf"].update(native_render)
                checks["pdf"]["checks"]["rendered_from_pptx"] = native_render["fidelity"] == "native"
            checks["pdf"]["checks"].pop("page_size_16_9")
            checks["pdf"]["checks"]["matches_pptx_size"] = all(
                abs(v - actual) < 0.1 for v, actual in zip(pdf_info["page_pt"], reopened["slide_size_pt"]))
        if template and native_render and native_render.get("fidelity")=="native":
            rows = native_tasks.verify_pdf(native,pdf_path,template_rows=reports["template_report"]["slides"])
            checks["pdf"]["native_text_audit"] = rows
            checks["pdf"]["checks"]["native_page_text"] = len(rows)==len(slides) and all(not r["missing"] for r in rows)
            template_issue = native_tasks.delivery_issue("template",reports,checks)
            issue = issue or template_issue
        checks["pdf"]["pages_with_expected_text"] = matched
        checks["pdf"]["checks"]["text_extractable"] = len(matched) == len(slides) and all(matched)

    if mode:
        if mode == "outline":
            import pymupdf
            def normalized_content(text):
                return re.sub(r"[\W_]+", "", text.casefold())
            with pymupdf.open(pdf_path) as delivered:
                matched = [bool(normalized_content(s["claim"])) and
                           normalized_content(s["claim"]) in normalized_content(page.get_text())
                           for s, page in zip(slides, delivered)]
            checks["pdf"]["pages_with_expected_claim"] = matched
            checks["pdf"]["checks"]["text_extractable"] &= len(matched)==len(slides) and all(matched)
            checks["evidence"]["backup_failed"] = [s["question"] for s in spec["qa_backup"]
                                                  if not s["evidence"]["checked"]]
            checks["evidence"]["ok"] &= not checks["evidence"]["backup_failed"]
        if native is not None and not generated:
            checks["pdf"]["checks"].pop("page_size_16_9")
            checks["pdf"]["checks"]["matches_pptx_size"] = all(
                abs(v - actual) < 0.1 for v, actual in zip(pdf_info["page_pt"], reopened["slide_size_pt"]))
            checks["pdf"].update(native_render or {"renderer": "vector scene"})
            if native_render:
                checks["pdf"]["checks"]["rendered_from_pptx"] = native_render["fidelity"] == "native"
                checks["png"]["source"] = "deck.pdf"
            checks["pdf"]["checks"]["text_extractable"] = pdf_info["text_chars"] > 0
            checks["pptx"]["checks"]["has_text_shapes"] = all(s["texts"] for s in reopened["slides"])
            if mode == "edit" and not any(s["notes"] for s in slides):
                del checks["pptx"]["checks"]["has_notes"]
            if mode in ("edit", "template") and native_render and native_render.get("fidelity") == "native":
                if mode == "template":
                    rows = native_tasks.verify_pdf(native, pdf_path, template_rows=reports["template_report"]["slides"])
                else:
                    rows = native_tasks.verify_pdf(native, pdf_path)
                checks["pdf"]["native_text_audit"] = rows
                checks["pdf"]["checks"]["native_page_text"] = len(rows) == len(slides) and all(
                    not row["missing"] for row in rows)
    if mode == "template":
        # Collect page-level font diagnostics even if migration already needs review.
        template_issue = native_tasks.delivery_issue(mode, reports, checks)
        issue = issue or template_issue
    elif mode == "edit":
        issue = issue or native_tasks.delivery_issue(mode, reports, checks)
    if profile.get("id")=="p8" and constraints.get("slide_count",0)>len(slides):
        issue=issue or InputIssue("missing_input:claims",
            f"可核对的独立主张不足，要求 {constraints['slide_count']} 页，已交付 {len(slides)} 页，请补充材料。")
    if profile.get("id") in ("p6","p8") and mode!="edit":
        conflicts = [dict(locator=b["locator"],quote=sentence,reason="source_identity_conflict")
                     for _,b in mat_mod.all_blocks(materials)
                     for sentence in re.split(r"(?<=[。！？；;])|(?<=[.!?])\s+",b["text"])
                     if re.search(r"^\s*(?:本研究|本文|本试验|our study|this study)\s*[:：]\s*(?:既往|先前|前人|prior |previous |earlier )",sentence,re.I)]
        if conflicts:
            reports["source_review"]=conflicts
            for entry in conflicts:
                target=next((sl for sl in slides if sl["evidence"].get("locator")==entry["locator"]
                             and sl["evidence"].get("quote") in entry["quote"]),None)
                if target:
                    target.setdefault("evidence_issues",[]).append(entry)
        if conflicts or any(s.get("figure_issue") or s.get("evidence_issues") for s in slides):
            issue=issue or InputIssue("semantic_incomplete","来源身份、单位或图像待复核，详见 uncertainty 和来源复核记录。")
    if (profile.get("id")=="p6" and mode!="edit" and constraints.get("_display_refs")) or (
            mode=="outline" and requested_figures):
        coverage = (outline_figures.coverage(slides, requested_figures) if mode=="outline"
                    else paper_sources.coverage(slides, constraints["_display_refs"]))
        reports["required_figures"] = coverage
        checks["evidence"]["required_figures"] = coverage
        checks["evidence"]["ok"] &= coverage["ok"]
        if not coverage["ok"]:
            issue = issue or InputIssue("semantic_incomplete", "指定图表未全部展示，请核对 required_figures.json。")
    if profile.get("id")=="p6" and mode!="edit":
        targets=(spec.get("meta") or {}).get("scope_targets") if (spec.get("meta") or {}).get("producer")=="rules" else None
        if targets:
            scope=paper_sources.scope_report(targets,deck["slides"])
            reports["paper_scope"]=scope
            checks["evidence"]["paper_scope"]=scope
            checks["evidence"]["ok"] &= scope["ok"]
            if not scope["ok"]:
                issue=issue or InputIssue("semantic_incomplete","样本、区间或适用范围缺失，或区间归属待核对，请查 paper_scope.json。")
    if profile.get("id")=="p6" and generated and tpl and not template:
        checks["pptx"]["checks"]["requested_template"] = False
    if profile.get("id")=="p6" and mode!="edit" and any((s.get("figure") or {}).get("clip") for s in slides):
        audit = paper_sources.audit(slides, paper, pptx_path, pdf_path)
        reports["pdf_figure_audit"] = audit
        checks["pptx"]["checks"]["pdf_figures"] = audit["ok"]
        if not audit["ok"]:
            issue = issue or InputIssue("semantic_incomplete", "原图与成品回读不一致，请核对 pdf_figure_audit.json。")
    if panel_rows:
        reports["panel_audit"]=panel_rows
        if not all(r["ok"] for r in panel_rows):
            issue=issue or InputIssue("semantic_incomplete","复合图面板不完整或有歧义，详见 panel_audit.json。")
    if mapped:
        audit = mapped.audit(slides,pptx_path,pdf_path,pngs)
        reports["figure_audit"] = audit
        checks["pptx"]["checks"]["mapped_figures"] = audit["ok"]
        if not audit["ok"]:
            issue = issue or InputIssue("semantic_incomplete", "图号映射未通过复核，见 figure_audit.json。")
    checks["summary"] = exportcheck.summarize(checks)
    checks["export_ok"] = checks["summary"]["ok"]

    status = _status(materials, slides, checks, constraints)
    if issue:
        status = "partial"
    artifacts = {"editable": "deck.pptx", "pdf": "deck.pdf",
                 "exports": [{"format": "pptx", "path": "deck.pptx", "bytes": pptx_info["bytes"]},
                             {"format": "pdf", "path": "deck.pdf", "bytes": pdf_info["bytes"],
                              "pages": pdf_info["pages"]}],
                 "previews": []}
    for path in [sheet["path"], *pngs]:
        if path:
            relative = os.path.relpath(path, out_dir).replace(os.sep, "/")
            artifacts["exports"].append({"format": "png", "path": relative,
                                         "bytes": os.path.getsize(path)})
            artifacts["previews"].append(relative)

    # Record each finished file before assembling the output contract.
    import hashlib
    artifacts["delivery_sha256"] = {}
    for record in artifacts["exports"]:
        with open(os.path.join(out_dir, record["path"]), "rb") as stream:
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1048576), b""):
                digest.update(chunk)
            artifacts["delivery_sha256"][record["path"]] = digest.hexdigest()
    total_min = sum(float(s.get("minutes") or 0) for s in slides)
    for key, report in reports.items():
        artifacts[key] = key + ".json"
        write_json(os.path.join(out_dir, artifacts[key]), report)
    outline = [{"no": i, "kind": s.get("kind"), "claim": s.get("claim"),
                "minutes": s.get("minutes"), "layout": s.get("rendered_layout"),
                "shortened": s.get("shortened", []), "evidence": (s.get("evidence") or {}).get("locator"),
                "figure": s.get("figure"), "figure_reference": (s.get("evidence") or {}).get("figure")}
               for i, s in enumerate(slides, 1)]
    claims = []
    if mode in ("edit", "template") and native is not None:
        native_tasks.trace_objects(native, slides, materials, source if migration or edit_replay else None,
                                   reports.get("edit_log"))
        if profile.get("id") == "p7" and edit_replay:
            edit_options["review"].check_evidence(slides)
    for i, s in enumerate(slides, 1):
        ev = dict(s.get("evidence") or {})
        claims.append({"slide": i, "claim": s.get("claim"), "evidence": ev,
                       **({"figure":s["figure"]} if profile.get("id") in ("p6","p8") and mode!="edit" and s.get("figure") else {}),
                       **({"objects": s["objects"]} if "objects" in s else {}),
                       **{key:s[key] for key in ("scope_evidence","interval_reading") if key in s},
                       **({"note_evidence": s["note_evidence"]} if s.get("note_evidence") else {})})
    notes = {"total_chars": sum(len(s.get("notes") or "") for s in slides),
             "per_slide": [{"slide": i, "chars": len(s.get("notes") or ""),
                            "notes": s.get("notes")} for i, s in enumerate(slides, 1)]}

    from . import contract as contract_mod
    result = contract_mod.build(
        case, {"entities": [], "relations": [], "numerics": [], "unknown": [],
               "legend": [], "zones": []}, None, artifacts, checks,
        {"deck": {"slides": len(slides), "minutes": total_min,
                  "minutes_budget": constraints.get("duration_min"),
                  **({"budget_sources":budget_sources} if budget_sources else {}),
                  **({k: spec[k] for k in ("qa_minutes", "talk_minutes", "qa_window")} if "talk_minutes" in spec else {})},
         "checks": {k: v.get("checks") for k, v in checks.items() if isinstance(v, dict)}},
        materials, status, _uncertainty(materials, checks, constraints, slides),
        [{"what": "built %d slides from the deck spec" % len(slides),
          "why": "one claim per slide, each with a source anchor"},
         {"what": "rendered PPTX + PDF + %d slide previews" % len(pngs),
          "why": "reviewers must be able to see the real output"}],
        extra={"figure": [s["figure"] | {"slide": i} for i, s in enumerate(slides, 1) if s.get("figure")],
               "outline": outline, "claims": claims, "notes": notes, **reports,
               "slides": {"count": len(slides), "size_pt": deck["canvas"],
                          "preview_files": len(pngs)}})
    if os.path.isfile(pdf_path):
        try:
            result["qa"]["render_review"]=_render_review(pdf_path,claims)
        except (ImportError,RuntimeError,ValueError,OSError,AttributeError,KeyError,TypeError) as exc:
            result["qa"]["render_review_error"]=str(exc)
    if profile.get("id") in ("p6","p8") and reports.get("required_figures",{}).get("missing"):
        result["uncertainty"].append(dict(item="required_figures", reason="required_figure_not_displayed",
                                          missing=reports["required_figures"]["missing"]))
    if profile.get("id")=="p6" and reports.get("paper_scope",{}).get("missing"):
        result["uncertainty"].append(dict(item="paper_scope", reason="scope_missing_from_talk",
                                          missing=reports["paper_scope"]["missing"]))

    sc = {"profile": profile.get("id"), "case_id": result.get("case_id"),
          "status": status,
          "checks": [{"name": "contract",
                      "ok": result["_contract_report"]["covered"] == result["_contract_report"]["fields"],
                      "blocking": True,
                      "detail": result["_contract_report"]},
                     {"name": "evidence", "ok": checks["evidence"]["ok"],
                      "blocking": True, "detail": checks["evidence"]},
                     {"name": "structure", "ok": checks["structure"]["ok"],
                      "blocking": True, "detail": checks["structure"]},
                     {"name": "export", "ok": checks["export_ok"],
                      "blocking": True, "detail": {k: v.get("checks") for k, v in checks.items()
                                                   if isinstance(v, dict) and "checks" in v}},
                     {"name": "notes", "ok": checks["notes"]["ok"],
                      "blocking": False, "detail": checks["notes"]}],
          "ok": None, "summary": ""}
    if edit_replay is not None:
        rejected = reports["edit_log"]["rejected"]
        sc["checks"].append({"name": "requested_edits", "blocking": True,
                             "ok": not rejected, "detail": {"rejected": rejected}})
        sc["checks"].append({"name": "determinism", "blocking": True,
                             "ok": edit_replay["ok"], "detail": edit_replay})
    sc["failed"] = [c["name"] for c in sc["checks"] if not c["ok"]]
    sc["would_block_release"] = [c["name"] for c in sc["checks"]
                                 if not c["ok"] and c.get("blocking")]
    sc["ok"] = not sc["would_block_release"]
    sc["summary"] = "%d/%d blocks passed" % (len(sc["checks"]) - len(sc["failed"]),
                                            len(sc["checks"]))
    if not sc["ok"] and status == "success":
        status = "partial"
        result["status"] = status
        sc["status"] = status

    if mode == "edit" and reports["edit_log"].get("starting_deck") == "generated":
        result["starting_deck"] = "generated"
    if "contract" in sc["would_block_release"] and not issue:
        issue=InputIssue("contract_incomplete","未完成全部交付字段，请核对 _contract_report.unresolved。")
    explain(result, issue)
    write_json(os.path.join(out_dir, "slide_evidence.json"),
               {"case_id": result["case_id"], "slides": claims})
    write_text(os.path.join(out_dir, "speakers_notes.md"), _notes_md(slides, profile.get("id") == "p6"))
    notices = []
    if mode=="outline":
        pace=spec["pacing"]
        if os.path.isfile(os.path.join(os.path.dirname(__file__), "..", "src", "briefing.py")):
            from src.briefing import answer_notes
        else:
            from package_src.p8.src.briefing import answer_notes
        notices.append(answer_notes(spec))
        origin="逐页输入记录" if pace["source"]=="provided_laps" else "仅主张朗读估算，不含展开讲解"
        notices.extend(["## 控时复核", f"{origin}合计 {pace['required_seconds']:g} 秒，主讲预算 {pace['budget_seconds']:g} 秒。"])
        for row in pace["pages"]:
            notices.append(f"- 第 {row['page']} 页目标 {row['target_seconds']:g} 秒，建议至少压缩 {row['cut_seconds']:g} 秒。")
        if pace.get("short_script"):
            confirmed=pace["short_script_verified"]
            banner="压缩稿复测各页均在预算内。" if confirmed else "原排练超时，压缩稿仍需逐页重测。"
            lines=["# 压缩试讲稿", "", "只读引文段，讨论与预计提问留至问答。"+banner, ""]
            for item in pace["short_script"]:
                lines += [f"## 第 {item['page']} 页 · 目标 {item['target_seconds']:g} 秒", "",
                          item["text"], "", "依据 " + "、".join(item["sources"]), ""]
            write_text(os.path.join(out_dir,"short_script.md"),"\n".join(lines))
            artifacts["short_script"]="short_script.md"
            notices.append("压缩稿见 short_script.md。"+banner)
            if pace.get("recheck"):
                rec=pace["recheck"]
                notices.append(f"复测来源 {rec.get('source','未知')}，复核结果 {rec['reason']}。")
                for page in rec.get("pages",[]):
                    notices.append(f"- 第 {page['page']} 页复测 {page['seconds']:g} 秒，超出 {page['over_seconds']:g} 秒。")
    if profile.get("id")=="p6":
        from .runner import _read_text
        if budget_warning:
            notices.append(budget_warning)
        # Never reinterpret a Q&A allocation as the requested talk duration.
        for field, pattern in (("slide_count", r"(?<![\d.])(\d+)[ -]*(?:slides?\b|页)"),
                               ("duration_min", r"(?<![\d.])(\d+(?:\.\d+)?)[ -]*(?:minutes?\b|min\b|分钟)")):
            budget = constraints.get(field)
            if budget is None:
                continue
            for origin,text in [("case.task",case.get("task","")),("task.md",_read_text(os.path.join(input_dir,"task.md")))]:
                for match in re.finditer(pattern,str(text),re.I):
                    if _budget_part(field,str(text),match):
                        continue
                    value=float(match[1])
                    if value==float(budget):
                        continue
                    if field=="duration_min" and value in (spec.get("talk_minutes"),constraints.get("qa_minutes")):
                        continue
                    note = f"核对 {origin} 的 {match[0]}，本稿按 constraints.{field} = {budget} 编排。"
                    notices.append(note)
                    result.setdefault("uncertainty",[]).append(dict(item=field,reason="brief_budget_mismatch",detail=note))
    write_text(os.path.join(out_dir, "outline.md"), _outline_md(slides, total_min,
               constraints.get("duration_min"), spec.get("qa_window"),
               spec.get("qa_backup") if mode == "outline" else None) +
               ("\n\n"+"\n".join(notices) if notices else ""))
    from .selfcheck import reconcile
    reconcile(sc,result)
    if mode=="outline":
        if os.path.isfile(os.path.join(os.path.dirname(__file__),"..","src","presenter.py")):
            from src.presenter import handout
        else:
            from package_src.p8.src.presenter import handout
        write_text(os.path.join(out_dir,"presenter.html"),handout(spec,materials,pngs,result["status"]))
        result["artifacts"]["presenter"]="presenter.html"
    write_json(os.path.join(out_dir, "selfcheck.json"), sc)
    write_text(os.path.join(out_dir, "selfcheck.md"), _selfcheck_md(sc))
    result["qa"]["seconds"] = round(time.time() - t0, 3)
    write_json(os.path.join(out_dir, "result.json"), result)
    try:
        write_json(os.path.join(work_dir, "run.json"),
                   {"profile": profile.get("id"), "elapsed_s": result["qa"]["seconds"],
                    "finished": now_iso()})
    except OSError as exc:
        print("Optional run log unavailable:",type(exc).__name__)
    return result


def _figure_profile(profile: dict) -> dict:
    base = dict(profile.get("figure_base") or {})
    fig = {
        "id": "p6-strip", "kind": "figure",
        "canvas": base.get("canvas", {"w_mm": 150, "h_mm": 62, "dpi": 300, "margin_mm": 4}),
        "type": base.get("type", {"title": 0.1, "entity": 5.6, "note": 4.8, "panel": 6,
                                  "zone_label": 4.6, "leading": 1.2, "min_pt": 4.2}),
        "stroke": base.get("stroke", {"box": 0.6, "flow": 0.8, "hair": 0.3, "zone": 0.4}),
        "palette": profile.get("palette") or ["#0072B2"],
        "layout": {"grammar": "lanes", "gap_x": 8, "gap_y": 4, "node_pad_x": 3, "node_pad_y": 2,
                   "max_node_pt": 60, "feedback_offset": 6, "title": False, "legend": False,
                   "footnote": False, "auto_panels": False, "zones": "off", "kind_order": [],
                   "fit_canvas": True, "crop_pad": 5},
        "cim": profile.get("cim") or {"max_entities": 9, "default_zone": "main",
                                      "kind_rules": [], "zone_rules": [], "zone_labels": {}},
        "exports": {"formats": ["png"], "dpi": 300},
        "qa": {"min_font_pt": 4.0, "max_overlaps": 0, "max_text_overflow": 0,
               "max_offcanvas": 0, "max_edge_crossings": 6},
    }
    return fig


def _checks(spec, slides, deck, materials, pdf_info, reopened, constraints, profile, engine):
    # evidence per slide
    ev_ok, ev_rows = 0, []
    for s in slides:
        ev = s.get("evidence") or {}
        quote = ev.get("quote")
        rec = ev
        res = ev_mod.verify(rec, materials) if quote and rec else {"ok": False, "reason": "no_quote"}
        ev_ok += 1 if res["ok"] else 0
        ev_rows.append({"slide": s.get("no"), "quote": (quote or "")[:80],
                        "locator": (rec or {}).get("locator"), "ok": res["ok"],
                        "reason": res.get("reason")})
    evidence = {"checked": len(slides), "passed": ev_ok,
                "pass_rate": round(ev_ok / max(1, len(slides)), 3),
                "rows": ev_rows, "ok": ev_ok == len(slides)}

    # structure: constraints + one claim per slide
    problems = []
    want = constraints.get("slide_count")
    if want and len(slides) != int(want):
        problems.append("slide_count %d != %s" % (len(slides), want))
    no_claim = [i for i, s in enumerate(slides, 1) if not (s.get("claim") or "").strip()]
    if no_claim:
        problems.append("slides without claim: %s" % no_claim)
    budget = constraints.get("duration_min")
    if spec.get("qa_minutes"):
        budget = spec["talk_minutes"]
    total = sum(float(s.get("minutes") or 0) for s in slides)
    if budget and abs(total - float(budget)) > 0.05 * float(budget):
        problems.append("minutes %.1f != budget %s" % (total, budget))
    structure = {"problems": problems, "total_minutes": round(total, 2),
                 "budget": budget, "ok": not problems}

    # notes must add information, not echo the slide
    notes_rows, bad = [], []
    for s in slides:
        body = " ".join([s.get("claim") or ""] + list(s.get("bullets") or []))
        note = s.get("notes") or ""
        j = _jaccard(body, note)
        notes_rows.append({"slide": s.get("no"), "jaccard": round(j, 2)})
        if note and j >= 0.5:
            bad.append(s.get("no"))
    notes = {"rows": notes_rows, "echoing_slides": bad, "ok": not bad}

    return {"evidence": evidence, "structure": structure, "notes": notes}


def _jaccard(a: str, b: str) -> float:
    ta = set(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]{2,}", (a or "").lower()))
    tb = set(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]{2,}", (b or "").lower()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _render_review(pdf_path,claims):
    """Advisory observations from final PDF text. Never rewrite source charts or masters."""
    import pymupdf
    pages=[]
    with pymupdf.open(pdf_path) as pdf:
        for index,page in enumerate(pdf):
            objects=claims[index].get("objects",[]) if index<len(claims) else []
            bars=[o for o in objects if o.get("bar_chart")]
            spans=[s for b in page.get_text("dict",flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]
                   for line in b.get("lines",[]) for s in line["spans"] if s["text"].strip()]
            fonts=sorted({s["font"] for s in spans})
            review=[]
            for o in bars:
                for axis in o["value_axes"]:
                    if axis["minimum"] not in ("0","0.0"):
                        review.append(dict(reason="check_bar_baseline",shape=o["shape"],axis=axis,
                                           note="核对渲染页柱图基线。自动刻度不代表从零起，原图与工作簿未因提示修改。"))
            small=[s for s in spans if s["size"]<13 and s["bbox"][1]<page.rect.height*.88]
            if small:
                review.append(dict(reason="small_type",count=len(small),min_pt=round(min(s["size"] for s in small),1),
                                   examples=[s["text"][:50] for s in small[:3]]))
            for i,s in enumerate(spans):
                if (i and re.fullmatch(r"[\u4e00-\u9fff，。；！？]",s["text"].strip()) and s["size"]>=16
                    and len(spans[i-1]["text"])>=6 and abs(s["bbox"][0]-spans[i-1]["bbox"][0])<4
                    and 0<s["bbox"][1]-spans[i-1]["bbox"][1]<2.2*s["size"]):
                    review.append(dict(reason="possible_orphan",text=s["text"],bbox=s["bbox"]))
            pages.append(dict(slide=index+1,fonts=fonts,review=review))
    return pages


def _status(materials, slides, checks, constraints) -> str:
    if not materials.get("sources"):
        return "failed"
    if not slides:
        return "failed"
    if any(slide.get("figure_issue") or slide.get("evidence_issues") for slide in slides):
        return "partial"
    if not checks["evidence"]["ok"] or not checks["structure"]["ok"] or not checks["export_ok"]:
        return "partial"
    return "success"


def _uncertainty(materials, checks, constraints, slides) -> list:
    out = []
    for w in materials.get("warnings", []):
        out.append({"item": w.get("file"), "reason": w.get("issue"), "detail": w.get("detail")})
    for row in checks["evidence"]["rows"]:
        if not row["ok"]:
            out.append({"item": "slide %s" % row["slide"], "reason": "evidence_" + str(row["reason"]),
                        "detail": row["quote"]})
    for slide in slides:
        item = "slide %s" % slide.get("no")
        out.extend(dict(entry,item=item) for entry in slide.get("evidence_issues",[]))
        if slide.get("citation_only"):
            out.append(dict(item=item,reason="citation_only_no_graphic",locator=slide["evidence"]["locator"]))
        if slide.get("figure_issue"):
            out.append({"item": item, "reason": slide["figure_issue"],
                        "source_images": (slide.get("figure") or {}).get("source_images",[]),
                        "locator": (slide.get("evidence") or {}).get("locator")})
        if slide.get("body_coverage", 1) < .08:
            out.append({"item": item, "reason": "sparse_source_layout", "coverage": slide["body_coverage"]})
        if slide.get("supplied_claim"):
            out.append({"item": item, "reason": "supplied_claim_replaced_by_quote",
                        "detail": slide["supplied_claim"]})
        if slide.get("long_title"):
            out.append({"item": item, "reason": "no_short_clause_boundary", "detail": slide["long_title"]})
        for bullet in slide.get("unsupported_bullets", []):
            out.append({"item": item, "reason": "bullet_without_verbatim_source", "detail": bullet})
    for p in checks["structure"]["problems"]:
        out.append({"item": "structure", "reason": "constraint_mismatch", "detail": p})
    if constraints.get("template") is None and not constraints.get("source_deck"):
        out.append({"item": "template", "reason": "no_template_supplied",
                    "detail": "built-in 16:9 master used; if the case supplies a .pptx master "
                              "it is opened and inherited instead"})
    return out


def _notes_md(slides, label_sources=False) -> str:
    lines = ["# Speaker notes", ""]
    for i, s in enumerate(slides, 1):
        lines.append("## Slide %d — %s" % (i, (s.get("claim") or "")))
        lines.append("")
        lines.append(s.get("notes") or "_no notes_")
        quote = (s.get("evidence") or {}).get("quote")
        if quote:
            if label_sources:
                label = "Source quotation" if s.get("english_notes") else "原文引句"
                lines.extend(["", f"**{label}** · {_citation(s['evidence'])}", "", "> " + quote.replace("\n", "\n> ")])
            else:
                lines.extend(["", quote])
        lines.append("")
    return "\n".join(lines)


def _outline_md(slides, total, budget, qa_window=None, qa_backup=None) -> str:
    summary="Total: %.1f min (budget %s)" % (total, budget)
    if qa_window:
        end=qa_window["end_min"]
        summary=f"Talk {total:g} min + Q&A {end-qa_window['start_min']:g} min = {end:g} min total"
    lines = ["# Outline", "", summary, "",
             "| # | claim | min | evidence |", "|---|---|---|---|"]
    for i, s in enumerate(slides, 1):
        ev = s.get("evidence") or {}
        lines.append("| %d | %s | %s | %s |" % (
            i, (s.get("claim") or "").replace("|", "\\|"), s.get("minutes"),
            _citation(ev) or ev.get("figure") or "-"))
    if qa_window and slides and all(s.get("english_notes") for s in slides):
        lines.extend(["", "## Timing", ""])
        lines.extend(f"- Slide {s['no']} · {s['start_min']:g}–{s['end_min']:g} min" for s in slides)
        lines.append(f"- Q&A · {qa_window['start_min']:g}–{qa_window['end_min']:g} min")
    elif qa_window:
        lines.extend(["", "## 时间安排", ""])
        lines.extend(f"- 第 {s['no']} 页：{s['start_min']:g}–{s['end_min']:g} 分钟" for s in slides)
        lines.append(f"- 问答：{qa_window['start_min']:g}–{qa_window['end_min']:g} 分钟")
    if qa_backup:
        lines.extend(["", "## 主讲提示", ""])
        for slide in slides:
            lines.append(f"- 第 {slide['no']} 页：{slide['why']}。预计提问：{slide['question']}")
        lines.extend(["", "## 独立备答", ""])
        for index,row in enumerate(qa_backup,1):
            evidence = row["evidence"]
            lines.extend([f"### 备答 {index} · {row['question']}", "", row["claim"], ""])
            if evidence.get("quote") and evidence["quote"] != row["claim"]:
                lines.extend([evidence["quote"], ""])
            lines.extend([f"依据：{_citation(evidence) or '待核查'}", ""])
            if row.get("related_slide"):
                lines.extend([f"讨论时可回到第 {row['related_slide']} 页。", ""])
            if row.get("scope"):
                lines.extend([row["scope"], ""])
    return "\n".join(lines) + "\n"


def _selfcheck_md(sc) -> str:
    lines = ["# Self-check report", "", "| block | verdict | detail |", "|---|---|---|"]
    for c in sc["checks"]:
        d = c["detail"]
        if c["name"] == "evidence":
            detail = "%d/%d slide quotes re-sliced" % (d.get("passed", 0), d.get("checked", 0))
            if sc.get("profile")=="p6":
                missing=d.get("required_figures",{}).get("missing")
                if missing:
                    detail+="，未展示指定图表 "+"、".join(missing)
                omitted=d.get("paper_scope",{}).get("missing")
                if omitted:
                    labels={"sample":"样本数量","scope":"适用范围","primary_interval":"主要比较区间",
                            "unresolved_interval":"区间归属不明，请核对单位和比较对象"}
                    detail+="，待核对 "+"、".join(labels.get(k,k) for k in omitted)+"，见 paper_scope.json"
        elif sc.get("profile")=="p6" and c["name"]=="export" and d.get("pptx",{}).get("requested_template") is False:
            detail="缺少指定模板，已用内置画布生成待复核稿。"
        elif c["name"] == "structure":
            detail = "problems: %s" % (d.get("problems") or "none")
        elif c["name"] == "notes":
            detail = "slides echoing body: %s" % (d.get("echoing_slides") or "none")
        else:
            detail = str(d)[:120]
        lines.append("| %s | %s | %s |" % (c["name"], "PASS" if c["ok"] else "FAIL", detail))
    ok = not sc["would_block_release"]
    if ok and sc["failed"]:
        verdict = "PASS (non-blocking: %s)" % ", ".join(sc["failed"])
    else:
        verdict = "PASS" if ok else "BLOCKED"
    lines += ["", "**Verdict**: %s — %s" % (verdict, sc["summary"]), ""]
    return "\n".join(lines)

def _restore_scope(slide, materials, preserve_attribution=False):
    """An exact substring may exclude the source's negation or qualification."""
    _anchor(slide, materials)
    ev=slide["evidence"]
    if not ev.get("checked"):
        return
    quote=ev["quote"]
    text=next((b["text"] for _,b in mat_mod.all_blocks(materials)
               if b["locator"]==ev["locator"]), "")
    start=ev.get("char_start",text.find(quote))
    if start<0 or text[start:start+len(quote)]!=quote:
        return
    end=start+len(quote)
    boundary=r"(?<=[。！？])|(?<=[.!?])(?<!\bFig\.)(?<!\bEq\.)(?<!\bTab\.)"
    if preserve_attribution:
        boundary+=r"(?<!\bet\sal\.)"
    separators=[m.end() for m in re.finditer(boundary+r"\s+",text,re.I)]
    left=max([0]+[pos for pos in separators if pos<=start])
    right=min([len(text)]+[pos for pos in separators if pos>=end])
    omitted=text[left:start]+" "+text[end:right]
    lost_source = preserve_attribution and _cited_report(text[left:right]) and not _cited_report(quote)
    # A shortened extract may drop a retracted hypothesis or an explicit duration.
    lost_boundary = re.search(
        r"\b(?:unsupported|unconfirmed|rejected|refuted|unproven|temporary|temporarily|transient|"
        r"short[- ]term|long[- ]term|permanent|persistent)\b|缺乏依据|证据不足|被否定|"
        r"\b(?:simulated|simulations?|estimated|predicted|projected|modelled|modeled)\b|"
        r"模拟|仿真|估计|估算|预测|预估|暂时|一过性|短暂|短期|长期|永久|持久", omitted, re.I)
    if not lost_source and not lost_boundary and not re.search(r"\b(?:no|never|not|without|neither|only|except|may|might|unless|insufficient|unlikely|inconclusive|exploratory|unrelated|restricted|limited|among|excluding|subgroup|preliminary|potentially|uncertain|cannot)\b|n’t\b|n't\b|未|无|不|非|可能|仅|只在|限于|局限|亚组|初步|尚缺|无法|探索性",omitted,re.I):
        return
    restored=text[left:right].strip()
    if not restored or restored==quote:
        return
    slide["supplied_claim"]=slide.get("claim")
    slide["claim"]=restored
    slide["evidence"]={"locator":ev["locator"],"quote":restored}
    slide["notes"]=(slide.get("notes") or "")+("\nThe full sentence restores a missing qualification."
        if slide.get("english_notes") else "\n原引文缺少限定语，已回到完整原句。")
    slide["bullets"]=[]
    _anchor(slide,materials)


def _anchor(slide, materials):
    ev = slide.setdefault("evidence", {})
    quote = ev.get("quote") or ""
    if quote and not ev.get("locator"):
        found = ev_mod.find(quote, materials)
        if found and found["quote"] == quote:
            ev.update(found)
    check = ev_mod.verify(ev, materials) if quote else {"ok": False}
    if check["ok"] and "char_start" in check:
        ev.update(char_start=check["char_start"], char_end=check["char_end"])
        if not ev.get("figure"):
            ref = re.search(r"\b(?:Fig(?:ure)?\.?|Table)\s+\d+[a-z]?\b|[图表]\s*\d+[a-z]?", quote, re.I)
            if ref:
                ev["figure"] = ref.group()
    ev["checked"] = check["ok"]


def _technical_audience(audience):
    if re.search(r"non[- ]?technical|non[- ]?specialist|非技术|非专业", audience, re.I):
        return False
    return bool(re.search(r"specialist|technical|lab meeting|engineer|researcher|graduate student|专家|工程|技术|课题组|组会|研究生|同行", audience, re.I))


def _allocate_minutes(slides, budget, weights):
    elapsed = cumulative = 0
    for i, (slide, weight) in enumerate(zip(slides, weights), 1):
        cumulative += weight
        until = i + round((budget - len(slides)) * cumulative / sum(weights))
        slide.update(no=i, minutes=(until-elapsed)/100, start_min=elapsed/100, end_min=until/100)
        elapsed = until


_RESEARCH_QUESTION = re.compile(
    r"是否|能否|可否|有没有|能不能|研究问题(?:是|为)|[?？]$|"
    r"\b(?:investigat\w*|examin\w*|test\w*|ask\w*|assess\w*|determin\w*) (?:whether|if)\b",re.I)
_PROGRESS = re.compile(r"已(?:经)?完成|目前进度|已收集|(?:we )?(?:completed|finished) (?:the )?(?:pilot|recruitment|phase|collection)",re.I)


def _priority(sentence):
    """Rank within a narrative role, preserving source order for ties."""
    if re.search(r"示意图|概念图|schematic|conceptual diagram|earlier (?:studies|reports)|既往|前人|文献报告|previous (?:work|studies)|prior (?:work|research)", sentence, re.I):
        return 3
    if _RESEARCH_QUESTION.search(sentence):
        return 0
    if re.search(r"次要(?:结局|指标|终点)|探索性|secondary (?:outcome|endpoint)|exploratory", sentence, re.I):
        return 2
    if re.search(r"主要(?:结局|指标|终点)(?:为|是)|primary (?:outcome|endpoint) was (?:defined|measured)", sentence, re.I):
        return 2
    if re.search(r"主要(?:结果|结局|指标|终点)|primary (?:result|outcome|endpoint)|\bCI\b|置信区间|未见显著|无显著|no significant", sentence, re.I):
        return 0
    return 1


def _talk_role(sentence):
    if _priority(sentence) == 3 or _RESEARCH_QUESTION.search(sentence) or re.search(
            r"\b(?:earlier|prior|previous) (?:review|meta-analysis)\b",sentence,re.I):
        return "context"
    # A labelled numeric estimate may have no verb ("difference=...").
    # Do not promote a methods sentence that merely mentions a confidence interval.
    if (re.search(r"\bconfidence\s+interval\b",sentence,re.I) and
            re.search(r"(?:\bdifference\b|差值)\s*(?:(?:is|of|was)\s+|[:=＝：为是]\s*)?[+＋−－-]?(?:\.\d|\d)",sentence,re.I)
            and not re.search(r"\b(?:defined|planned|target|power calculation|will|would)\b",sentence,re.I)):
        return "result"
    for role, pattern in (
            ("method", r"\b(?:primary|secondary) (?:outcome|endpoint) (?:was|is|were|are) (?:defined|measured|assessed)\b"),
            ("result", r"\b(?:(?:primary|secondary) (?:results?|outcomes?|endpoints?)|exploratory (?:subgroup|analysis|results?))\b.{0,60}\b(?:showed|demonstrated|revealed|found|reported|was|were|increased|decreased)\b"),
            ("limit", r"未随机|不能推断|仅来自|不宜推广|无法推断|cannot infer|not randomi[sz]ed|single[- ]site"),
            ("result", r"(?:表|图)\s*\d+|主要结果(?:显示|表明|为|是)|组间.{0,10}差|置信区间|\bCI\b|(?:主要|次要)(?:结局|指标|终点).{0,30}\d"),
            ("method", r"随机分配|分配到|分为|分组|纳入|主要结局为|按班级|assigned|randomi[sz]ed|enrolled"),
            ("limit", r"limited|limitation|\bonly\b|uncertain|unknown|not (?:tested|evaluated)|no .{1,45} was tested|局限|仅(?:限|覆盖|适用|观察)|(?:尚未|未经|未)(?:验证|测试|评估)|尚不清楚"),
            ("decision", r"recommend|propos(?:e|al)|(?:may|will|should|could) (?:fund|approve|adopt|invest|expand|deploy)|建议|拟推广|决定|试点预算"),
            ("result", r"\bno (?:statistically )?(?:significant |detectable |measurable )?(?:difference|change|effect|improvement)\b|\bdid not (?:differ|change|improve)\b|(?:未见|未发现|未观察到|无)(?:统计学)?(?:显著|明显)?(?:差异|变化|改善)|差异(?:无统计学意义|不显著)"),
            ("result", r"\b(?:fell|rose|higher|lower|improved|reduced|decreased|increased|declined|dropped|outperformed)\b|from\s+\d.{0,24}\s+to\s+\d|降低|升高|下降|提高|缩短|[升降增减]至|(?:从|由)\s*[-+]?\d[^。！？]{0,28}(?:变为|变成|至|到)\s*[-+]?\d"),
            ("method", r"measured|sampled|calibrat|protocol|compared|测量|采样|校准|对照实验"),
            ("result", r"\b(?:figure|table)\s*\d|图\s*\d")):
        if re.search(pattern, sentence, re.I):
            return role
    return "context"


def _cited_report(text):
    """Only standalone attribution, never a trailing citation to an in-study finding."""
    if re.match(r"^\s*(?:本(?:研究|项目|文|次|组|团队)|我们|与|相比|相较|对比)", text):
        return False
    return bool(re.match(
        r"^\s*(?:(?:据|根据)?(?:相关|已有|以往|既有)?文献(?:记载|报道|显示|指出|表明|报告)|"
        r"[\u4e00-\u9fff]{1,5}等(?:人)?\s*(?:[（(]\d{4}[a-z]?[）)]|\[\d+(?:,\s*\d+)*\])?\s*(?:的研究|研究|主要结果|曾|报道|报告|发现|指出|认为|观察到|显示|表明)|"
        r"(?:according to\s+)?[\w'’\-]+\s+et\s+al\.(?:\s*\(\d{4}[a-z]?\)|\s*\[\d+\])?\s*(?:,|reported|showed|observed|found|demonstrated|concluded|estimated|recorded|noted|suggested))",
        text,re.I))


def _candidates(materials, include_heading_fallback=True, preserve_attribution=False):
    pool = []
    for _, block in mat_mod.all_blocks(materials):
        if block["kind"] == "heading":
            continue
        # A numbered source reference (e.g. "Fig. 2") belongs to its claim.
        boundary = r"(?<=[.!?])(?<!\bFig\.)(?<!\bFigs\.)(?<!\bEq\.)(?<!\bEqs\.)(?<!\bTab\.)\s+|(?<=[。！？])"
        if preserve_attribution:
            boundary = boundary.replace(r"\s+|",r"(?<!\bet\sal\.)\s+|")
        for sentence in re.split(boundary, block["text"], flags=re.I):
            sentence = sentence.strip()
            if sentence:
                pool.append({"claim": sentence, "evidence": {"quote": sentence,
                                                             "locator": block["locator"]}})
    if not pool and include_heading_fallback:
        for _, block in mat_mod.all_blocks(materials):
            pool.append({"claim": block["text"], "evidence": {"quote": block["text"],
                                                               "locator": block["locator"]}})
    return pool


def _brief_terms(text):
    words = set(re.findall(r"[a-z][a-z0-9-]{2,}", text.casefold()))
    words.difference_update({"the", "and", "for", "this", "that", "with", "from", "was", "are", "were"})
    for phrase in re.findall(r"[\u3400-\u9fff]+", text):
        words.update(phrase[i:i+2] for i in range(len(phrase)-1))
    return words


def _topic_overlap(a, b):
    common = _brief_terms(a) & _brief_terms(b)
    common -= set("results group groups method data observed were from both only study compared intervention between analysis trial this found showed primary outcome endpoint difference report reports figure table increased decreased measured higher lower patients participants 校准 分配 研究 主要 终点 结果 差异 指标 测量 分析 结局 组间 置信 区间 信区".split())
    common = {t for t in common if re.search(r"[一-鿿]",t) or len(t)>=4}
    if len(common) >= 2:
        return sorted(common)
    return []


def _discussion_link(row, chosen):
    """Cross-references require a shared subject. Unique roles alone are insufficient."""
    claim = row["evidence"]["quote"]
    candidates = []
    for s in chosen:
        ev = s["evidence"]
        if not ev.get("checked") or ev["locator"].split(":")[0] != row["evidence"]["locator"].split(":")[0]:
            continue
        target = ev["quote"]
        if bool(_EXPENSE.search(target)) != bool(_EXPENSE.search(claim)):
            continue
        terms = _topic_overlap(target, claim)
        if (re.search(r"是否|whether", claim, re.I) or
            (re.search(r"校准|calibrat",claim,re.I) and re.search(r"仪器|仪表|计量|计|meters?|sensors?",claim,re.I))) and s["narrative_role"] == "result":
            # A physical quantity can be named in the question but present only as a unit in the result.
            for measure, unit in [(r"\btemperature\b|温度",r"\d\s*(?:°[CF]\b|℃|摄氏度)"),
                                  (r"\bpower\b|功率",r"\d\s*(?:[mkM]?W\b|瓦)"),
                                  (r"\benergy\b|能耗",r"\d\s*(?:[kM]?Wh\b|千瓦时)"),
                                  (r"\b(?:time|duration)\b|时长|时间",r"\d\s*(?:min(?:utes?)?\b|seconds?\b|分钟|秒)")]:
                left,right = re.search(measure, claim, re.I),re.search(unit, target)
                if left and right and not _SIDE_RESULT.search(target):
                    terms += [left[0], right[0][1:].strip()]
        if terms:
            candidates.append((len(terms), s, terms))
    candidates.sort(key=lambda entry: -entry[0])
    if candidates and (len(candidates)==1 or candidates[0][0]>candidates[1][0]):
        _, related, terms = candidates[0]
        row.update(related_slide=related["no"], discussion_role=related["narrative_role"], shared_terms=terms)
    else:
        row["scope"] = row.get("scope") or "独立备答。缺少可唯一对应的主讲证据，引用时请回查原文。"


def _talk_budget(constraints, count):
    total = round(float(constraints.get("duration_min", count)) * 100)
    try:
        duration = float(constraints.get("qa_minutes", 0))
        if not math.isfinite(duration) or duration < 0:
            raise ValueError
        reserved = round(duration * 100)
    except (ValueError, TypeError, OverflowError) as exc:
        raise InputIssue("constraint_conflict", "问答时间须为有效的非负分钟数。") from exc
    if total - reserved < count:
        raise InputIssue("constraint_conflict", "预留问答后主讲时间不足以分配到每页。")
    return total, reserved, total - reserved


def _outline_bibliography(materials):
    """Enter only at a stand-alone bibliography marker. Reset per document."""
    excluded=set()
    for src in materials.get("sources",[]):
        refs=False
        for block in src.get("blocks",[]):
            label=block["text"].strip().strip("# ：:。.")
            if re.fullmatch(r"(?:\d+(?:\.\d+)*\.?\s*)?(?:references|bibliography|works cited|literature cited|参考文献|引用文献)",label,re.I):
                refs=True
            elif refs and re.match(r"^(?:appendix\b|supplement(?:ary)?\b|附录|补充材料)",label,re.I):
                refs=False
            if refs:
                excluded.add(block["locator"])
    return excluded


def _outline_spec(materials, constraints, authored=None, brief=""):
    if os.path.isfile(os.path.join(os.path.dirname(__file__), "..", "src", "briefing.py")):
        from src import briefing
        from src.pacing import estimate
    else:
        from package_src.p8.src import briefing
        from package_src.p8.src.pacing import estimate
    pilot=set()
    def prior(text):
        return bool(text in pilot or _cited_report(text) or briefing.PRIOR.search(text) or briefing.PRIOR_TRIAL.search(text) or _priority(text)==3)
    # Abstracts and conclusions often repeat a result. Reserve one slot per
    # distinct sentence and retain the first material locator for each.
    source_claims = {}
    excluded = _outline_bibliography(materials)
    furniture=briefing.background_blocks(materials)
    for candidate in _candidates(materials,include_heading_fallback=False,preserve_attribution=True):
        if candidate["evidence"]["locator"] in excluded | furniture or briefing.CAPTION_ONLY.fullmatch(candidate["claim"]):
            continue
        key = " ".join(candidate["claim"].split())
        source_claims.setdefault(key, candidate)
    if authored:
        for row in authored["slides"]+list(authored.get("qa_backup") or []):
            if row.get("notes"):
                row["authored_notes"]=row["notes"]
            if row.get("question"):
                row["authored_question"]=True
            _restore_scope(row,materials,preserve_attribution=True)
            if row["evidence"].get("locator") in excluded:
                raise InputIssue("constraint_conflict","主讲或备答引用了文末书目，请定位正文中讨论该文献的段落。")
            if row["evidence"].get("locator") in furniture:
                raise InputIssue("constraint_conflict","请用正文支持主张，检查是否误引了标题或页码。")
    pool = authored["slides"] if authored else list(source_claims.values())
    pilot=briefing.pilot_context(materials,list(source_claims.values()))
    if not pool:
        raise InputIssue("missing_input:claims", "提纲需要至少一条可引用的主张。")
    audience = constraints.get("audience", "一般学术听众")
    count = int(constraints.get("slide_count", min(4, len(pool))))
    total, reserved, budget = _talk_budget(constraints, count)
    if not isinstance(audience, str) or not audience.strip() or budget < count:
        raise InputIssue("constraint_conflict", "提纲需要有效的听众描述和足以分配给各页的时长。")
    specialist = _technical_audience(audience)
    order = ("method","result","limit","context","decision") if specialist else ("result","decision","limit","context","method")
    defense = bool(re.search(r"答辩|defen[cs]e|\bviva\b", audience, re.I))
    review = not defense and bool(re.search(r"评审|审稿|外审|review(?:er| panel| board)", audience, re.I))
    if defense:
        order = ("result", "contribution", "method", "limit", "context", "decision")
    elif review:
        order = ("result", "method", "limit", "conclusion", "context", "decision")

    lab = not (defense or review) and bool(re.search(r"组会|课题组|lab meeting",audience,re.I))
    if lab:
        order = ("method","result","progress","limit","context","decision")

    board = not (defense or review or lab) and bool(re.search(
        r"委员会|管理层|决策|校务|院务|committee|executive|decision.maker", audience, re.I))
    costs = re.compile(r"经费|预算|成本|工时|维护费|工作量|值班|投入|budget|costs?|workload|staff.hours", re.I)


    def narrative_role(text):
        if prior(text):
            return "context"
        if not (lab or board) and briefing.interpretation(text,_RESEARCH_QUESTION,_SIDE_RESULT):
            return "conclusion"
        if lab and briefing.FUTURE.search(text):
            return "decision"
        if board and briefing.SCHEDULE.search(text) and not re.search(r"建议|recommend",text,re.I):
            if briefing.GAP.search(text):
                return "resource_gap"
            if re.search(r"\d",text):
                return "resource"
        if (board and (costs.search(text) or briefing.MONEY.search(text)) and _priority(text)<3 and
                not _RESEARCH_QUESTION.search(text) and
                not re.search(r"建议|申请|拟投入|recommend|propose",text,re.I)):
            if re.search(r"未(?:知|评估|核算|测算|确定|提供)|不详|unknown|not (?:assessed|estimated|available)",text,re.I):
                return "resource_gap"
            if re.search(r"\d[\d,.]*\s*(?:万?元|小时|人日|工时|hours?|USD|CNY)|[$￥¥]\s*\d",text,re.I) and _talk_role(text)!="result":
                return "resource"
        if lab and (_PROGRESS.search(text) or re.match(r"^(?:本组|我们|团队)?完成了", text)) and not _RESEARCH_QUESTION.search(text):
            return "progress"
        if (lab or board) and briefing.DESIGN.search(text) and not _RESEARCH_QUESTION.search(text) and not re.search(r"主要结果|主要结局|primary outcome|primary result",text,re.I):
            return "method"
        if defense and _priority(text) < 3 and re.search(
                r"本文贡献|创新(?:点|之处)|首次提出|^(?:本研究|本文|我们)(?:提出|开发|设计)(?:了)?|our (?:main )?contribution|we (?:introduce|propose|developed) (?:a )?(?:new|novel)", text, re.I):
            return "contribution"
        return briefing.brief_role(_talk_role(text),text,prior,_RESEARCH_QUESTION)

    if board:
        order = ("result","limit","resource_gap","resource","decision","context","method")
    if not (board or lab or review):
        order += ("conclusion",)
    requested = _brief_terms(brief)
    ranked = pool if authored else sorted(pool, key=lambda s: (
        order.index(narrative_role(s["claim"])),
        -1 if review and narrative_role(s["claim"])=="method" and briefing.VALIDATION.search(s["claim"]) else 3 if prior(s["claim"]) else _priority(s["claim"]),
        -int(board and narrative_role(s["claim"])=="resource" and bool(briefing.MONEY.search(brief)) and bool(briefing.MONEY.search(s["claim"]))),
        -int(defense and narrative_role(s["claim"])=="method" and bool(briefing.VALIDATION.search(s["claim"]))),
        -len(requested & _brief_terms(s["claim"]))))
    if not authored and briefing.BACKUP_ONLY.search(brief):
        ranked=[s for s in ranked if not _SIDE_RESULT.search(s["claim"])]
    # Cover distinct roles before spending spare slides on another detail of the same kind.
    chosen = list(ranked[:count])
    if not authored:
        first = {}
        for s in ranked:
            first.setdefault(narrative_role(s["claim"]), s)
        leads=list(first.values())
        if briefing.split_requested(brief) and "result" in first:
            main=first["result"]
            secondary=next((s for s in ranked if narrative_role(s["claim"])=="result" and
                           _SIDE_RESULT.search(s["claim"]) and s!=main),None)
            if secondary and not _SIDE_RESULT.search(main["claim"]):
                leads.insert(leads.index(main)+1,secondary)
        chosen=(leads + [s for s in ranked if s not in leads])[:count]
        if specialist and "result" in first and first["result"] not in chosen:
            chosen[-1] = first["result"]
        sequence = (("context", "method", "result", "limit", "decision") if specialist else
                    ("result", "context", "method", "limit", "decision"))
        if defense:
            sequence = ("context", "contribution", "method", "result", "limit", "conclusion", "decision")
        elif review:
            # Selection priority differs from the order in which we present
            # evidence. State the question before explaining the design.
            sequence = ("result","context","method","limit","conclusion","decision")
        elif lab:
            sequence = ("context","method","progress","result","limit","decision")
        elif board:
            sequence = ("result","context","method","limit","resource","resource_gap","decision")
        else:
            sequence = sequence[:-1]+("conclusion","decision")
        chosen.sort(key=lambda s: sequence.index(narrative_role(s["claim"])))
        chosen=briefing.arrange(briefing.requested_order(brief),chosen,ranked,narrative_role,count,_SIDE_RESULT,prior)
    coverage={}
    if not authored:
        chosen,coverage=briefing.decision_pages(pool,chosen,brief,count,narrative_role,prior,_SIDE_RESULT,board,lab,pilot)
        chosen=briefing.prioritize(chosen,brief,narrative_role,board,defense)
        for needed in briefing.outline_requirements(brief,defense):
            matches=[r for r in chosen if narrative_role(r["claim"])==needed and not prior(r["claim"])
                     and not _SIDE_RESULT.search(r["claim"])]
            if matches:
                coverage.setdefault("locators",{}).setdefault(needed,matches[0]["evidence"]["locator"])
            else:
                pending=coverage.setdefault("unresolved",[])
                if needed not in pending:
                    pending.append(needed)
        if not chosen:
            raise InputIssue("missing_input:claims","没有可用于主讲的独立证据，补充分析仅进入备答。")
    prompts = {
        "conclusion": ("核对研究结论与证据范围", "原文支持哪些结论？"),
        "resource": ("核对材料列出的投入、周期和计量单位", "哪些投入随规模变化？"),
        "resource_gap": ("标出未核算的投入，不将缺失值当成零", "还缺哪项成本记录？"),
        "progress": ("说明已完成的工作，列出待核实的下一步", "哪些环节已完成，哪些还需要新的记录？"),
        "contribution": ("说明作者声称的创新，并区分提出方法和证明效果", "相对已有方法，新增了哪个环节，如何检验它的作用？"),
        "context": ("界定这项研究要回答的问题", "这项观察适用于什么场景？"),
        "method": ("说明比较的测量依据", "采样方式会怎样影响可比性？"),
        "decision": ("区分材料支持的下一步和仍待批准的事项", "作出决定前还需要哪些证据？"),
        "result": ("用原始数据支撑主要结论", "哪个数值或图表支持这项判断？"),
        "limit": ("交代结论的适用范围", "换一个场景还需要补充哪些证据？")}
    weights = []
    for s in chosen:
        role = "resource" if "pilot_payment" in s.get("cost_topics",[]) else narrative_role(s["claim"])
        s["narrative_role"] = role
        if constraints.get("template"):
            s["outline_template"]=True
        if board and not authored and any(narrative_role(c["claim"]).startswith("resource") for c in chosen):
            s["decision_brief"] = True
        why, question = prompts[role]
        if role == "result" and re.search(_CI_LABEL, s["claim"], re.I):
            why, question = (("解释主要结局的估计值与不确定性", "区间允许哪些效应，能排除有意义的差异吗？")
                             if specialist else ("判断主要结果能支持多强的结论", "现有结果足以支持推广吗？"))
        if role == "method" and re.search(r"分配|分组|assign|randomi[sz]", s["claim"], re.I):
            why, question = (("区分分配单位与观测单位", "分析是否考虑同一组内观测的相关性？")
                             if specialist else ("说明比较对象及其分组方式", "各组起点是否可比？"))
        if role == "limit" and not specialist:
            why, question = "指出推广时需要再核实的条件", "换到其他场景，哪些条件可能改变结论？"
        if review and role == "method" and not re.search(r"分配|分组|assign|randomi[sz]", s["claim"], re.I):
            why, question = "核对测量与比较条件", "测量条件是否可能影响比较？"
            if briefing.PAIR.search(s["claim"]):
                why, question = "说明配对单位和参照条件", "哪些观测彼此配对，与什么基准比较？"
        if role=="context" and _RESEARCH_QUESTION.search(s["claim"]):
            why,question="界定要检验的研究问题","用哪个指标和参照条件回答这个问题？"
        if role=="conclusion":
            why,question,_=briefing.conclusion_prompt(s["claim"])
        if (defense or review) and role == "result":
            why, question = "判断证据对结论的支持程度", "估计有多精确，还有哪些解释无法排除？"
        if not authored and (defense or review or specialist) and role not in ("resource","resource_gap"):
            s["discussion"] = question if role=="progress" else _discussion(s["claim"], role)
            if role == "method" and re.search(r"calibrat|校准", s["claim"], re.I):
                why,question="核对实际校准记录",briefing.calibration_question(s["claim"])
                s["discussion"]=question
            if role == "contribution" and re.search(r"estimator|估计量", s["claim"], re.I):
                question = "哪些采样条件下需要这种估计量，应与哪种方法比较？"
        if role=="decision" and not specialist:
            why, question = "区分建议与已有证据，明确待决定的事项", "已有证据能否支持这一步，实施还缺哪些条件？"
        if role=="result" and _SIDE_RESULT.search(s["claim"]):
            why,question="与主要结局分开解释补充分析","该分析涉及哪个子集，哪些结论不能外推？"
            s["discussion"]=question
        if prior(s["claim"]):
            why, question = "区分文献观察与本研究结果", "文献中的样本和条件与本研究有何差异？"
        if s.get("pilot_comparison"):
            why,question="区分早期试点与主要研究的比较条件","试点比较了哪些人群或时段，两项研究可以直接比较吗？"
            s["discussion"]=question
        elif role=="decision" and briefing.FUTURE.search(s["claim"]):
            why,question="交代后续计划和执行条件","下一步准备做什么，开始前还要复核什么？"
            s["discussion"]=question
        elif role=="resource" and "pilot_payment" in s.get("cost_topics",[]):
            why,question="交代试点实际支出及适用范围","试点实际支付了什么，能否代表正式预算？"
        elif role=="resource" and "schedule" in s.get("cost_topics",[]):
            why,question="说明预计实施周期与人力需求","预计需要多长时间，人员投入如何计算？"
        elif role=="resource" and "budget" in s.get("cost_topics",[]):
            why,question="交代预算覆盖的项目与期间","哪些是预算，哪些已经支付？"
        if not authored and not prior(s["claim"]) and not _SIDE_RESULT.search(s["claim"]):
            focused=briefing.audience_question(role,s["claim"],board,review)
            if focused:
                question=s["discussion"]=focused
                s["audience_prompt"]=True
                if board and role=="resource" and "schedule" in s.get("cost_topics",[]):
                    why="交代部署周期及估算依据"
        s.setdefault("why", why)
        s.setdefault("question", question)
        s["why"]=s["why"].rstrip().rstrip("。")
        if s.get("authored_question"):
            s["discussion"]=s["question"]
        s["notes"] = f"面向{audience}，本页要{s['why']}。预计提问：{s['question']}" + (
            "\n" + s["notes"] if s.get("notes") else "")
        highlight = ("contribution" if defense and any(narrative_role(r["claim"]) == "contribution" for r in chosen)
                     else "result" if review else "method" if specialist else "result")
        if board and not authored and role=="decision":
            s["notes"]+="\n这是待讨论的建议。材料中的观察结果不能代替审批或扩点后的效果验证。"
        weights.append(2 if role == highlight or (board and role.startswith("resource") and costs.search(brief)) else 1)
    if os.path.isfile(os.path.join(os.path.dirname(__file__), "..", "src", "pacing.py")):
        from src.pacing import plan, short_script, recheck_short
    else:
        from package_src.p8.src.pacing import plan, short_script, recheck_short
    try:
        pacing = plan(chosen, constraints, budget, weights)
    except ValueError as exc:
        raise InputIssue("constraint_conflict", str(exc)) from exc
    for s in chosen:
        _anchor(s, materials)
        if not authored:
            briefing.direct_primary(s,source_claims.values(),prior,_SIDE_RESULT,_anchor,materials,_citation)
    if review and not authored:
        briefing.review_bridges(chosen,prior,_SIDE_RESULT,_RESEARCH_QUESTION,_citation)
    main_quotes = {" ".join(s["evidence"]["quote"].split()) for s in chosen}
    main_quotes.update(" ".join(s["note_evidence"]["quote"].split()) for s in chosen if s.get("note_evidence"))
    reserve = (authored or {}).get("qa_backup") or [
        row for key, row in source_claims.items() if key not in main_quotes]
    if not reserve:
        reserve = [dict(chosen[-1], question="哪些进一步推论仍需要新材料？",
                        scope="该引文仅支持主讲中已经陈述的结论。")]
    backup = []
    for s in reserve:
        question = prompts[_talk_role(s["claim"])][1]
        if re.search(r"投入|批改|工时|成本|工作量|workload|staff time|cost", s["claim"], re.I):
            question = "实施需要额外投入多少时间或经费？"
        elif re.search(r"次要|探索性|secondary|exploratory", s["claim"], re.I):
            question = "次要结局或探索性分析报告了什么？"
        elif re.search(r"校准|calibrat", s["claim"], re.I):
            question = briefing.calibration_question(s["claim"])
        elif re.search(r"主要结局|主要指标|primary outcome", s["claim"], re.I):
            question = "研究如何定义主要结局？"
        elif _priority(s["claim"]) == 3:
            question = ("这幅图说明了什么，哪些效果仍需实测？" if re.search(
                r"示意图|概念图|schematic|conceptual diagram", s["claim"], re.I)
                        else "既往研究报告了什么？")
        elif _RESEARCH_QUESTION.search(s["claim"]) or re.search(r"whether",s["claim"],re.I):
            question = "研究要检验的问题是什么？"
        elif _PROGRESS.search(s["claim"]):
            question = "试点已经完成了哪些环节？"
        if re.search(r"剔除|排除(?:标准|条件|的|了)|被排除|excluded|excluded from",s["claim"],re.I):
            question="哪些记录未被纳入，依据是什么？"
        if re.search(r"(?:相同|同一|共用).{0,20}(?:条件|基线|设备|掩膜|仪器|时钟|模型)|same (?:mask|equipment|clock|baseline)|single clock",s["claim"],re.I):
            question="哪些条件在两种方法中保持一致？"
        if re.search(r"按(?:周|月|天|天数|批次)交替|随机分配|alternat(?:ing|ed)|assigned to",s["claim"],re.I):
            question="如何安排对照和测量？"
        if re.search(r"测量误差|measurement error",s["claim"],re.I):
            question="测量误差有多大？"
        question=briefing.backup_prompt(s["claim"],question)
        row = {"question": s.get("question") or question,
               "claim": s["claim"], "evidence": dict(s.get("evidence") or {}),
               **({"scope": s["scope"]} if s.get("scope") else {})}
        _anchor(row, materials)
        if _SIDE_RESULT.search(row["claim"]) and not row.get("scope"):
            row["scope"]="补充分析仅适用于引文所述条件，不能替代主要终点。"
            if re.search(r"未(?:做|进行)?校正|未调整|unadjusted|not adjusted",row["claim"],re.I):
                row["scope"]+="答问时说明原文中未作校正的限制。"
        if row["claim"] in pilot:
            row["scope"]="既往试点背景，不能据此推断正式研究的结果或预算。"
            row["question"]="早期试点记录了哪些情况，适用范围有何不同？"
        elif prior(row["claim"]):
            row["scope"]="既往文献，不能当作本研究结果。"
            row["question"]="相关文献报告了什么，适用条件有何不同？"
        # Link to the relevant discussion, without treating the backup as proof of that slide.
        if chosen and row["evidence"]["checked"] and not authored and not prior(row["claim"]):
            _discussion_link(row, chosen)
        if not authored and not prior(row["claim"]) and narrative_role(row["claim"])=="limit":
            for target in chosen:
                if (target["narrative_role"]=="result" and row["evidence"].get("checked") and
                    target["evidence"]["locator"].split(":")[0]==row["evidence"]["locator"].split(":")[0]):
                    target["notes"]+=f"\n同一来源另有限定条件，核实适用范围后再外推。备答 {len(backup)+1} · {row['claim']} {_citation(row['evidence'])}"
        if row.get("related_slide"):
            target=chosen[row["related_slide"]-1]
            target["notes"] += f"\n备答 {len(backup)+1} · {row['question']} {_citation(row['evidence'])}"
            if row["evidence"]["checked"] and (not target.get("backup_answer") or board or review) and len(row["evidence"]["quote"])<=200:
                answer = row["evidence"]["quote"]
                scope = ("探索性结果，不能替代主要结局。" if _SIDE_RESULT.search(answer) else
                         "既往文献，不能当作本研究结果。" if _priority(answer)==3 else
                         "此处是研究问题，不能当作实测结果。" if _RESEARCH_QUESTION.search(answer) else "")
                target.setdefault("backup_answer",dict(index=len(backup)+1, quote=answer,scope=scope,
                                                        locator=row["evidence"]["locator"]))
                target["notes"] += f"\n答问依据（主讲不计时） · {answer} {scope}"
        backup.append(row)
    if not authored:
        briefing.answer_routes(chosen,backup,board,review,_citation,prior,_SIDE_RESULT,_topic_overlap)
    goal=briefing.speaking_points(chosen,pacing,board=board,lab=lab,defense=defense,review=review,
                                  prior=prior,side=_SIDE_RESULT,citation=_citation,estimate=estimate)
    if not pacing["fits"]:
        short_script(chosen,[r for r in backup if not prior(r["claim"])],pacing,_talk_role,_RESEARCH_QUESTION,_citation)
    for current,following in zip(chosen,chosen[1:]):
        if not current.get("authored_notes"):
            current["notes"]+="\n转场：接下来"+following["why"].rstrip("。")+"。"
    if "short_rehearsal" in constraints:
        recheck_short(chosen,pacing,constraints["short_rehearsal"])
    return {"slides": chosen, "brief_coverage":coverage, "talk_goal":goal, "audience": audience, "duration_min": total / 100,
            "excluded_reference_blocks": sorted(excluded), "excluded_layout_blocks":sorted(furniture),
            "talk_minutes": budget / 100, "qa_minutes": reserved / 100,
            "qa_window": {"start_min": budget / 100, "end_min": total / 100} if reserved else None,
            "slide_budget": count, "qa_backup": backup, "pacing": pacing}


def _edited_specs(prs, case, materials, edits):
    constraints = case.get("constraints") or {}
    slides = []
    for i, slide in enumerate(prs.slides, 1):
        meta = case.get("slide_evidence", {}).get(str(slide.slide_id), {})
        texts = [frame.text for _, _, frame in pptxout.native_text_frames(slide.shapes) if frame.text.strip()]
        title = slide.shapes.title
        claim = title.text if title is not None else next(iter(texts), "")
        if not meta and title is not None and len(claim) <= 16 and not re.search(r"\d", claim):
            body = [text for text in texts if text != claim and len(text) > 5 and
                    (re.search(r"\d", text) or text.endswith(("。", ".", "！", "？")))]
            if body:
                claim = max(body, key=lambda line: len(re.findall(r"\d+(?:\.\d+)?", line)))
        if not claim.strip() or re.fullmatch(
                r"(?:研究(?:方法|结果|局限|问题|结论)|后续研究|Methods|Results|Limitations|Conclusion|Research question|Next steps)(?: \d+)?",
                claim.strip(), re.I):
            claim = next((text for text in texts if text != claim), claim)
        ev = dict(meta)
        for edit in edits:
            if (edit["op"] == "replace_figure" and edit["slide_id"] == slide.slide_id
                    and "replacement" in edit and edit.get("target") != "notes"):
                ev["figure"] = edit["replacement"]
        if not ev.get("quote"):
            original = claim
            for edit in reversed(edits):
                if edit.get("slide_id") == slide.slide_id and edit["op"] == "shorten" and edit.get("target") != "notes":
                    original = original.replace(edit["replacement"], edit["text"], 1)
            source = next((s for s in materials["sources"] if s["kind"] == "pptx"), None)
            block = next((b for b in source["blocks"] if b["slide_id"] == slide.slide_id), None) if source else None
            prefer = f"S1:p{block['page']}#" if block else None
            for text in [original, claim] + texts:
                found = ev_mod.find(text, materials, min_len=1, prefer=prefer) if text else None
                if found and found["quote"] == text and (not prefer or found["locator"].startswith(prefer)):
                    ev.update(found)
                    break
        notes = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
        s = {"no": i, "slide_id": slide.slide_id, "claim": claim, "evidence": ev,
             "notes": notes.text if notes is not None else "",
             "minutes": float(constraints.get("duration_min", 0)) / len(prs.slides)}
        _anchor(s, materials)
        slides.append(s)
    return slides


def _edited_page(slide, spec, canvas, profile, metrics):
    # Imported visual objects and untouched pages retain the author's geometry.
    title = slide.shapes.title
    if title is None or len(slide.shapes) != 2:
        return None
    body = next((s for s in slide.shapes if s.shape_id != title.shape_id), None)
    if body is None or not body.has_text_frame or not title.text or not body.text:
        return None
    measure = _result_number(body.text)
    best = None
    for fraction in (.45, .55, .35, .62):
        page = _Page(canvas, profile, metrics)
        middle = page.top + STEP * round((page.bottom - page.top) * fraction / STEP)
        title_slot = page.box(bottom=middle)
        body_slot = page.box(5, 7, top=middle + STEP) if measure else page.box(top=middle + STEP)
        page.text("title", title.text, title_slot, 120, True)
        page.text("body", body.text, body_slot, 100)
        if page.omissions:
            continue
        if measure:
            page.text("measure", measure, page.box(0, 5, top=middle + STEP), 160, True, page.accent)
        else:
            page.rect("rule", (MARGIN, middle, canvas["w"] - 2 * MARGIN, 2), page.accent)
        score = _ink_area(page)
        if best is None or score > best[0]:
            best = score, page
        if score >= .655:
            break
    if best is None:
        return None
    score, page = best
    page.locate((spec.get("evidence") or {}).get("locator"))
    for shape, name in ((title, "title_"), (body, "body_")):
        lines = [item for item in page.items if item["id"].startswith(name)]
        pptxout.position_text(shape, lines, shape is title)
    pptxout.add_page_items(slide, [item for item in page.items
                                  if not item["id"].startswith(("title_", "body_"))])
    pptxout.write_notes(slide, _speaker_notes(spec), spec)
    return {"layout": "number" if measure else "section", "items": page.items,
            "body_coverage": score}



def _native_scene(prs, engine, image_dir):
    """Text-position review pages. The original PPTX remains the visual authority."""
    pages = []
    for slide in prs.slides:
        items = []
        title = slide.shapes.title
        for shape in slide.shapes:
            picture = pptxout.preview_picture(shape, image_dir)
            if picture:
                items.append(picture)
                continue
            if not shape.has_text_frame or not shape.text.strip():
                continue
            if any(v is None for v in (shape.left, shape.top, shape.width, shape.height)):
                continue
            title_shape = title is not None and shape.shape_id == title.shape_id
            size = 28 if title_shape else 18
            x, y = shape.left.pt + 7, shape.top.pt + 4
            for p in shape.text_frame.paragraphs:
                runs = p.runs
                font = runs[0].font if runs else None
                pt = font.size.pt if font and font.size else size
                for line in engine.wrap(p.text, pt, max(1, shape.width.pt - 14)):
                    items.append(scene_mod._text_item(shape.name, x, y + pt, line, pt,
                                 weight="bold" if title_shape or (font and font.bold) else "regular"))
                    y += pt * 1.25
        pages.append({"items": items})
    return {"canvas": {"w": prs.slide_width.pt, "h": prs.slide_height.pt}, "slides": pages}















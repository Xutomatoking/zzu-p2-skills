"""P6. Associate the visible citation with the same paper, verify its saved artwork."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import os

import pymupdf as fitz
from PIL import Image, ImageChops, ImageStat
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from kernel import figures
from .paper_map import REF, ref


def notes_language(constraints, brief):
    lang = str(constraints.get("notes_language") or constraints.get("language") or "").casefold()
    if re.fullmatch(r"en(?:[-_].*)?|english|英文|英语", lang):
        return "en"
    if re.fullmatch(r"zh(?:[-_].*)?|chinese|中文|汉语", lang):
        return "zh"
    brief = lang + "\n" + brief
    for code, token in (("zh", "chinese|中文|汉语"), ("en", "english|英文|英语")):
        if re.search(rf"(?:{token})\s*(?:speaker\s*)?(?:notes|script|讲稿|备注)|"
                     rf"(?:notes|script|讲稿|备注)\s*(?:in|用|使用)\s*(?:{token})", brief, re.I):
            return code
    if re.search(r"中文(?:汇报|演示|报告)|\bin Chinese\b", brief, re.I):
        return "zh"
    if re.search(r"英文(?:汇报|演示|报告)|\bEnglish\b", brief, re.I):
        return "en"
    return None


def guidance(slide, role, following, cite):
    """English speaker cues. Facts beyond the claim must come from a verified excerpt."""
    text = slide.get("claim", "")
    cue, question = {
        "context": ("Name the comparison and what would count as a useful answer.",
                    "Which outcome addresses the question?"),
        "method": ("Explain how observations were obtained and which unit enters the analysis.",
                   "What would a replication have to keep constant?"),
        "result": ("Identify the reference group and read the units before describing the contrast.",
                   "How precise is the estimate?"),
        "limit": ("Connect the finding to the setting and time window actually observed.",
                  "Where would independent validation be needed?"),
        "decision": ("Separate the observed evidence from the proposed next step.",
                     "What further evidence would change the decision?"),
        "diagram": ("Trace the diagram in the order the authors describe.",
                    "Which elements represent measurements?"),
    }.get(role, ("Connect the evidence to the research question.", "What assumptions matter here?"))
    if role == "method" and re.search(r"\b(?:matched|pairs?|paired)\b", text, re.I):
        cue = "Explain how each pair was formed and which source of variation the pairing addresses."
        question = "Which differences could remain within a pair?"
    if re.search(r"\b(?:not (?:statistically )?significant|no (?:statistically )?significant|non[- ]?significant)\b", text, re.I):
        cue = "Read the estimate together with its uncertainty. A nonsignificant test alone cannot establish equivalence."
        question = "Which effects remain compatible with the data?"
    elif role == "result" and re.search(r"\bCI\b|confidence interval", text, re.I):
        cue = "Read both interval limits in the outcome units. Discuss the effects they allow."
        question = "Does the interval exclude a practically important effect?"
    if re.search(r"\bexploratory\b", text, re.I):
        cue += " Explain why this exploratory comparison cannot substitute for the primary analysis."
    if following and following != role:
        cue += {"method": " Next, describe the design.", "result": " Now turn to the measurements.",
                "limit": " Next, consider the limits of the evidence."}.get(following, "")
    detail = slide.get("note_evidence") or {}
    if detail.get("checked"):
        if re.search(r"\b(?:earlier|previous|prior) pilot\b", detail["quote"], re.I):
            cue += "\nThe pilot provides background only. " + cite(detail)
        else:
            cue += "\n" + cite(detail) + "  " + detail["quote"]
    return cue, question


def _refs(text):
    return {ref(m) for m in REF.finditer(text or "")}


def _base(key):
    return re.sub(r"(?<=\d)[a-z]$", "", key)


def _alias(text):
    """Use the original text everywhere except inside the English PDF lookup."""
    return REF.sub(lambda m: ("Table " if ref(m).startswith("table") else "Figure ") + m[3], text)


def _caption_lookup(text):
    """Match punctuation-free CJK titles, without treating narrative references as captions."""
    match=REF.match(text)
    if not match or match[0][0] not in "图表":
        return text
    alias=_alias(match[0])
    rest=text[match.end():]
    title=rest.strip()
    if (rest[:1].isspace() and 2<=len(title)<=100 and
            not re.search(r"[。！？；.!?;]$|^(?:(?:中|内)?(?:的|所示|可见|显示|列出|给出|表明|有)|展示|呈现|报告|比较|说明|描述|汇总|记录|反映|为)",title)):
        return alias+". "+title
    return alias+rest.replace("。",".",1)


def required_references(constraints, brief):
    """Limit free-text extraction to explicit display commands, never bare citations."""
    explicit = constraints.get("required_figures", [])
    if isinstance(explicit, str):
        explicit = [explicit]
    labels = [label for label in explicit if isinstance(label, str) and REF.fullmatch(label.strip())] \
             if isinstance(explicit, list) else []
    for line in re.split(r"[。！?？;\n；]|(?<!\bFig)\.(?=\s+|$)", brief, flags=re.I):
        if re.search(r"\b(?:no|not|without|optional|either|or|instead of|example)\b|无需|不用|不要|不必|不得|可选|例如|或者",line,re.I):
            continue
        command = re.search(r"\b(?:show|display|include|insert|embed|reproduce)\s+"
                            r"(?:(?:the|original|paper.s|source|full|actual)\s+)*"
                            r"|(?:展示|插入|放入|保留|呈现|附上|使用)\s*(?:原文|原始|论文|文中|中的|中|的)*\s*",line,re.I)
        if not command:
            continue
        tail = line[command.end():]
        while (m:=REF.match(tail)):
            labels.append(m[0])
            tail=re.sub(r"^\s*(?:(?:,|、|，|&|and\b|和|与|及)\s*)+", "", tail[m.end():], flags=re.I)
    return list(dict.fromkeys(ref(REF.fullmatch(label.strip())) for label in labels))


def reserve_references(pages, sents, requested, target, priority, role, prior):
    """Promote an exact original citation. Never assign a figure to unrelated prose."""
    for key in requested:
        if any(_refs(group[0]["text"])=={key} for group in pages):
            continue
        candidates = [row for row in sents if _refs(row["text"])=={key} and not prior(row["text"])]
        if not candidates or len({r["locator"].split(":")[0] for r in candidates})!=1:
            continue
        def score(row):
            text = " ".join(row["text"].split())
            caption = bool(re.match(r"^(?:Figure|Fig\.?|Table|图|表)\s*\d+[a-z]?\s*[.:：。]", text,re.I))
            return (priority(text)==3, priority(text), caption, role(text)!="result")
        candidate=min(candidates,key=score)
        selected=dict(candidate,story_role="diagram" if score(candidate)[2] else "result",paper_report=True)
        if len(pages)<target:
            pages.append([selected])
            continue
        open_slots=[i for i,group in enumerate(pages) if not _refs(group[0]["text"]).intersection(requested)]
        if not open_slots:
            continue
        roles=[group[0].get("story_role") or role(group[0]["text"]) for group in pages]
        def replaceable(i):
            text=pages[i][0]["text"]
            return (priority(text)>=2,roles.count(roles[i])>1,roles[i] in ("diagram","result"),
                    priority(text)>0, i)
        pages[max(open_slots,key=replaceable)]=[selected]


_INTERVAL = re.compile(r"\bCI\b|\bconfidence\s+intervals?\b|置信区间",re.I)
_OTHER_RESULT = re.compile(
    r"\b(?:secondary|exploratory|sensitivity|subgroup|subset|post[- ]hoc|pilot|other|another|replication)\b"
    r"|次要|探索|敏感性|亚组|子组|事后|先导|另一个|另一组",re.I)


def _comparison_units(text):
    # Figure identifiers and confidence levels do not carry measurement units.
    text=REF.sub("",re.sub(r"\d+(?:\.\d+)?\s*[%％]\s*(?=CI|confidence|置信区间)","",text,flags=re.I))
    return {re.sub(r"\s","",m[1]).casefold() for m in re.finditer(
        r"\d\s*(°\s*[CF]|℃|℉|[%％]|[a-zµμ]+(?:/[a-z]+)?\b|毫秒|秒|分钟|小时|毫克|克|千克|分|摄氏度)",text,re.I)
        if m[1].casefold() not in {"to","and","vs","versus","in","with","for","at","per","on","or"}}


def _interval_status(main, nxt, blocks):
    """Require continuous source text and a compatible comparison before linking estimates."""
    text=nxt["text"]
    if (_INTERVAL.search(main["text"]) or not _INTERVAL.search(text) or _OTHER_RESULT.search(text)
            or _refs(text) or len(re.findall(r"\d+(?:\.\d+)?",text))<3):
        return
    if not re.search(r"\b(?:difference|contrast|minus|change|effect|estimate)\b|差值|差异|之差|差为|效应",text,re.I):
        return
    if main["locator"].split(":")[0]!=nxt["locator"].split(":")[0]:
        return
    order={b["locator"]:i for i,b in enumerate(blocks)}
    i,j=order[main["locator"]],order[nxt["locator"]]
    if j not in (i,i+1):
        return
    if i==j:
        if not re.search(re.escape(main["text"])+r"\s*"+re.escape(text),blocks[i]["text"]):
            return
    elif not (blocks[i]["text"].rstrip().endswith(main["text"]) and blocks[j]["text"].lstrip().startswith(text)):
        return
    left,right=_comparison_units(main["text"]),_comparison_units(text)
    if left and right and left!=right:
        return "unit_conflict"
    if (not re.match(r"^(?:(?:the|this|a)\s+)?(?:(?:paired|mean|median|absolute|between[- ]group|estimated)\s+)*"
                     r"(?:difference|contrast|effect|estimate)\s*(?:was|is|of|=|:|[-+−\d])"
                     r"|^(?:两组|组间|配对|平均|均值|绝对|估计)*(?:差值|差异|之差|差|效应量)(?:为|是|[:：=])",text,re.I)
            or re.search(r"\b(?:cohort|arm|subset|population|patients|participants|among|restricted to)\b|受试者|患者|人群",text,re.I)
            or len(left)!=1 or len(right)!=1):
        return "unclear_comparison"
    return "linked"


def refine_sections(pages, sents, materials, prior, interval_only=False):
    """Use space occupied by duplicate captions for methods and scope in short reports."""
    sources=materials.get("sources",[])
    if len(sources)!=1 or sources[0].get("kind")!="pdf" or len(pages)<3:
        return
    sections={}
    part=""
    for b in sources[0]["blocks"]:
        heading=re.sub(r"^\d+(?:\.\d+)*\.?\s+", "", b["text"].strip()).strip(" :：").casefold()
        for key,labels in (("abstract",("abstract","摘要")),("method",("method","methods","方法","研究方法")),
                           ("result",("results","results and discussion","结果","研究结果")),
                           ("limit",("limitations","limitation","局限","局限性","研究局限")),
                           ("conclusion",("conclusion","conclusions","结论","讨论与结论")),
                           ("other",("discussion","references","讨论","参考文献"))):
            if heading in labels:
                part=key
                break
        sections[b["locator"]]=part
    if "result" not in sections.values():
        return
    def section(row):
        return sections.get(row["locator"])
    def caption(row):
        return figures.CAPTION.match(_caption_lookup(row["text"])) or re.fullmatch(
            r"(?:the )?(?:(?:digital |original )?(?:image|artwork|file) for )?(?:fig(?:ure)?\.?|table) \d+[a-z]? "
            r"(?:(?:is )?(?:provided|supplied|available|included)|accompanies (?:this|the) (?:paper|article)) "
            r"(?:(?:as|in) a separate file|separately)\.", " ".join(row["text"].split()),re.I)
    def external(row):
        return prior(row["text"]) or re.search(
            r"\b(?:previous|earlier|prior|historical|planned|target(?:ed)? sample)\b|先前|既往|前人|计划|预计",row["text"],re.I)
    def matches(part):
        return [r for r in sents if section(r)==part and re.search(r"[.!?。！？]$",r["text"])
                and not _refs(r["text"]) and not external(r)]
    def visible(row):
        return any(r["text"]==row["text"] for group in pages for r in group)
    src_order={(r["text"],r["locator"]):i for i,r in enumerate(sents)}
    methods=matches("method")
    samples=[r for r in methods if (re.search(r"(?<![.\d])\d+(?![.\d%％])",r["text"]) and re.search(
        r"\b(?:observed|sampled|recruited|assigned|matched|included|enrolled|randomi[sz]ed|participants|sites|per arm)\b"
        r"|[0-9]\s*(?:名|例|次|人|个|组|份)|纳入|分配",r["text"],re.I)) or (
        re.search(r"[一二两三四五六七八九十百千万零〇]+\s*(?:份|名|例|人|对|个|株|只)",r["text"]) and
        re.search(r"样本|纳入|分配|随机分|每组|受试者|参与者",r["text"]))]
    main=next((g[0] for g in pages if section(g[0])=="result" and not external(g[0]) and not caption(g[0])
               and not _OTHER_RESULT.search(g[0]["text"]) and
               re.search(r"\bprimary\b|主要(?:结果|终点|结局|指标)",g[0]["text"],re.I)),None)
    interval=[]
    unresolved=[]
    if main:
        n=src_order.get((main["text"],main["locator"]))
        if n is not None and n+1<len(sents):
            nxt=sents[n+1]
            if section(nxt)=="result" and not external(nxt):
                status=_interval_status(main,nxt,sources[0]["blocks"])
                if status:
                    # Keep the interval independently citable, even in a merged paragraph.
                    for group in pages:
                        if group[0] is main:
                            group[1:]=[r for r in group[1:] if r!=nxt]
                if status=="linked":
                    interval.append(nxt)
                elif status and not any(g[0]["text"]==nxt["text"] for g in pages):
                    unresolved.append(dict(locator=nxt["locator"],quote=nxt["text"],reason=status,
                                           anchor=main["locator"]))
    if not (interval or unresolved) and (interval_only or not {"method","limit"}<=set(sections.values())):
        return
    # Replace only a caption whose own identifier is already cited by a
    # substantive claim. A distinct panel, an uncited chart or a table stays.
    cited={key for g in pages if not caption(g[0]) for key in _refs(g[0]["text"])}
    redundant=[i for i,g in enumerate(pages) if len(g)==1 and caption(g[0])
               and _refs(g[0]["text"]) and _refs(g[0]["text"])<=cited]
    limits=matches("limit")
    missing=[(r,"result") for r in interval if not visible(r)]
    if limits and not any(visible(row) for row in limits):
        missing.append((limits[0],"limit"))
    if samples and not any(visible(row) for row in samples):
        missing.append((samples[0],"method"))
    # A figure already displayed with its finding needs no separate title page.
    # Restore an omitted numerical comparison from Results verbatim, retaining
    # its own attribution. Never infer a reading from the graphic or its number.
    if redundant:
        used={key for group in pages for row in group for key in _refs(row["text"])}
        for row in sents:
            if (section(row)!="result" or visible(row) or caption(row) or external(row)
                    or _INTERVAL.search(row["text"])):
                continue
            refs=_refs(row["text"])
            if len(refs)>1 or any(key in used or key!=_base(key) for key in refs):
                continue
            body=" ".join(REF.sub("",row["text"]).split())
            if (len(re.findall(r"(?<![\w.])\d+(?:\.\d+)?",body))<2 or
                    re.search(r"\b(?:would|could|will|projected|predicted|expected|hypothesized|pilot)\b|预测|假设|先导",body,re.I)):
                continue
            if re.search(r"\b(?:rose|fell|increased|decreased|declined|dropped|versus)\b|"
                         r"\bfrom\s+\d.{0,30}\bto\s+\d|升至|降至|增至|下降|升高|上升|降低",body,re.I):
                missing.append((row,"result"))
                used.update(refs)
    for row in methods:
        if not visible(row) and row not in samples:
            missing.append((row,"method"))
    for row in matches("result"):
        if (not visible(row) and (row,"result") not in missing and not _INTERVAL.search(row["text"]) and not _OTHER_RESULT.search(row["text"])
                and re.search(r"\bversus\b|差异",row["text"],re.I)):
            missing.append((row,"result"))
    for slot,(row,role) in zip(redundant,missing):
        pages[slot]=[dict(row,story_role=role,paper_report=True)]
    if redundant and missing:
        pages.sort(key=lambda g:src_order.get((g[0]["text"],g[0]["locator"]),len(sents)))
    selected=[g[0] for g in pages]
    for row in selected:
        part=section(row)
        if part in ("method","result","limit") and not caption(row) and not external(row):
            row["story_role"]=part
            row["paper_report"]=True
    def attach(target, rows, label):
        if target and not target.get("speaker_detail"):
            detail=next((r for r in rows if not visible(r)),None)
            if detail:
                target.update(speaker_detail=detail, detail_label=label)
    method=next((r for r in selected if section(r)=="method"),None)
    attach(method,samples,"样本与分组")
    indicators=[r for r in methods if re.search(r"主指标|主要终点|百分位|primary metric|percentile",r["text"],re.I)]
    attach(method,indicators,"指标定义")
    attach(main,interval,"主要比较与置信区间")
    attach(main,limits,"适用范围")
    if main:
        # Keep scope notes tied to the same source, and only use a nearby
        # numeric comparison if its subject overlaps the primary finding.
        n=src_order.get((main["text"],main["locator"]))
        if n is not None and n+1<len(sents):
            nxt=sents[n+1]
            if (section(nxt)=="result" and not external(nxt) and not _refs(nxt["text"])
                and _terms(main["text"]) & _terms(nxt["text"]) and
                re.search(r"\d.*(?:versus|vs\.?|相比|对照).*?\d",nxt["text"],re.I) and
                not _OTHER_RESULT.search(nxt["text"]) and not _INTERVAL.search(nxt["text"])):
                attach(main,[nxt],"原文数值对照")
        if any(k.startswith("table") for k in _refs(main["text"])):
            qualifiers=[r for r in matches("result") if re.search(
                r"(?:secondary|次要).*(?:exploratory|unadjusted|探索性|未校正)",r["text"],re.I)]
            if len(qualifiers)==1:
                attach(main,qualifiers,"次要结局限定")
    pilot=[r for r in sents if section(r)=="abstract" and re.search(
        r"\b(?:earlier|previous|prior) pilot\b|(?:早期|既往)先导研究",r["text"],re.I)]
    intro=next((r for r in selected if section(r)=="abstract" and not external(r)),None)
    if intro and re.search(r"\bwhether\b|是否|能否|[?？]",intro["text"],re.I):
        intro.update(story_role="context",paper_report=True)
    attach(intro,pilot,"先导研究归属")
    exploratory=[r for r in sents if section(r)=="abstract" and not external(r)
                 and re.search(r"\bexploratory\b|探索性",r["text"],re.I)
                 and re.search(r"\bprimary\b|主要",r["text"],re.I) and not re.search(r"\d",r["text"])]
    attach(intro,exploratory,"探索性分析与主要比较")
    # On a short talk the primary page's notes may be occupied by the interval.
    # Reserve the boundary on another cited page if no slide yet states it.
    if interval and limits and not any(visible(r) for r in limits) and not any(
            r.get("speaker_detail") in limits for r in selected):
        fallback=next((r for r in reversed(selected) if not r.get("speaker_detail")
                       and not external(r) and not caption(r)),None)
        attach(fallback,limits,"适用范围")
    targets={key:[dict(locator=r["locator"],quote=r["text"]) for r in rows]
             for key,rows in (("sample",samples),("scope",limits),("primary_interval",interval)) if rows}
    # A separate conclusion can rule out extrapolation even when a location
    # or study population limit has already been covered. Keep each restriction.
    caveats=[r for r in matches("conclusion")+limits if re.search(
        r"(?:尚不|不能|不可|不足以|未能|无法)(?:据此|直接|简单|由此|进一步|以此)?(?:估算|推算|外推|推断|推广|证明|确定|推论|预测)"
        r"|(?:cannot|can not|does not|insufficient to|should not) (?:be )?(?:infer|estimat|generaliz|generalis|predict|establish|extrapolat|demonstrat)",
        " ".join(r["text"].split()),re.I)]
    for idx,row in enumerate(caveats,1):
        targets["conclusion_scope_"+str(idx)]=[dict(locator=row["locator"],quote=row["text"])]
        if visible(row) or any(r.get("speaker_detail")==row for r in selected):
            continue
        candidates=[r for r in reversed(selected) if not r.get("speaker_detail") and
                    section(r) in ("result","limit","conclusion") and not external(r) and not caption(r)]
        if re.search(r"equivalen|等效", row["text"], re.I):
            candidates.sort(key=lambda r:not bool(re.search(
                r"significant|\bCI\b|显著|统计学意义|置信区间",r["text"],re.I)))
        dest=next(iter(candidates),None)
        attach(dest,[row],"论文结论的外推限制")
    if unresolved:
        targets["unresolved_interval"]=unresolved
    return targets


def contrast_limit(slide, targets, materials):
    """Promote only a uniquely sourced equivalence caveat for the linked primary contrast."""
    from kernel.evidence import verify
    if (slide.get("story_role") != "result" or not slide.get("paper_report")
            or slide.get("figure_issue") or slide.get("bullets") or not slide.get("discussion")):
        return
    main, detail = slide.get("evidence") or {}, slide.get("note_evidence") or {}
    if not all(r.get("checked") and verify(r, materials)["ok"] for r in (main, detail)):
        return
    text, limit = main["quote"], detail["quote"]
    if (main["locator"].split(":")[0] != detail["locator"].split(":")[0]
            or bool(re.search("[一-鿿]", text)) != bool(re.search("[一-鿿]", limit))
            or _OTHER_RESULT.search(text+" "+limit) or _refs(limit) or re.search(r"\d", limit)
            or not re.search(r"\b(?:not (?:statistically )?significant|no (?:statistically )?significant|non[- ]?significant)\b|不显著|无显著|无统计学意义|未达显著", text, re.I)):
        return
    linked = targets.get("primary_interval", [])
    caveats = [r for key, rows in targets.items() if key.startswith("conclusion_scope_")
               for r in rows if re.search(r"\bequivalen(?:ce|t)\b|等效", r["quote"], re.I)]
    for records, ev in ((linked, main), (caveats, detail)):
        if len(records) != 1 or any(records[0][k] != ev[k] for k in ("locator", "quote")):
            return
    # The comparison directly preceding the interval carries the arm names.
    # Do not promote a qualifier about a different outcome or population.
    blocks = materials["sources"][0]["blocks"]
    pos = next(i for i, b in enumerate(blocks) if b["locator"] == main["locator"])
    context = blocks[pos]["text"].split(text, 1)[0].strip()
    if not context and pos:
        context = blocks[pos-1]["text"]
    if re.search(r"\b(?:among|subpopulation|subgroups?|secondary|other|instead|previous)\b|亚组|其他|另一|既往|仅在", limit, re.I):
        return
    subject = re.search(r"\bequivalence\s+(?:of|between|for|in)\s+(.+)", limit, re.I)
    if subject:
        terms = _terms(subject[1]) - {"two","both","groups","arms","types","conditions","methods","strategies"}
        if terms and not terms.intersection(_terms(context)):
            return
    if "等效" in limit:
        subject = re.search(r"(?:证明|确定|推断|说明)(.+?)等效", limit)
        if subject and not re.fullmatch(r"(?:两(?:种|个)?|这两种)(?:组|方案|方法|条件|策略|处理)(?:之间)?(?:是|为)?", subject[1]):
            if not _terms(subject[1]).intersection(_terms(context)):
                return
    return limit


def scope_report(expected, slides):
    """The source sentence must survive formatting on screen or in the speaker notes."""
    pages={}
    for kind, rows in expected.items():
        pages[kind]=[]
        if kind=="unresolved_interval":
            continue
        for i,slide in enumerate(slides,1):
            visible=_compact(" ".join(it.get("s","") for it in slide["items"] if it["t"]=="text"))
            notes=_compact(slide.get("notes",""))
            for source in rows:
                text=_compact(source["quote"])
                if text in visible or text in notes:
                    pages[kind].append(dict(source,slide=i,location="screen" if text in visible else "notes"))
    missing={key:rows for key,rows in expected.items() if not pages[key]}
    return dict(matches=pages,missing=missing,ok=not missing)


def coverage(slides, requested):
    shown = {}
    for idx, slide in enumerate(slides,1):
        figure=slide.get("figure") or {}
        if not figure:
            continue
        keys=_refs(figure.get("reference"))
        evidence=slide.get("evidence") or {}
        # An explicitly labelled panel may be retained inside its complete figure.
        panels={key for key in _refs(evidence.get("quote")) if _base(key) in keys
                and re.search(r"[(（]\s*"+key[-1]+r"\s*[)）]",figure.get("caption",""),re.I)}
        for key in sorted(keys | panels):
            shown.setdefault(key,[]).append(idx)
    missing = [key for key in requested if key not in shown]
    return dict(requested=requested, display_pages=shown, missing=missing, ok=not missing)


def _reject(slide, reason):
    slide.pop("figure", None)
    slide["figure_issue"] = reason
    slide["notes"] = (slide.get("notes") or "") + (
        "\nCheck the conflicting reference against the original panel and caption."
        if slide.get("english_notes") else "\n引文、图号或分图不一致，保留原句，请核对论文原图。")


def compatible(slide):
    ev = slide.get("evidence") or {}
    stated = _refs(ev.get("quote")) | _refs(slide.get("claim"))
    requested = _refs(str(ev.get("figure") or ""))
    if requested and stated and not requested.issubset(stated):
        _reject(slide, "citation_reference_conflict")
        return False
    return True


def _stacked_figure(page, blocks, target):
    """Pair simple, one-column raster figures with consistently placed captions."""
    caps = [b for b in blocks if b["page"] == target["page"] and figures.CAPTION.match(b["text"])]
    if len(caps) < 2 or any(not re.match(r"^Fig", b["text"], re.I) for b in caps):
        return None
    images = [fitz.Rect(info["bbox"]) for info in page.get_image_info()]
    if len(images) != len(caps) or page.get_drawings():
        return None
    images.sort(key=lambda r: r.y0)
    caps.sort(key=lambda b: b["bbox"][1])
    # Require alternating image and caption bands. A closer caption from
    # the neighbouring pair cannot then steal a second image.
    direction = None
    previous_end = page.rect.y0
    selected = None
    words = page.get_text("words")
    for image, block in zip(images, caps):
        cap = fitz.Rect(block["bbox"])
        if image.width < 24 or image.height < 16 or not page.rect.contains(image):
            return None
        if min(image.x1, cap.x1) - max(image.x0, cap.x0) < .4 * min(image.width, cap.width):
            return None
        if image.y1 <= cap.y0:
            above, gap = True, cap.y0 - image.y1
        elif cap.y1 <= image.y0:
            above, gap = False, image.y0 - cap.y1
        else:
            return None
        if gap > 80 or (direction is not None and direction != above):
            return None
        band = image | cap
        if band.y0 < previous_end:
            return None
        # Avoid cropping away typeset axes, legends, or panel labels.
        if any(band.intersects(fitz.Rect(w[:4])) and not cap.intersects(fitz.Rect(w[:4])) for w in words):
            return None
        direction, previous_end = above, band.y1
        if block["locator"] == target["locator"]:
            selected = image
    return selected



class SourceFigures(figures.PaperFigures):
    def for_slide(self, slide):
        ev = slide.get("evidence") or {}
        anchored = self.blocks.get(ev.get("locator"))
        if not anchored or not ev.get("checked"):
            return None
        src, block = anchored
        label = str(ev.get("figure") or "")
        visible = " ".join([ev.get("quote") or "", *slide.get("bullets", [])])
        keys = _refs(label) | _refs(visible)
        if src.get("kind") != "pdf":
            return super().for_slide(slide)
        if len({_base(k) for k in keys}) > 1:
            _reject(slide, "multiple_references_on_one_slide")
            return None
        if not keys:
            # A reference in an unrelated sentence of this paragraph cannot
            # identify art for the current assertion. Keep the independent
            # four-value match only for a standalone, matching observation.
            if _refs(block["text"]) or figures.VALUE.findall(visible) != figures.VALUE.findall(block["text"]):
                return None
        alias = _alias(label or visible)
        if not figures.REFERENCE.search(label) and REF.search(alias):
            # Only provide a lookup alias. Do not edit quote, citation or locator.
            proxy = dict(slide, evidence=dict(ev, figure=alias))
            figure = super().for_slide(proxy)
            for k in ("figure", "figure_issue", "evidence_issues"):
                if k in proxy:
                    slide[k] = proxy[k]
        else:
            figure = super().for_slide(slide)
        if not figure:
            return None
        cap = REF.match(figure["caption"])
        if not cap or (keys and _base(ref(cap)) not in {_base(k) for k in keys}):
            _reject(slide, "caption_reference_conflict")
            return None
        for key in keys:
            if key != _base(key) and key != ref(cap):
                panel = r"[(（]\s*" + key[-1] + r"\s*[)）]"
                if not re.search(panel, figure["caption"], re.I):
                    _reject(slide, "panel_not_in_caption")
                    return None
        return figure

    def extract(self, src, key):
        # Match e.g. 图 2： and 表 3. without rewriting the citable block.
        aliases = [dict(b, text=_caption_lookup(b["text"])) for b in src["blocks"]]
        figure = super().extract(dict(src, blocks=aliases), key)
        # Nearest-caption assignment can merge neighbours in a stack.
        # Recover only when the entire page proves a one-to-one pairing.
        if key[0] == "fig":
            matches = [b for b in aliases if (m := figures.CAPTION.match(b["text"]))
                       and figures._key(m) == key]
            if len(matches) == 1:
                block = matches[0]
                peers = [b for b in aliases if b["page"] == block["page"] and figures.CAPTION.match(b["text"])]
                if len(peers) > 1:
                    with fitz.open(self.input/src["path"]) as doc:
                        page = doc[block["page"] - 1]
                        clip = _stacked_figure(page, peers, block)
                        if clip is not None:
                            pix = page.get_pixmap(clip=clip, dpi=figures.DPI, alpha=False)
                            folder = self.folder/src["source_id"] if self.multiple else self.folder
                            folder.mkdir(parents=True, exist_ok=True)
                            path = folder/("".join(key) + ".png")
                            pix.save(path)
                            return dict(src=str(path.resolve()), path=os.path.relpath(path, self.out).replace(os.sep, "/"),
                                        source=src["path"], page=block["page"], caption=self.blocks[block["locator"]][1]["text"],
                                        locator=block["locator"], clip=list(clip), dpi=figures.DPI,
                                        source_images=figures.source_images(page, clip), width=pix.width, height=pix.height,
                                        assignment="ordered_caption_pairs")
                    if figure and fitz.Rect(figure["clip"]).intersects(fitz.Rect(block["bbox"])):
                        return None
        if figure:
            figure["caption"] = self.blocks[figure["locator"]][1]["text"]
            if key[0]=="table" and not figure["source_images"]:
                # Some PDF readers return the text bounds of a sparse grid,
                # clipping the outer rules. Expand only to a complete, unique grid.
                with fitz.open(self.input/src["path"]) as doc:
                    page=doc[figure["page"]-1]
                    frame=_grid_frame(page,fitz.Rect(figure["clip"]))
                    if frame:
                        pix=page.get_pixmap(clip=frame,dpi=figure["dpi"],alpha=False)
                        pix.save(figure["src"])
                        figure.update(table_text_bbox=figure["clip"],clip=list(frame),width=pix.width,height=pix.height)
        return figure


def _grid_frame(page,clip):
    boxes=[r for r in page.cluster_drawings() if r.contains(clip) and r!=clip and
           r.get_area()<5*clip.get_area() and page.rect.contains(r)]
    if len(boxes)!=1:
        return
    box=boxes[0]
    if any(not clip.contains(fitz.Point((w[0]+w[2])/2,(w[1]+w[3])/2))
           for w in page.get_text("words",clip=box)):
        return
    if any(box.intersects(fitz.Rect(im["bbox"])) for im in page.get_image_info()):
        return
    xs,ys=set(),set()
    cells=set()
    stroke=0
    for path in page.get_drawings():
        for cmd in path["items"]:
            if cmd[0]=="re" and "s" in path["type"] and box.contains(cmd[1]):
                cells.add(tuple(cmd[1]))
                stroke=max(stroke,path.get("width") or 0)
            if cmd[0]!="l":
                continue
            p,q=cmd[1:3]
            if not (box.x0<=p.x<=box.x1 and box.y0<=p.y<=box.y1):
                continue
            if p.x==q.x and sorted([p.y,q.y])==[box.y0,box.y1]:
                xs.add(p.x)
            if p.y==q.y and sorted([p.x,q.x])==[box.x0,box.x1]:
                ys.add(p.y)
    if len(xs)>=3 and len(ys)>=3 and {box.x0,box.x1}<=xs and {box.y0,box.y1}<=ys:
        return box
    # Some generators stroke each individual cell instead of drawing long rules.
    # Match every tile and the whole border before expanding the crop.
    xs=sorted({x for cell in cells for x in cell[::2]})
    ys=sorted({y for cell in cells for y in cell[1::2]})
    if (len(xs)>=3 and len(ys)>=3 and len(cells)==(len(xs)-1)*(len(ys)-1)
            and (xs[0],ys[0],xs[-1],ys[-1])==tuple(box)
            and all((a,c,b,d) in cells for a,b in zip(xs,xs[1:]) for c,d in zip(ys,ys[1:]))):
        pad=min(stroke/2,2)
        return (box+(-pad,-pad,pad,pad)) & page.rect


def _terms(text):
    words = re.findall(r"[a-z]{3,}|[一-鿿]{2,}", text.lower())
    skip = {"the", "and", "was", "were", "per", "for", "from", "table", "outcome", "endpoint",
            "study", "group", "control", "analysis", "primary", "trial", "result", "after"}
    return {w for w in words if w not in skip and w.isascii()} | {
        w[i:i+2] for w in words if not w.isascii() for i in range(len(w)-1)}


def _compact(s):
    return "".join(s.split())


def _table(page, clip, claim):
    """Read each rectangle from the text layer, avoiding tab.extract's decimal splitting."""
    matches = [t for t in page.find_tables().tables
               if max(abs(x-y) for x,y in zip(t.bbox, clip)) < 1]
    if len(matches) != 1:
        return None
    table = matches[0]
    if not (2 <= table.row_count <= 30 and 2 <= table.col_count <= 8):
        return None
    words = page.get_text("words", clip=fitz.Rect(clip))
    rows = []
    for row_index, row in enumerate(table.rows, 1):
        cells = []
        if len(row.cells) != table.col_count or any(c is None for c in row.cells):
            return None
        for col, box in enumerate(row.cells, 1):
            bounds = fitz.Rect(box)
            text = page.get_textbox(bounds).strip()
            tokens = [w for w in words if bounds.contains(fitz.Point((w[0]+w[2])/2, (w[1]+w[3])/2))]
            # Missing minus signs, merged cells or interleaved columns are unsafe.
            if not text or _compact(text) != _compact("".join(w[4] for w in tokens)):
                return None
            cells.append(dict(row=row_index, col=col, bbox=list(bounds), text=text))
        rows.append(cells)
    keys = _terms(claim)
    hits = [(len(keys & _terms(r[0]["text"])), n) for n,r in enumerate(rows[1:], 2)]
    scores = sorted(hits, reverse=True)
    selected = None
    if len(hits) == 1 or scores[0][0] > scores[1][0]:
        selected = scores[0][1]
    return dict(rows=rows, selected_row=selected, selected_by="only_row" if len(hits)==1
                else "label_overlap" if selected else "ambiguous_labels",
                evidence_type="pdf_cell_text", bbox=list(clip))


def bind(slide, figure, paper):
    """Persist the numeric provenance only when a complete ruled grid is recoverable."""
    if not figure or figure.get("mapped") or "clip" not in figure:
        return figure
    cap = REF.match(figure["caption"])
    if not cap:
        return figure
    data = dict(figure, reference=cap[0], sha256=sha256(Path(figure["src"]).read_bytes()).hexdigest())
    src, block = paper.blocks[data["locator"]]
    data.update(source_sha256=src.get("sha256"), caption_box=block["bbox"])
    en = slide.get("english_notes")
    notes = [f'{cap[0]} · {data["source"]}, p. {data["page"]} · {data["locator"]}' if en else
             f'原件 {data["source"]} 第 {data["page"]} 页，{cap[0]}，图表定位 {data["locator"]}。']
    if ref(cap).startswith("table"):
        try:
            with fitz.open(paper.input/data["source"]) as doc:
                tab = _table(doc[data["page"]-1], data.get("table_text_bbox",data["clip"]), slide.get("claim",""))
        except (RuntimeError, ValueError, IndexError, AttributeError, TypeError, OSError):
            tab = None
        if tab:
            data["table"] = tab
        if tab and tab["selected_row"]:
            row = tab["selected_row"]
            notes.append(f"Point to row {row} counting the header. Check group order and units against the column headings."
                         if en else f"先按表头核对比较方向和单位。请指向原表第 {row} 行（含表头），对照其余行区分指标。")
            if any(re.search(r"\bCI\b|区间", c["text"], re.I) for c in tab["rows"][0]):
                notes.append("Distinguish the confidence level from the effect size." if en else "说明区间两端所允许的效应范围，勿把置信水平读作变化率。")
        else:
            notes.append("Check the headings and row labels before quoting any value." if en else "请逐列核对原表头和行名，未确认唯一行时不单独摘录读数。")
    else:
        notes.append("Use the legend and axis units to guide the comparison. Quote exact values only from the source text."
                     if en else "先指明图例中的比较对象和坐标单位，再解释观测方向。不要把图上估读值当作原文精确读数。")
    slide["figure"] = {k:v for k,v in data.items() if k!="src"}
    slide["notes"] = (slide.get("notes") or "") + "\n" + "\n".join(notes)
    return data


def _visual_distance(expected, actual):
    # Office may recompress images and round the displayed rectangle. Compare
    # downsampled appearance separately from the exact PPTX and source hashes.
    a,b = [x.convert("RGB").resize((128, 96), Image.Resampling.LANCZOS) for x in (expected, actual)]
    diff = sum(ImageStat.Stat(ImageChops.difference(a,b)).mean)/3
    ink = sum(255-c for c in ImageStat.Stat(a).mean)/3
    return round(diff, 4), round(diff / max(ink, 1.), 4)


def audit(slides, paper, pptx, pdf):
    rows = []
    prs = Presentation(pptx)
    with fitz.open(pdf) as doc:
        for i, slide in enumerate(slides):
            item = slide.get("figure") or {}
            if not item.get("source_sha256") or "clip" not in item:
                continue
            row = dict(slide=i+1, source=item["source"], source_page=item["page"],
                       reference=item["reference"], caption_locator=item["locator"],
                       quote_locator=slide["evidence"]["locator"], clip=item["clip"],
                       pixel_semantics="not_verified", ok=False)
            rows.append(row)
            try:
                pic, = [s for s in prs.slides[i].shapes if s._element.tag.endswith("}pic")]
                binary = pic.image.blob
                row["pptx_sha256"] = sha256(binary).hexdigest()
                row["crop_sha256"] = item["sha256"]
                row["pptx_uncropped"] = not any((pic.crop_top,pic.crop_bottom,pic.crop_left,pic.crop_right))
                row["pptx_aspect"] = abs((pic.width/pic.height)/(item["width"]/item["height"])-1)<.0005
                with fitz.open(paper.input/item["source"]) as article:
                    source = article[item["page"]-1]
                    pix = source.get_pixmap(clip=fitz.Rect(item["clip"]), dpi=item["dpi"], alpha=False)
                    orig = Image.frombytes("RGB", (pix.width,pix.height), pix.samples)
                    with Image.open(BytesIO(binary)) as embedded:
                        row["pdf_source_to_pptx_exact"] = (embedded.size==orig.size and
                                                           embedded.convert("RGB").tobytes()==pix.samples)
                    row["cell_boxes_verified"] = all(
                        source.get_textbox(fitz.Rect(cell["bbox"])).strip() == cell["text"]
                        for r in item.get("table",{}).get("rows",[]) for cell in r)
                page = doc[i]
                visible = fitz.Rect(pic.left.pt,pic.top.pt,pic.left.pt+pic.width.pt,pic.top.pt+pic.height.pt)
                row["bbox_pt"] = list(visible)
                aligned = [info for info in page.get_image_info()
                           if max(abs(a-b) for a,b in zip(visible,info["bbox"])) < 1.5]
                row["pdf_position"] = page.rect.contains(visible) and len(aligned)==1
                rendered = page.get_pixmap(clip=visible, dpi=144, alpha=False)
                displayed = Image.frombytes("RGB",(rendered.width,rendered.height),rendered.samples)
                mae, relative = _visual_distance(orig,displayed)
                row.update(pdf_render_mae=mae, pdf_render_relative_error=relative)
                row["ok"] = (row["pptx_sha256"]==row["crop_sha256"] and row["pptx_uncropped"]
                             and row["pptx_aspect"] and row["pdf_source_to_pptx_exact"]
                             and row["cell_boxes_verified"] and row["pdf_position"]
                             and mae <= 18 and relative <= .38)
            except (ValueError, AttributeError, KeyError, OSError, IndexError, RuntimeError, ZeroDivisionError) as exc:
                row["reason"] = type(exc).__name__
            if not row["ok"]:
                slide.setdefault("evidence_issues", []).append(dict(reason="pdf_figure_readback", reference=item["reference"]))
    return dict(pages=rows, ok=all(r["ok"] for r in rows))

"""P8 spoken bridges and evidence routing. No implied facts from page sequence."""
import re

PRIOR = re.compile(
    r"^(?:在)?(?:据|根据)?(?:此前|先前|以往|已有|外部|既往|其他|另一项|早期|国外|相关)(?:的)?(?:研究|试验|调查|报告|论文|文献)|"
    r"^(?:(?:in|according to)\s+)?(?:an? |the )?(?:prior|previous|earlier|another|external|published) (?:study|analysis|report|trial|cohort)\b",re.I)
CHANGE = re.compile(r"(?:减少|增加|上升|下降|降低|缩减|增长|缩短|延长|下滑|提升|提高|节约|节省|改善|扩大|收窄|持平)(?:幅度)?(?:为|达|约|了|到|至|近|超过|不足|约为)*\s*[-+−]?\d")
PROPOSAL = re.compile(r"^(?:我们|本研究|团队|项目组)?(?:建议|拟议|需先|拟在|计划|后续将|预计|预期|目标是)|^(?:we )?(?:recommend|propose|plan to|expect to|intend to|aim to)\b",re.I)
COMPARE = re.compile(r"(?:(?:比较|对照|并列|区分|对比|同时汇报|分别说明).{0,36}(?:探索|亚组|次要)|(?:compare|contrast|distinguish|discuss|present|include|report|separate)\b.{0,88}\b(?:exploratory|subgroup|secondary))", re.I)
BACKUP_ONLY = re.compile(r"(?:探索|亚组|次要).{0,15}(?:备答|备用|问答|不上主讲)|(?:exploratory|subgroup|secondary).{0,40}(?:backup|Q&A|appendix)|(?:do not|don't|exclude|omit|不必|不要|避免).{0,50}(?:探索|亚组|次要|exploratory|subgroup|secondary)",re.I)
NEGATIVE = re.compile(r"无显著|未(?:见|发现|能证明)|不显著|无统计学意义|no (?:statistically )?significant|did not (?:differ|improve|change|replicate)|(?:was|were) not (?:(?:statistically|clinically) )?(?:significant|replicated)",re.I)


def split_requested(brief):
    return bool(COMPARE.search(brief) and not BACKUP_ONLY.search(brief))


# Keep an author's interpretation distinct from an observed effect. In
# particular, a failure to establish superiority is not an equivalence test.
UNPROVEN = re.compile(
    r"(?:尚?未能?|无法|不能|不足以|难以)(?:据此|直接|充分)?(?:证实|证明|确认|认定|支持|得出)|"
    r"(?:缺乏|没有|尚无)(?:足够|充分)?(?:的)?证据(?:表明|支持|证明)|"
    r"\b(?:did not|does not|cannot|could not|failed to|insufficient (?:evidence )?to) "
    r"(?:establish|demonstrate|prove|confirm|conclude|support)\b", re.I)
CONCLUSION = re.compile(
    r"^(?:结论[：:]|综上(?:所述)?[，,]|由此可见|据此可知|我们(?:据此)?认为|"
    r"conclusions?[:.]|in conclusion,|we conclude\b|taken together,)",re.I)
PAIR = re.compile(r"配对(?:比较|分析|设计|检验)|逐.{1,4}配对|\b(?:paired|matched) (?:comparison|analysis|design|pairs?)",re.I)


def interpretation(text, question, side):
    if question.search(text) or side.search(text) or re.search(
            r"主要(?:结果|终点|结局)|置信区间|显著性|\bCI\b|\bprimary (?:outcome|result|endpoint)",text,re.I):
        return False
    return bool(CONCLUSION.search(text) or UNPROVEN.search(text))


def conclusion_prompt(text):
    if UNPROVEN.search(text) and re.search(r"优于|优效|更好|更优|superior|outperform|better",text,re.I):
        return ("区分未证实优效与证实等效", "未证实优于对照，能否据此认定等效？",
                "未证实优效并不能证明等效。评估等效性还需要预设界值和相应的区间分析。")
    if UNPROVEN.search(text):
        return ("说明现有证据尚不能支持的判断", "哪些结论仍缺少证据？",
                "证据不足时应保留原文的限定，避免把尚未证实的判断说成确定事实。")
    return ("核对作者的结论及适用条件","哪些证据支持这项结论？","将作者的解释与实际观察分开，核对结论的适用范围。")


def review_bridges(slides,prior,side,question,citation):
    """Cross-reference checked main pages. Do not infer facts across studies."""
    def unique(role,source):
        rows=[r for r in slides if r["narrative_role"]==role and r["evidence"].get("checked")
              and r["evidence"]["locator"].split(":")[0]==source
              and not prior(r["claim"]) and not side.search(r["claim"])]
        return rows[0] if len(rows)==1 else None
    if not slides or slides[0]["narrative_role"]!="result":
        return
    first=slides[0]
    src=first["evidence"].get("locator","").split(":")[0]
    if unique("result",src) is not first:
        return
    context=unique("context",src)
    if context and question.search(context["claim"]):
        ev=context["evidence"]
        first["opening_context"]=dict(slide=context["no"],evidence=dict(ev))
        first["notes"]+=f"\n开场先交代第 {context['no']} 页的研究问题 · {ev['quote']} {citation(ev)}"
        if len(ev["quote"])<=60 and re.search(r"[一-鿿]",ev["quote"]):
            first["discussion"]=f"第 {context['no']} 页　{ev['quote']}"
    conclusion=unique("conclusion",src)
    scope=unique("limit",src)
    if conclusion and scope:
        ev=scope["evidence"]
        conclusion["scope_reference"]=dict(slide=scope["no"],evidence=dict(ev))
        conclusion["notes"]+=f"\n回答能否推广时，核对第 {scope['no']} 页的限制 · {ev['quote']} {citation(ev)}"


def brief_role(role, text, is_prior, question):
    if is_prior(text):
        return 'context'
    if role=="context" and not question.search(text) and (VALIDATION.search(text) or
                re.search(r"^方法采用|^我们采用.{1,25}比较",text)) and not re.search(r"探索|结果|误差|差异|outcome|results?",text,re.I):
        return "method"
    if PROPOSAL.search(text) and not re.match(r'^(?:计划|预期|预计|目标是|we expect|we plan)',text,re.I):
        return 'decision'
    if PROPOSAL.search(text):
        return 'context'
    role=constrained_role(text,role,question)
    if not question.search(text) and NEGATIVE.search(text) and role=='context':
        return 'result'
    if not question.search(text) and CHANGE.search(text) and role=='context':
        return 'result'
    return role


def speaking_points(slides, pace, *, board, review, lab, defense, prior, side, citation, estimate):
    """Attach a spoken guardrail plus an auditable answer. No synthesized effect sizes."""
    goal = ('希望会上明确哪些投入和效果已核实，哪些仍需补证后再决策。' if board else
            '答辩时区分方法贡献与验证结果，并解释各自适用范围。' if defense else
            '评审时先确认主要结局，再核查比较条件和证据边界。' if review else
            '组会先核对已完成的工作，再讨论当前结果和未解决的问题。' if lab else
            '讲清材料支持的观察、依据和适用条件。')
    frames = {
        "conclusion": ("核对结论及适用条件。", "作者得出了什么结论？"),
        "context": ("先明确这项研究讨论的对象。", "本页研究对象或问题是什么？"),
        "progress": ("这是已经完成的部分，后续工作的效果还需要新的记录。", "哪些工作已完成？"),
        "method": ("解读结果时，请保留这里的测量范围和比较条件。", "原文怎样描述研究方法？"),
        "resource": ("这一项有明确的计量口径，推算更大规模的投入还需要额外依据。", "哪些投入有明确的数额和单位？"),
        "resource_gap": ("这一项还没有可靠的金额，汇总投入时应保留缺口。", "目前还缺哪一项投入记录？"),
        "result": ("请先看材料中直接报告的观察值，再考虑它能否推广。", "原材料直接报告了什么结果？"),
        "limit": ("这里界定了可以外推的范围，超出条件时需要另行验证。", "这项判断受什么条件限制？"),
        "decision": ("这是提交讨论的建议，执行和效果都还需要单独确认。", "材料提出了什么下一步建议？"),
        "contribution": ("先说明新增的方法，再用结果单独检验它的效果。", "新增贡献具体是什么？")}
    if not slides:
        return goal
    for s,timing in zip(slides,pace["pages"]):
        q=s.get("evidence") or {}
        if not q.get("checked"):
            continue
        text=q["quote"]
        role=s["narrative_role"]
        cue,prompt=frames[role]
        if s.get("pilot_comparison"):
            cue,prompt="这是早期试点，比较对象与主要研究可能不同，请分开报告，不能合并或直接相减。","试点与谁比较，其结果适用于哪些对象？"
        elif "payment" in s.get("cost_topics",[]):
            cue,prompt="请区分已经发生的支出与尚未批准或支付的预算。","已经支付的费用用于哪一项工作？"
        elif "pilot_payment" in s.get("cost_topics",[]):
            cue,prompt="这笔支出仅属于试点，不能用来代替正式预算。","试点实际支付了什么费用？"
        elif "schedule" in s.get("cost_topics",[]) and role=="resource":
            cue,prompt="请区分计划所需的周期和投入的人时，不把预计进度当作已完成记录。","材料预计需要多长时间，是否另计培训工时？"
        elif "budget" in s.get("cost_topics",[]) and role=="resource":
            cue,prompt="请明确这笔预算的期间、用途和适用项目，实际付款情况以原文为准。","预算覆盖哪个项目和期间？"
        elif role=="decision" and FUTURE.search(text):
            cue,prompt="将尚待执行的工作与已经完成的测量分开。","计划开展哪些工作？"
        elif prior(text):
            cue,prompt="这段话引自其他研究，只用于背景对照。","这项文献观察来自哪里？"
        elif role=="conclusion":
            _,prompt,cue=conclusion_prompt(text)
        elif role=="result" and side.search(text):
            cue,prompt="这里是补充分析，不能用它替代主要结局。","补充分析报告了什么，适用于哪一组？"
        elif role=="result" and re.search(r"置信区间|\bCI\b",text,re.I) and re.search(
                r"无统计学显著性|无统计学意义|不显著|无显著|not (?:statistically )?significant",text,re.I):
            cue,prompt="请一起报告估计值、区间和显著性。差异不显著不能单独证明等效。","原文的区间与显著性判断分别是什么？"
        elif role=="result" and NEGATIVE.search(text):
            cue,prompt="请注意原文保留的否定条件。这个结果本身不足以证明两种情况等效。","原文对主要比较作了什么限定？"
        elif role=="result" and re.search(r"置信区间|\bCI\b", text,re.I):
            cue,prompt="请同时看估计值和区间，区间中的其他可能取值也影响解释。","原材料中的估计值和区间是多少？"
        elif role=="result" and board:
            cue="作决定前，请核对该结果覆盖的对象和时间范围。扩展到其他场景还需验证。"
        elif role=="method" and re.search(r"随机|分配|randomi[sz]|assigned",text,re.I):
            cue="比较之前要核对分配单位和观测单位。两者不同时，还要检查分析如何处理同组观测。"
        elif role=="method" and PAIR.search(text):
            cue,prompt="先交代配对单位与参照条件，再判断哪些差异可以在配对内比较。","研究如何配对，参照条件是什么？"
        elif role=="context" and re.search(r"是否|能否|whether|[?？]$", text,re.I):
            earlier=[a["no"] for a in slides if a["no"]<s["no"] and a["narrative_role"]=="result"]
            cue=(f"回到第 {earlier[0]} 页的结果，核对它回答了这个问题的哪一部分。" if earlier else
                 "先把要回答的问题说清楚，再核对可用证据。")
            prompt="研究希望回答什么问题？"
        if s.get("authored_question") or s.get("audience_prompt"):
            prompt=s["question"]
        if s.get("authored_notes"):
            cue=s["authored_notes"]
        row=dict(question=prompt,answer=text,citation=citation(q),scope=cue,slide=s["no"])
        if s.get("response_evidence"):
            answer=s["response_evidence"]
            row.update(answer=answer["quote"],citation=citation(answer))
        s["answer_card"]=row
        if not s.get("authored_notes"):
            s["notes"]+="\n讲述提示 · "+cue
            if prompt!=s["question"]:
                s["notes"]+="\n可核对的追问 · "+prompt+" 见本页原文 "+row["citation"]
        seconds=estimate(s["claim"]+" "+cue)
        timing["claim_and_cue_seconds"]=seconds
        timing["rehearsal_gap_seconds"]=round(timing["target_seconds"]-seconds,2)
        timing["timing_basis"]="estimate_only"
        if pace.get("source")=="provided_laps":
            timing["timing_basis"]="provided_laps"
        elif seconds > timing["target_seconds"]:
            s["notes"]+="\n时长较紧，仅保留关键限定，追问移至问答。"
    return goal


def answer_notes(spec):
    lines=["## 讲述目标","",spec["talk_goal"],"","## 逐页答问卡","",
           "回答按原文引用。时长为主张与提示的朗读估算，不包含临场讲解或问答。",""]
    for s,t in zip(spec["slides"],spec["pacing"]["pages"]):
        row=s.get("answer_card")
        if not row:
            continue
        lines.extend([f"### 第 {s['no']} 页 · {row['question']}","",
                      row["answer"],"",row["scope"],"",f"出处 {row['citation']}",""])
        for ref in s.get("answer_references",[]):
            ev=ref["evidence"]
            if ev==s.get("response_evidence"):
                continue
            lines.extend([f"{ref['label']}","",ev["quote"],"",
                          f"独立依据 {ev['locator']}[{ev['char_start']}:{ev['char_end']}]",""])
        if t['timing_basis']=='provided_laps':
            lines += [f"实测 {t['required_seconds']:g} 秒，目标 {t['target_seconds']:g} 秒。",""]
        else:
            gap=t['rehearsal_gap_seconds']
            label=f"剩余 {gap:g} 秒用于解释，需排练确认" if gap>=0 else f"预计超出 {-gap:g} 秒，请压缩后实测"
            lines.extend([f"朗读估算 {t['claim_and_cue_seconds']:g} 秒，{label}。",""])
    return "\n".join(lines)


CAPTION_ONLY = re.compile(r"(?:(?:suppl(?:ementary)?\.?|附录|补充)?\s*(?:table|fig(?:ure)?\.?|图|表)\s*[A-Z]?\d+[A-Za-z]?[\s.:：。]*)",re.I)


def calibration_question(text):
    if re.search(r"每|定期|频率|周期|interval|daily|weekly|monthly|once|every|per (?:week|day)",text,re.I):
        return "校准按什么频率进行？"
    if re.search(r"标准|基准|参照|参考|reference|standard|against",text,re.I):
        return "研究采用了什么校准基准？"
    return "材料记录了哪项校准操作？"


def requested_order(brief):
    """Only explicit ordering words, never a bag of keywords from the brief."""
    explicit = re.search(r"(?:按(?:照)?|依次(?:讲述|说明|汇报)?)[：:]?([^。；\n]{3,100}?)(?:的顺序|顺序|依次|。|$)|"
                         r"(?:in (?:this|the following) order|order of slides)\s*[:：]\s*([^\n.;]{3,180})", brief, re.I)
    if not explicit:
        return []
    parts = re.split(r"\s*(?:、|,|，|→|->|\bthen\b)\s*", explicit[1] or explicit[2],flags=re.I)
    patterns = [("conclusion",r"结论|conclusion|interpretation"),
                ("limit",r"边界|局限|限制|limit|scope"),
                ("contribution",r"贡献|创新|novelty|contribution"),
                ("method",r"方法|对照|比较条件|设计|method|control|design"),
                ("context",r"背景|问题|context|question|background"),
                ("decision",r"决策|建议|下一步|decision|recommendation"),
                ("resource",r"预算|成本|budget|cost"),
                ("progress",r"进度|进展|progress"),
                ("result",r"结果|差值|效应|显著|不确定性|outcome|finding|result|significance|effect")]
    roles=[next((k for k,p in patterns if re.search(p,part,re.I)),None) for part in parts]
    return roles if len(roles)>=2 and all(roles) else []


def arrange(roles,chosen,ranked,role,limit,side,prior):
    if not roles or len(roles)>limit:
        return chosen
    ordered=[]
    for slot in roles:
        hit=next((s for s in ranked if s not in ordered and role(s["claim"])==slot
                  and not prior(s["claim"]) and not side.search(s["claim"])),None)
        if not hit:
            return chosen
        ordered.append(hit)
    return (ordered+[s for s in chosen if s not in ordered])[:limit]


PRIOR_TRIAL = re.compile(
    r"^(?:在|据|根据|参照|相较于|不同于)?(?:一项|早期|前期|先前|既往|以往|外部|此前|另一项)?(?:的)?"
    r"(?:先导(?:研究|项目|测试|试点|试验)|预试验|预实验|前期试点|前期研究|其他(?:学校|团队|机构|城市)的?研究)|"
    r"^(?:in |according to )?(?:(?:a|an|the|our) )?(?:(?:separate|prior|previous|earlier|initial|external) )?"
    r"(?:pilot study|pilot trial|pilot experiment|pilot project|preliminary study|earlier pilot)\b",re.I)
MONEY = re.compile(r"支出|已付|实付|花费|费用|开支|采购|实缴|支付|spent|spending|expenses?|expenditure|payments?",re.I)
VALIDATION = re.compile(r"交叉设计|交叉对照|(?:研究|评估|测量|验证|实验)方法(?:采用|为|是)|配对盲评|盲法评估|(?:blinded|masked) paired|paired (?:blinded|masked)|^methods? (?:used|included|involved)|交叉验证|留出(?:法|验证|集)|训练集.*测试集|划分|交叉轮换|分层抽样|"
                        r"cross[- ]validation|hold[- ]out|held[- ]out|stratified|cross[- ]over",re.I)


def background_blocks(materials):
    """Identify running PDF furniture by location, repeated wording and changing page number."""
    ignored=set()
    for src in materials.get("sources",[]):
        blocks=src.get("blocks",[])
        if src.get("ext") in (".docx",".pdf") and len(blocks)>2:
            title=blocks[0]["text"].strip()
            if (4<=len(title)<=68 and not re.search(r"[。.!?？！;；，,：:0-9]",title) and
                re.search(r"研究问题|探讨|研究目的|(?:we|this study) (?:asked|investigated|examined)",blocks[1]["text"],re.I)):
                ignored.add(blocks[0]["locator"])
        if src.get("ext")!=".pdf":
            continue
        pages={}
        for b in blocks:
            pages.setdefault(b.get("page"),[]).append(b)
        common={}
        for page,lines in pages.items():
            if not isinstance(page,int):
                continue
            for b in (lines[0],lines[-1]):
                text=" ".join(b["text"].split())
                m=re.fullmatch(r"(.{0,74}?)(?:page\s*|第\s*|\s+|[-|·/])?(\d{1,4})(?:\s*页|\s*/\s*\d+)?",text,re.I)
                if m and int(m[2])==page and not re.search(r"[%％=]|[。！？?!]",m[1]):
                    common.setdefault(m[1].strip(),{})[page]=b["locator"]
        for label, entries in common.items():
            if len(entries)>1 or not label:
                ignored.update(entries.values())
    return ignored


def backup_prompt(text, fallback):
    if re.search(r"^(?:本研究|团队|我们)?建议|^we recommend",text,re.I):
        return "材料建议先做什么，再作出哪项决定？"
    if FUNDING.search(text) and GAP.search(text):
        return "哪些费用还没有核算？"
    if SCHEDULE.search(text):
        return "部署需要多久，材料给出的是计划还是已完成记录？"
    if re.search(r"预算|\bbudget\b",text,re.I):
        return "预算是多少，覆盖哪些项目？"
    if PAIR.search(text):
        return ("配对设计如何影响比较？" if re.search(r"干扰|减少|影响|偏差|控制|reduce|bias|control",text,re.I)
                else "研究如何配对，和哪个参照条件比较？")
    if UNPROVEN.search(text):
        return "材料没有证实哪项判断？"
    if DEFINITION.search(text):
        return "材料如何定义主要终点？"
    if re.search(r"消融|ablation",text,re.I):
        return "消融实验移除了什么，观察到什么变化？"
    if re.search(r"训练集.*测试集|测试集.*训练集|互不重叠|数据泄漏|disjoint|data leakage|no overlap",text,re.I):
        return "训练数据与测试数据如何隔离？"
    if re.search(r"时间戳|时间记录|timestamp|server log",text,re.I):
        return "计时记录如何核对？"
    if re.search(r"measur\w* .{0,40}time from|计时起点|计时终点",text,re.I):
        return "计时从何时开始，到何时结束？"
    if re.search(r"not powered|效能不足|把握度不足",text,re.I):
        return "哪些比较缺少足够的统计把握度？"
    if re.search(r"对照|交叉轮换|分层留出",text) and re.search(r"方法|采用|设计",text):
        return "研究如何安排验证或对照？"
    if MONEY.search(text):
        return "材料记录的支出是多少，覆盖什么范围？"
    return fallback


def audience_question(role, text, board, review):
    """Use literal subjects, comparators and boundaries, never inferred values."""
    if not (board or review) or not re.search(r"[一-鿿]",text):
        return None
    if review and role=="context":
        topic=re.search(r"(?:研究问题(?:是|为)|本研究(?:探讨|考察|检验)|我们(?:考察|检验))(.{2,15}?)(?:能否|是否)",text)
        if topic:
            return f"评估「{topic[1]}」时，研究希望检验什么变化？"
    if review and role=="method":
        reference=re.search(r"(?:与|和|以)([^，。；、]{2,18}?)(?:为(?:参照|对照|基准)|作(?:为)?对照|逐.{1,3}配对|进行配对|配对比较)",text)
        if reference and PAIR.search(text):
            return f"与「{reference[1]}」比较时，哪些观测彼此配对？"
    if role=="limit":
        scope=re.search(r"(?:不宜|不能|不可|无法)(?:直接)?(?:推广|外推|推及|泛化)(?:到|至)?([^，。；！？]{2,18})",text)
        if scope:
            return (f"扩大到「{scope[1]}」前还缺哪些观测？" if board
                    else f"哪些取样限制影响对「{scope[1]}」的推断？")
    if board and role=="result" and re.search(r"置信区间|\bCI\b",text,re.I):
        return "考虑区间中的不确定性，现有结果足以支持扩大实施吗？"
    if board and role=="resource":
        subject=re.match(r"([^，。；]{1,14}?预算)",text)
        if subject and re.search(r"批准|审批|获批",text):
            return f"「{subject[1]}」是多少，是否已经获批？"
        if SCHEDULE.search(text):
            return "部署工期有多长，这个期限是预计还是实测？"
    if board and role=="decision":
        step=re.search(r"建议(?:先)?([^，。；]{2,16})[，；](?:再|然后)",text)
        if step:
            return f"完成「{step[1]}」后，还要决定什么？"
    return None


def answer_routes(slides,backup,board,review,citation,prior,side,overlap):
    """Attach checked Q&A to speaker notes without turning it into slide evidence."""
    def same_source(a,b):
        return a["locator"].split(":")[0]==b["locator"].split(":")[0]
    def attach(page,label,answer):
        ev=answer["evidence"]
        line=f"{label} · {ev['quote']} {citation(ev)}"
        page.setdefault("answer_references",[]).append(dict(label=label,evidence=dict(ev)))
        page["notes"]+="\n"+line
    def ask(page,prompt,answer):
        prefix=f"预计提问：{page['question']}"
        page["notes"]=page["notes"].replace(prefix,"预计提问："+prompt,1)
        page["discussion"]=page["question"]=prompt
        page["audience_prompt"]=True
        page["response_evidence"]=dict(answer["evidence"])
    if not (review or board):
        return
    for page in slides:
        ev=page["evidence"]
        if not ev.get("checked") or prior(page["claim"]):
            continue
        role=page["narrative_role"]
        candidates=[(i,row) for i,row in enumerate(backup,1) if row["evidence"].get("checked")
                    and same_source(ev,row["evidence"]) and not prior(row["claim"])
                    and len(row["evidence"]["quote"])<=160]
        if review and role=="context" and page.get("audience_prompt"):
            methods=[other for other in slides if other["narrative_role"]=="method"
                     and other["evidence"].get("checked") and same_source(ev,other["evidence"])
                     and overlap(page["claim"],other["claim"]) and PAIR.search(other["claim"])
                     and re.search(r"与|和|参照|对照",other["claim"])]
            subject=re.search("「[^」]+」",page["question"])
            if len(methods)==1 and subject:
                other=methods[0]
                ask(page,f"评审{subject[0]}的效果时，研究用什么作对照？",other)
                attach(page,f"答问依据 · 第 {other['no']} 页的比较设计",other)
        if review and role=="method" and PAIR.search(page["claim"]):
            paired=[row for _,row in candidates if row.get("related_slide")==page["no"]
                    and PAIR.search(row["claim"]) and not side.search(row["claim"])
                    and re.search(r"偏差|干扰|混杂",row["claim"])]
            subject=re.search("「[^」]+」",page["question"])
            if len(paired)==1 and subject:
                ask(page,f"与{subject[0]}比较时，配对能减少哪种干扰？",paired[0])
        if board and "budget" in page.get("cost_topics",[]):
            paid=[(i,row) for i,row in candidates if re.search(
                r"实付|已付|已支付|已经支付|\bpaid\b",row["claim"],re.I)
                and not re.search(r"未付|尚未|未支付|not (?:yet )?paid",row["claim"],re.I)
                and not side.search(row["claim"]) and MONEY.search(row["claim"])]
            if len(paid)==1:
                i,row=paid[0]
                attach(page,f"备答 {i} · 同源实付记录，单列核对，不冲抵预算",row)
        if review and role=="result":
            secondary=[(i,row) for i,row in candidates if side.search(row["claim"])
                       and not row.get("related_slide")]
            if len(secondary)==1 and not side.search(page["claim"]):
                i,row=secondary[0]
                attach(page,f"备答 {i} · 独立补充分析，不能替代主要结局",row)
        for i,row in candidates:
            if row.get("related_slide")==page["no"]:
                page.setdefault("answer_references",[]).append(dict(
                    label=f"备答 {i} · {row['question']}",evidence=dict(row["evidence"])))


def prioritize(chosen,brief,role,board,defense):
    """Respect a requested opening or order while preserving the remaining evidence."""
    if defense and re.search(r"(?:开场|首先|先|首屏|第一[页张]).{0,16}(?:贡献|创新)|(?:open|start|begin) with.{0,30}(?:contribution|novelty)",brief,re.I):
        chosen.sort(key=lambda row: role(row["claim"])!="contribution")
    if board and re.search(r"(?:缺口|未核算|尚缺).{0,16}(?:实付|支出|投入|已付|费用|实际)",brief):
        slots=[i for i,r in enumerate(chosen) if role(r["claim"]) in ("resource","resource_gap")]
        costs=sorted((chosen[i] for i in slots),key=lambda s:role(s["claim"])!="resource_gap")
        for i,s in zip(slots,costs):
            chosen[i]=s
    return chosen


# Narrative obligations are independent. Costs, scheduling and advice cannot
# replace the result or each other just because they come from one memo.
PILOT = re.compile(r"先导|试点|预试验|预实验|\bpilot\b",re.I)
COMPARE_PILOT = re.compile(r"(?:比较|对比|区分|并列|compare|contrast).{0,64}(?:试点|先导|pilot)|(?:试点|先导|pilot).{0,52}(?:比较|对比|分别说明|compare|contrast)",re.I)
SCHEDULE = re.compile(r"(?:部署|实施|上线|落地|工期|安装|启动|deployment|rollout|implementation|launch).{0,24}(?:时间|周期|时长|工期|天|周|个月|人时|days?|weeks?|months?|time|schedule|duration)|"
                      r"(?:days?|weeks?|months?).{0,12}(?:rollout|deploy)|工期|部署进度|timeline",re.I)
FUTURE = re.compile(r"^(?:下一步|接下来|后续|下周|下月|明年|拟于|准备在|计划(?:在|于|采用|更换|增加|开展|进行)|we (?:will|plan to)|next[ ,]|future work)|(?:前须复核|准备开展|下一阶段将)",re.I)
DESIGN = re.compile(r"配对随机|随机(?:分配|比较|分组)|重复测量|交叉轮换|比较.{0,26}重复|重复.{0,20}测量|"
                    r"\b(?:matched pairs?|randomi[sz]ed|repeated measurements?|paired comparison|repeated trials?)\b",re.I)
GAP = re.compile(r"未(?:知|评估|核算|测算|确定|提供|给出|估算)|不详|待核算|unknown|not (?:assessed|estimated|available|determined|provided)",re.I)
FUNDING = re.compile(r"预算|经费|费用|支出|投入|花费|资金|成本|金额|budget|expenses?|funding|costs?|spent",re.I)
EFFECT = re.compile(r"降低|减少|缩短|节约|下降|增加|提高|差值|结果|提升|改善|节省|延长|上升|"
                    r"increas|decreas|reduc|improv|saved|difference|declin",re.I)


def pilot_context(materials,claims):
    """Keep a pilot file distinct when a later main study is also provided."""
    pilot_ids=set()
    for src in materials.get("sources",[]):
        blocks=src.get("blocks",[])
        heading=" ".join(b["text"] for b in blocks[:2] if b.get("kind")=="heading")
        if PILOT.search(str(src.get("path",""))+" "+heading):
            pilot_ids.add(src.get("source_id"))
    main_ids={r["evidence"]["locator"].split(":")[0] for r in claims if
              re.search(r"主要结果|主要结局|正式研究|primary (?:outcome|endpoint|result)|main (?:study|result)",r["claim"],re.I)}
    if not main_ids-pilot_ids:
        pilot_ids.clear()
    result=set()
    for r in claims:
        text=r["claim"]
        if r["evidence"]["locator"].split(":")[0] in pilot_ids or PRIOR_TRIAL.search(text):
            result.add(text)
    return result


def decision_pages(pool,chosen,brief,count,role,prior,side,board,lab,pilot):
    """Reserve the requested factual slots before using spare pages."""
    timeline=board and SCHEDULE.search(brief) and FUNDING.search(brief)
    compare=board and COMPARE_PILOT.search(brief) and not re.search(
        r"(?:试点|先导|pilot).{0,14}(?:仅供备答|只放备答|留作备答|backup only)",brief,re.I)
    next_steps=lab and re.search(r"下一步|后续|计划|next steps?|future work",brief,re.I)
    pilot_payment=board and re.search(r"(?:试点|先导|pilot).{0,14}(?:实付|已付|已支付|实际支出|paid|spent)|(?:paid|spent).{0,20}pilot",brief,re.I)
    if not (timeline or compare or next_steps or pilot_payment):
        return chosen,{}
    selected=[]
    missing=[]
    obligations={}
    current=[s for s in pool if s["claim"] not in pilot and not prior(s["claim"]) and not side.search(s["claim"])]
    def reserve(name,eligible,required=True,ranking=lambda t:0):
        candidates=sorted(eligible,key=lambda r:ranking(r["claim"]))
        if not candidates or (candidates[0] not in selected and len(selected)>=count):
            if required:
                missing.append(name)
            return
        hit=candidates[0]
        if hit not in selected:
            selected.append(hit)
        obligations[name]=hit["evidence"]["locator"]
        return hit
    def rows(kind):
        return [s for s in current if role(s["claim"])==kind]
    if compare:
        pilots=[s for s in pool if s["claim"] in pilot and EFFECT.search(s["claim"]) and
                re.search(r"\d",s["claim"]) and not side.search(s["claim"])]
        hit=reserve("pilot_result",pilots)
        if hit:
            hit["pilot_comparison"]=True
    reserve("primary_result",rows("result"),ranking=lambda t:0 if re.search(
        r"主要|primary|main (?:result|effect)",t,re.I) else 1)
    if next_steps:
        reserve("next_step",rows("decision"),ranking=lambda t:0 if FUTURE.match(t) else 1)
        reserve("progress",rows("progress"),required=bool(re.search(r"进度|进展|完成|progress",brief,re.I)))
    if timeline and not pilot_payment and re.search(r"实付|已经?支付|已付|实际支出|actual (?:payments?|spending)",brief,re.I):
        completed=[r for r in current if role(r["claim"])=="resource"
                   and re.search(r"实付|已经?支付|已付|实际支出|\b(?:spent|paid)\b",r["claim"],re.I)
                   and not re.search(r"尚未|并未|预计|预算|未付|未实付|not (?:yet )?paid|budget",r["claim"],re.I)]
        hit=reserve("payment",completed if len(completed)==1 else [])
        if hit:
            hit["cost_topics"]=["payment"]
    if pilot_payment:
        actual=[r for r in pool if r["claim"] in pilot and
                re.search(r"实付|已付|已支付|实际支出|\b(?:paid|spent)\b",r["claim"],re.I)
                and not re.search(r"未(?:实际)?支付|尚未|并未|预计|预算|未付|未实付|not (?:yet )?paid|budget",r["claim"],re.I)
                and re.search(r"\d[\d,.]*\s*(?:万?元|USD|CNY|dollars?)|[$￥¥]\s*\d",r["claim"],re.I)]
        pay=reserve("pilot_payment",actual if len(actual)==1 else [])
        if pay:
            pay["cost_topics"]=["pilot_payment"]
    if timeline:
        money=[r for r in current if FUNDING.search(r["claim"]) and role(r["claim"]) in ("resource","resource_gap")]
        if re.search(r"预算|budget",brief,re.I):
            money=[r for r in money if re.search(r"预算|budget|拟拨款|拟议经费",r["claim"],re.I)]
        duration=[r for r in current if SCHEDULE.search(r["claim"]) and role(r["claim"]) in ("resource","resource_gap")]
        for key,items in (("budget",money),("schedule",duration)):
            hit=reserve(key,items,ranking=lambda t:0 if re.search(r"预算|部署|budget|deploy",t,re.I) else 1)
            if hit:
                hit.setdefault("cost_topics",[]).append(key)
                if GAP.search(hit["claim"]):
                    missing.append(key+"_unknown")
    if board and re.search(r"建议|recommendation|recommend\b",brief,re.I):
        reserve("recommendation",rows("decision"),ranking=lambda t:0 if re.search(r"建议|recommend",t,re.I) else 1)
    require_scope=bool(re.search(r"边界|适用范围|局限|limitations?|scope",brief,re.I))
    reserve("scope",rows("limit"),required=require_scope)
    want_design=bool(re.search(r"对照|方法|测量|设计|method|control|design",brief,re.I))
    reserve("method",rows("method"),required=want_design,ranking=lambda t:0 if DESIGN.search(t) else 1)
    for row in list(chosen)+current:
        if len(selected)>=count:
            break
        if row not in selected and row in current:
            selected.append(row)
    sequence=(["context","progress","method","result","limit","decision"] if lab else
              ["result","method","limit","resource","resource_gap","decision","context"])
    def order(r):
        if r.get("pilot_comparison"):
            return -1
        if "pilot_payment" in r.get("cost_topics",[]):
            return sequence.index("resource")-0.5
        return sequence.index(role(r["claim"]))
    selected.sort(key=order)
    return selected,dict(locators=obligations,unresolved=missing)


BOUNDARY = re.compile(r"(?:无法|不能|不宜|不可|不得|难以|不应|未能)(?:直接|简单|据此)?(?:外推|推广|推及|泛化|适用)|"
                      r"仅(?:纳入|招募|调查|针对|适用|观察|限于|限在|在.{1,16}(?:测量|评估|开展|验证))|"
                      r"\b(?:cannot be (?:generalized|generalised|extrapolated)|not generalizable|"
                      r"limited to|cannot extrapolate|only (?:includes?|enrolled|evaluated)|restricted to)\b",re.I)
DEFINITION = re.compile(r"(?:主(?:要)?(?:终点|结局|指标|度量|评价指标))(?:定义为|设为|为|是|指|采用)|"
                        r"\bprimary (?:end ?point|outcome|metric) (?:was|is) (?:defined as|the )",re.I)


def constrained_role(text,role,question):
    if question.search(text):
        return role
    # A sample may occur in a limitation. A number by itself does not make it a result.
    if re.search(r"\bprimary (?:outcome|endpoint|metric)\b.{0,48}\b(?:was|is) (?:the )?(?:change|difference|ratio|proportion) (?:in|of|between)\b",text,re.I) and not re.search(r"\bCI\b|significan|\bof [+-]?\d",text,re.I):
        return "method"
    if BOUNDARY.search(text) and not re.search(r"主要结果|主要终点.{0,30}差|置信区间|\bCI\b|primary result",text,re.I):
        return "limit"
    if DEFINITION.search(text) and not re.search(r"差异|有显著|置信区间|\d|difference|significant|\bCI\b",text,re.I):
        return "method"
    return role


def outline_requirements(brief,defense):
    """Report specific omissions even if the presentation already reached the requested length."""
    req=[]
    for role,pattern in [
        ("contribution",r"创新|(?:方法|作者|论文)贡献|novelty|contribution"),
        ("method",r"验证方法|测量方法|比较方法|实测方法|验证设计|实验设计|evaluation method|validation design"),
        ("limit",r"适用范围|适用边界|泛化边界|外推边界|局限|limitations?|generalizability"),
        ("result",r"主要(?:终点|结果|结局)|主结果|primary (?:result|outcome|endpoint)")]:
        if re.search(pattern,brief,re.I) and not re.search(
                r"(?:无需|不用|不要求|不必|不讲|omit|exclude)[^。！？,.，；;]{0,8}(?:"+pattern+r")|(?:"+pattern+r")[^。！？,.，；;]{0,7}(?:只放|留作|放到|仅供|放入)(?:问答|备答)",brief,re.I):
            if role=="contribution" and not defense:
                continue
            req.append(role)
    return req


def direct_primary(slide,source_claims,prior,side,anchor,materials,citation):
    ev=slide["evidence"]
    if (slide["narrative_role"]!="result" or side.search(slide["claim"]) or prior(slide["claim"]) or
        not re.search(r"主要(?:结果|终点|结局|指标)|primary (?:outcome|result|endpoint)",slide["claim"],re.I)):
        return
    candidates=[row for row in source_claims if DEFINITION.search(row["claim"]) and
                row["evidence"]["locator"].split(":")[0]==ev["locator"].split(":")[0] and
                row["claim"]!=slide["claim"] and not prior(row["claim"]) and
                not side.search(row["claim"]) and not re.search(r"差异|显著|置信区间|\d|\bCI\b",row["claim"],re.I)]
    if len(candidates)==1:
        row=candidates[0]
        anchor(row,materials)
        if row["evidence"].get("checked"):
            slide["note_evidence"]=dict(row["evidence"])
            slide["notes"]+="\n主讲时先说明主要终点 · "+row["claim"]+"  "+citation(row["evidence"])

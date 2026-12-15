"""Resolve ordinary PowerPoint inputs and compile narrowly scoped native edits."""
import hashlib
import re
import unicodedata
from pathlib import Path

from . import pptxout
from .reliability import InputIssue
from .util import sha256_file

_DIGITS = "零一二三四五六七八九十"
_NUMBER = r"(?:\d+|[一二三四五六七八九十])"


def _number(value):
    return int(value) if value.isdecimal() else _DIGITS.index(value)


def resolve(folder, constraints, mode, brief, excluded=()):
    key = "source_deck" if mode == "edit" else "template"
    allowed = {".pptx"} if mode == "edit" else {".pptx", ".potx"}
    if mode == "template":
        decks = [p.name for p in Path(folder).iterdir() if p.is_file() and p.suffix.lower() in allowed
                 and p.name not in excluded and not p.name.startswith("~$")]
        if len(decks) == 2:
            for field, pattern in (("source_deck", r"原稿|初稿|starting|original|source[_ -]?deck"),
                                   ("template", r"模板|template|\.potx$")):
                choices = [name for name in decks if re.search(pattern, name, re.I)
                           and name not in (constraints.get("source_deck"), constraints.get("template"))]
                if len(choices) == 1 and not constraints.get(field):
                    constraints[field] = choices[0]
            if constraints.get("source_deck") in decks and not constraints.get("template"):
                constraints["template"] = next(n for n in decks if n != constraints["source_deck"])
            if constraints.get("template") in decks and not constraints.get("source_deck") and re.search(
                    r"原稿|换模板|套版|原页|原有|adapt|migrate|retemplate", brief, re.I):
                other = next(n for n in decks if n != constraints["template"])
                if other.lower().endswith(".pptx"):
                    constraints["source_deck"] = other
        if constraints.get("source_deck") and constraints.get("template") and (
                Path(folder) / constraints["source_deck"]).resolve() == (Path(folder) / constraints["template"]).resolve():
            raise InputIssue("constraint_conflict", "原稿与目标模板必须是不同文件。")
    if not constraints.get(key):
        files = sorted(p.name for p in Path(folder).iterdir() if p.is_file()
                       and p.suffix.lower() in allowed and p.name not in excluded and not p.name.startswith("~$")
                       and (mode != "template" or p.name != constraints.get("source_deck")))
        named = [f for f in files if f in brief]
        if len(named) == 1:
            files = named
        if len(files) > 1:
            raise InputIssue("constraint_conflict", f"请用 constraints.{key} 指定文件。", candidates=files)
        if files:
            constraints[key] = files[0]
    if mode == "template" and constraints.get("source_deck") and not constraints.get("template"):
        raise InputIssue("missing_input:template", "换模板需要原稿和目标模板两份独立文件。")
    if mode == "template" and not constraints.get("slide_count"):
        for size in re.finditer(rf"({_NUMBER})\s*(?:页|张|[- ]?slides?\b)", brief, re.I):
            if not re.search(r"第\s*$", brief[:size.start()]):
                constraints["slide_count"] = _number(size[1])
                break


def index_original(source, materials):
    """Use original content only when the user provided no independent text."""
    prs = pptxout._read_presentation(source)
    pages, blocks = [], []
    for pos, slide in enumerate(prs.slides, 1):
        fields = []
        for name, cell, frame in pptxout.native_text_frames(slide.shapes):
            if frame.text.strip():
                idx = len(fields) + 1
                fields.append(dict(shape=name, cell=cell, text=frame.text))
                blocks.append(dict(kind="slide_text", page=pos, idx=idx, text=frame.text,
                                   locator=f"S1:p{pos}#b{idx:02d}", slide_id=slide.slide_id))
        note = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
        pages.append(dict(page=pos, slide_id=slide.slide_id, fields=fields, notes=note.text if note else "",
                          charts=[o for o in _native_objects(slide.shapes) if o["kind"]=="chart"]))
    if not any(b["text"].strip() for s in materials["sources"] for b in s["blocks"]):
        src = Path(source)
        materials["sources"] = [dict(source_id="S1", kind="pptx", path=src.name, ext=".pptx",
            sha256=sha256_file(source), size=src.stat().st_size, blocks=blocks, pages=[],
            char_count=sum(len(b["text"]) for b in blocks))]
        materials["warnings"] = [w for w in materials["warnings"] if w["issue"] != "no_readable_material"]
    return pages


# Consume the whole numeral before interpreting it. A suffix such as 二 in
# 第十二页 must never be accepted as a stand-alone pointer to page 2.
_EDIT_DIGIT = r"[\d零〇一二三四五六七八九十百千万亿两]"
_EDIT_NUMBER = _EDIT_DIGIT + "+"


def _edit_number(value):
    if value.isdecimal() and len(value)<=8:
        return int(value)
    if len(value)==1 and value in _DIGITS:
        return _DIGITS.index(value)
    match = re.fullmatch(r"([一二三四五六七八九]?)十([一二三四五六七八九]?)",value)
    if match:
        return 10*_DIGITS.index(match[1] or "一")+_DIGITS.index(match[2] or "零")
    raise InputIssue("constraint_conflict","页码写法不明确，请使用完整阿拉伯数字。",page=value)


def protected_notes(brief, case, pages, edits=None):
    """Resolve an explicit keep-verbatim instruction to original slide IDs."""
    ids=[page["slide_id"] for page in pages]
    if (case.get("constraints") or {}).get("preserve_notes") is True:
        return set(ids)
    text="\n".join(v for v in (case.get("task"),brief) if isinstance(v,str))
    text=re.sub(r'“[^”]*”|「[^」]*」|‘[^’]*’|"[^"]*"','',text)
    zh=r"(?:原稿中?|原有|原)?(?:讲者|演讲者|演讲|发言人)?(?:备注|讲稿)"
    never=r"(?:不要|不得|禁止|不能|不许|勿|严禁|不允许|不)(?:再|做任何)?(?:改动|改写|修改|改|动|碰|编辑|更新|调整|替换|追加|更改)"
    # Match closed ranges before extracting their endpoints. Reuse exactly
    # the same pattern in positive guards, exceptions and coordinate mapping.
    dash=r"(?:[-–—~～－]|至|到|through|to)"
    cn_range=rf"(原|新)?第\s*({_EDIT_NUMBER})\s*(?:页?\s*{dash}\s*(原|新)?第?\s*({_EDIT_NUMBER})\s*)?页"
    en_range=rf"\b(original|new)?\s*slides?\s+(\d+)(?:\s*{dash}\s*(?:(original|new)\s+)?(?:slides?\s+)?(\d+))?\b"
    def plain(expr):
        return re.sub(r"\((?!\?)", "(?:", expr)
    page=plain(cn_range)
    section=page+r"(?:\s*(?:和|、|及|与)\s*"+page+r")*"
    en_page=plain(en_range)
    en_section=en_page+r"(?:\s+(?:and|&)\s+"+en_page+r")*"
    prefix=r"(?:(?:任何|全部|所有|各页|任何一页的)|"+section+r"(?:的)?)?"
    en=r"(?:(?:original|speaker|presenter|all|the|any|existing|"+en_section+r")\s+)*notes\b"
    en+=r"(?:\s+(?:on|of|for)\s+(?:the\s+)?"+en_section+r")?"
    locked=set()
    # Resolve page coordinates only inside a protection directive. An explicit
    # new position refers to the last complete order, including an authored plan.
    plan = (case.get("edits") or []) if edits is None else edits
    final_order = next((e["order"] for e in reversed(plan) if e.get("op")=="reorder"), None)
    def scope(raw):
        result=set()
        for pattern in (cn_range,en_range):
            for match in re.finditer(pattern,raw,re.I):
                start,first,end,last=match.groups()
                start=(start or "").lower()
                if end and end.lower()!=start:
                    raise InputIssue("constraint_conflict","同一备注区间不能混用原页码和新页码。")
                lo,hi=_edit_number(first),_edit_number(last or first)
                if not 1<=lo<=hi<=len(ids):
                    raise InputIssue("constraint_conflict","备注保护页码应在原稿范围内，并按升序指定区间。")
                order=ids
                if start in ("新","new"):
                    if final_order is None or sorted(final_order)!=sorted(ids):
                        raise InputIssue("constraint_conflict","备注保护使用新页码，请提供完整重排顺序。")
                    order=final_order
                result.update(order[lo-1:hi])
        return result
    protected=r"(?:内容|文字|原文)?(?:必须|须|需|应|请|一律|全部|均|要|务必|一字){0,3}(?:"+never+r"|保持不变|保持原样|原样保留|逐字保留|不得改动|不变|照旧)"
    others=r"(?:其他|其余|其它|剩余|各|所有|全部)(?:各?页)?(?:的)?"
    target=r"(?P<pages>"+section+r")"
    guard=r"(?:"+zh+protected+r"|"+never+zh+r")"
    explicit=r"除"+target+r"(?:以)?外\s*[，,]?\s*(?:的|"+others+r")?"+guard
    permit=target+r"(?:的)?(?:(?:允许|可|可以)(?:追加|修改|更新|编辑|替换|补充|更改)"+zh+r"|"+zh+r"(?:允许|可|可以)(?:追加|修改|更新|编辑|替换|补充|更改))\s*[,，;；]\s*"+others+guard
    english=r"(?:preserve|keep|leave)\s+"+en+r"\s+(?:verbatim|intact|unchanged|untouched)\s+except\s+(?:(?:those|notes)\s+)?(?:(?:on|for)\s+)?(?P<pages>"+en_section+r")"
    def exempt(m):
        locked.update(set(ids)-scope(m["pages"]))
        return m["sep"]+"。"
    for rule in (explicit,permit,english):
        text=re.sub(r"(?P<sep>^|[。；;，,!\n！？?]|\.(?=\s))\s*(?:请)?"+rule+
                    r"(?=\s*(?:[，,。；;!\n！？?.]|$))",exempt,text,flags=re.I)
    for line in re.split(r"[，,。；;!\n！？?]|\.(?=\s|$)",text):
        line=line.strip()
        directive=(re.search(never+prefix+zh,line)
            or re.search(zh+r"(?:内容|文字|原文)?(?:必须|须|需|应|请|一律|全部|均|要|务必|一字){0,3}(?:"+never+
                         r"|保持不变|保持原样|原样保留|逐字保留|不得改动|不变|照旧)",line)
            or re.search(r"(?:原样|逐字|完整)保留"+prefix+zh,line)
            or re.search(r"\b(?:do not|don't|never)\s+(?:change|modify|edit|alter|touch|update|rewrite)\s+"+en,line,re.I)
            or re.search(r"\b(?:preserve|keep|leave)\s+"+en+r"\s+(?:verbatim|intact|unchanged|untouched)\b",line,re.I)
            or re.search(en+r"\s+(?:must|shall|should)\s+(?:remain|be kept)\s+(?:unchanged|intact|untouched)\b",line,re.I))
        if not directive:
            continue
        before=line[:directive.start()]
        after=line[directive.end():]
        lead=re.search(r"(?:"+section+r"(?:的)?|"+en_section+r")\s*$",before,re.I)
        tail=re.match(r"\s+(?:on|of|for)\s+"+en_section,after,re.I)
        segment=(lead[0] if lead else "")+directive[0]+(tail[0] if tail else "")
        positions=scope(segment)
        if positions:
            locked.update(positions)
        else:
            locked.update(ids)
    return locked


def compile_edits(brief, pages):
    page = rf"(?<!{_EDIT_DIGIT})(?:第\s*)?(?P<page>{_EDIT_NUMBER})\s*页(?:中|上)?(?:的)?\s*"
    quoted = r'["“「‘]([^"”」’\n]+)["”」’]'
    # Consume a complete notes instruction before inspecting quotes for commands.
    note=re.fullmatch(r"\s*(?:请\s*)?(?:第\s*(\d+)\s*页\s*移(?:到|至)\s*第\s*(\d+)\s*页\s*[,，;；]\s*)?"
                      r"(原|新)?第\s*(\d+)\s*页(?:的)?\s*(?:演讲者|讲者)?备注\s*"
                      r"(写入|写为|写|改为|改成|改|追加|补充|添加)\s*[:：]?\s*"
                      r"""([“‘「"'])([^\r\n“”‘’「」"']+)([”’」"'])"""
                      r"\s*(?:[,，]\s*(?:别动|不改|不要修改)正文)?[。.]?\s*",brief)
    if note:
        ids=[p["slide_id"] for p in pages]
        order=ids[:]
        ops=[]
        n=int(note[4])
        if (note[6]+note[8] not in ("“”","‘’","「」",'""',"''") or not note[7].strip()
                or not 1<=n<=len(ids) or (note[1] and not note[3]) or (not note[1] and note[3]=="新")):
            return [],brief
        if note[1]:
            start,finish=int(note[1]),int(note[2])
            if not 1<=start<=len(ids) or not 1<=finish<=len(ids):
                return [],brief
            order.insert(finish-1,order.pop(start-1))
            ops.append(dict(op="reorder",order=order))
        sid=(order if note[3]=="新" else ids)[n-1]
        old=pages[ids.index(sid)]["notes"]
        ops.append(dict(op="write_notes",slide_id=sid,target="notes",before=old,
                        mode="append" if note[5] in ("添加","追加","补充") else "replace",replacement=note[7]))
        return ops,""
    # Never execute a fragment from a malformed or conditional notes command.
    if re.search(r"备注\s*(?:写|追加|补充|添加|改[‘“「])",brief):
        return [],brief
    # Only normalize complete commands. Quoted instructions are data.
    if re.search(r'(?i)(?:示例|举例|例句|引文|仅供参考|for example|example)\s*[:：]|严禁|切忌|禁止执行|毋须|不准|勿将|请勿|\bnever\s+(?:bold|swap|move|shorten)',brief):
        return [],brief
    if re.search(r'[“「‘"\x27][^”」’"\x27\n]*(?:第\s*\d+\s*页|slide\s+\d+)\s*(?:加粗|强调|替换|移至|bold|move)',brief,re.I):
        return [],brief
    contrast=re.fullmatch(r'\s*'+page+r'(?:别|不要|勿)加粗\s*'+quoted+r'\s*[,，]\s*只加粗\s*'+quoted+r'[。.]?\s*',brief)
    if contrast:
        n=_edit_number(contrast[1])
        if not 1<=n<=len(pages) or contrast[3] in contrast[2] or contrast[2] in contrast[3]:
            return [],brief
        return [dict(op="emphasis",slide_id=pages[n-1]["slide_id"],text=contrast[3])],""
    swap=re.fullmatch(r'\s*第\s*(\d+)\s*[、和与]\s*(?:第)?(\d+)\s*页互换\s*[,，；;]\s*加粗\s*(原|新|新的)第\s*(\d+)\s*页\s*'+quoted+r'[。.]?\s*',brief)
    if swap:
        i,j,k=map(int,(swap[1],swap[2],swap[4]))
        if i==j or not all(1<=n<=len(pages) for n in (i,j,k)):
            return [],brief
        ids=[p["slide_id"] for p in pages]
        order=ids[:]
        order[i-1],order[j-1]=ids[j-1],ids[i-1]
        target=(ids if swap[3]=="原" else order)[k-1]
        return [dict(op="reorder",order=order),dict(op="emphasis",slide_id=target,text=swap[5])],""
    if re.search(r'(?:新的?|调序后(?:的)?|移动后(?:的)?|交换后(?:的)?)第\s*\d+\s*页|\bnew slide\s+\d+',brief,re.I):
        return [],brief
    patterns = [
        ("shorten", page + r"(?:将|把)?\s*" + quoted + r"\s*(?:缩短|缩写|精简|压缩|改|替换)(?:为|成)\s*" + quoted),
        ("emphasis", r"(?:加粗|强调)\s*" + page + quoted),
        ("emphasis", page + r"(?:将|把)?\s*" + quoted + r"\s*(?:加粗|强调)"),
        ("emphasis", page + r"(?:加粗|强调)\s*" + quoted),
        ("shorten", r'(?i:shorten)\s+' + quoted + r'\s+(?i:to)\s+' + quoted + r'\s+(?i:on slide)\s+(?P<page>\d+)'),
        ("emphasis", r'(?i:bold|emphasize)\s+' + quoted + r'\s+(?i:on slide)\s+(?P<page>\d+)'),
    ]
    # Parse page-first English and scoped Chinese notes before the shorter
    # patterns. The quoted material itself must never act as an instruction.
    slide = r'(?i:\b(?:on|in|for)\s+(?:original\s+)?slide\s+|(?<!\w)slide\s+)(?P<page>\d+)\b[ \t]*[,，:：]?[ \t]*'
    speaker = r"(?i:(?:in the |in )?(?:speaker |presenter )?notes?)[ \t]*[,:]?[ \t]*"
    notes = r"(?:(?:演讲者?|讲者|发言人)?备注|讲稿)(?:中|里)?(?:的)?\s*[,，:：]?\s*"
    for kind, region in (("notes", speaker), ("slide", "")):
        start = slide + region
        patterns.extend([
            ("shorten:"+kind, start + r'(?i:(?:please\s+)?(?:shorten|condense|abbreviate|compress))\s+' + quoted + r'\s+(?i:to)\s+' + quoted),
            ("emphasis:"+kind, start + r'(?i:(?:please\s+)?(?:bold|embolden|emphasi[sz]e|make bold))\s+' + quoted),
            ("emphasis:"+kind, start + r'(?i:make)\s+' + quoted + r'\s+(?i:bold)\b'),
        ])
    for kind, region in (("notes", notes), ("slide", "")):
        start = page + r"[:：,，]?\s*" + region
        patterns.extend([
            ("shorten:"+kind, start + r"(?:请)?(?:将|把)?\s*" + quoted + r"\s*(?:缩短|缩写|精简|压缩|简写|浓缩|缩)(?:为|成|至)\s*" + quoted),
            ("emphasis:"+kind, start + r"(?:请)?(?:加粗|强调)\s*" + quoted),
            ("emphasis:"+kind, start + r"(?:请)?(?:将|把)?\s*" + quoted + r"\s*(?:加粗|强调)"),
        ])
    patterns.extend([
        ("shorten:notes",r'(?i:shorten)\s+'+quoted+r'\s+(?i:to)\s+'+quoted+r'\s+(?i:in (?:the )?(?:speaker |presenter )?notes? (?:of|on|for) slide)\s+(?P<page>\d+)'),
        ("emphasis:notes", r"(?:加粗|强调)\s*"+page+notes+quoted),
    ])
    matches = []
    scoped = set()
    for op, pattern in patterns:
        for match in re.finditer(pattern, brief):
            if any(match.start() < end and match.end() > start for start, end, _ in matches):
                continue
            groups = list(match.groups())
            pos = _edit_number(groups.pop(match.re.groupindex["page"] - 1))
            if not 1 <= pos <= len(pages):
                raise InputIssue("constraint_conflict", "指定页码超出原稿范围。", page=pos)
            action, _, target = op.partition(":")
            edit = dict(op=action, slide_id=pages[pos-1]["slide_id"], text=groups[0])
            if target=="notes":
                edit["target"]="notes"
            if action=="shorten":
                edit["replacement"] = groups[1]
            start,end=match.span()
            # A leading region belongs to this command, not to body text on
            # the same page. Never consume across list items or sentences.
            prefix = re.search(
                r"(?i:(?:仅|只)?(?:在|修改|改动|改)?(?:演讲者?|讲者|发言人)?(?:备注|讲稿)(?:中|里|内)?|"
                r"(?:only[ \t]+)?in[ \t]+(?:the[ \t]+)?(?:speaker[ \t]+|presenter[ \t]+)?notes?(?:[ \t]+only)?)"
                r"[ \t]*[,，:：][ \t]*(?:将|把)?[ \t]*$",brief[:start])
            if prefix:
                edit["target"]="notes"
                start=prefix.start()
                scoped.add(start)
            suffix=re.match(r"[ \t]*[,，]?[ \t]*(?:(?:in (?:the )?)?(?:speaker |presenter )?notes?(?: only)?|(?:仅改|只改|仅限|只限)(?:演讲者?|讲者)?(?:备注|讲稿))(?![A-Za-z])(?=[ \t]*(?:[.。;；!?！？\n]|$))", brief[end:], re.I)
            if suffix and target!="notes":
                if len(matches)>0 and re.search(r"(?:only|仅改|只改|仅限|只限)",suffix.group(),re.I):
                    return [],brief
                edit["target"]="notes"
                end+=suffix.end()
            matches.append((start,end,edit))
    original = [p["slide_id"] for p in pages]
    order = original.copy()
    actions = (
        rf"(?:把|将)?第\s*({_EDIT_NUMBER})\s*页\s*(?:移到|移至|移动到|放到|放在)\s*第\s*({_EDIT_NUMBER})\s*页(?:之)?(前|后)",
        rf"(?:交换|对调)\s*第\s*({_EDIT_NUMBER})\s*页\s*(?:与|和|、)\s*第\s*({_EDIT_NUMBER})\s*页",
        r"(?i:move\s+slide\s+(\d+)\s+(before|after)\s+slide\s+(\d+))",
        r"(?i:swap\s+slides?\s+(\d+)\s+and\s+(?:slide\s+)?(\d+))",
    )
    moves = sorted((m.start(), k, m) for k, expression in enumerate(actions)
                   for m in re.finditer(expression, brief))
    for start, k, m in moves:
        if any(start < b and m.end() > a for a, b, _ in matches):
            continue
        a, b = _edit_number(m[1]), _edit_number(m[3 if k == 2 else 2])
        if a == b or not (1 <= a <= len(order) and 1 <= b <= len(order)):
            raise InputIssue("constraint_conflict", "调序需要两个不同且有效的原页码。")
        first, target = original[a-1], original[b-1]
        if k in (1, 3):
            i, j = order.index(first), order.index(target)
            order[i], order[j] = order[j], order[i]
        else:
            after = (m[2] if k == 2 else m[3]).lower() in ("后", "after")
            order.remove(first)
            order.insert(order.index(target) + int(after), first)
        matches.append((start, m.end(), dict(op="reorder", order=order.copy())))
    # A single leading notes qualifier followed by a list could apply to all
    # its members. Do not silently redirect the next member to slide text.
    active = False
    last = 0
    for start,end,edit in sorted(matches):
        if re.search(r"[。；;！!？?\n]|\.(?=\s|$)",brief[last:start]):
            active = False
        active = active or start in scoped
        if active and edit.get("target")!="notes":
            return [],brief
        last = end
    rest = brief
    for start, end, _ in sorted(matches, reverse=True):
        rest = rest[:start] + rest[end:]
    # An explicit "leave other slides alone" is compatible with local
    # edits. Never remove a negative directive referring to named content.
    remainder = []
    for phrase in re.split(r"(?:[;；!！。?？\n]|(?<!\d)\.(?=\s|$))", rest):
        clause = phrase.strip(" \t,，、:-•")
        if not clause:
            continue
        other = re.fullmatch(
            r"(?:(?:请)?(?:不要|不得|勿|请勿|禁止)(?:改动|修改|更改|变更|编辑|调整|动|改)(?:其他|其余|其它)(?:任何)?(?:页面|页|内容|部分|幻灯片|文字|对象|元素)|"
            r"(?:please\s+)?(?:do not|don't|never)\s+(?:change|alter|edit|modify|touch)\s+(?:any |the |all )?(?:other|remaining)\s+(?:slides?|pages?|text|content|objects?|elements?)|"
            r"(?:please\s+)?(?:do not|don't)\s+(?:change|alter|edit|modify|touch)\s+anything else)",clause,re.I)
        if other and not any(item.get("op")=="reorder" for _,_,item in matches):
            continue
        remainder.append(clause)
    rest = "；".join(remainder)
    if re.search(r"(?i:\b(?:if|unless|except|instead of|skip|avoid|without|mustn['’]t|don['’]t)\b)|如果|除非|暂缓|不许|无需|不能|跳过|不允许|避免|而非|不是|不应|请别|只改备注|仅限备注|讲者备注|(?:speaker|presenter) notes?|notes only", rest):
        return [], brief
    # A remaining range, target or scoped instruction may refer to a different
    # page than the match. Require an explicit operation for each original page.
    if re.search(rf"第\s*{_EDIT_NUMBER}\s*(?:页|[、,，至到和与~～-]|$|；)|\bslides?\s+\d+|第\s*$|"
                 r"(?:仅|只)(?:在|改动?|修改|限)?(?:备注|讲稿|标题)|(?:备注|讲稿)(?:中|里|内)",rest,re.I):
        return [],brief
    # Unhandled or negated instructions must never be silently applied.
    if re.search(r"不要|不得|禁止|请勿|切勿|别|不必|取消|do not|don't|\bnot\b|不\s*$", rest, re.I):
        return [], brief
    pending = re.search(r"调整|加粗|强调|改为|替换|缩短|压缩|精简|移至|移到|移动|放到|放在|交换|对调|删除|增加|插入|重排|换图|bold|shorten|move|swap|reorder|replace|delete|condense|emphasi[sz]e|insert|remove|simplify|translate|rewrite|italicize|斜体|改写|简写|翻译|调换", rest, re.I)
    return [m[2] for m in sorted(matches)], rest.strip() if pending else ""


_QUANTITY = re.compile(r"[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s*(?:%|‰|个百分点|分钟|小时|毫秒|秒|天|周|月|年|名|人|个|倍|次|万|亿|克|千克|米|厘米|毫米|[a-zA-Zμ°]+(?:/[a-zA-Zμ]+)?))?")
_NEGATION = re.compile(r"不|未|无|没有|否认|n['’]t\b|\b(?:not|never|no|without|cannot)\b", re.I)


def check_rewrite(before, after):
    """Compare the whole affected paragraph, including digits outside the match."""
    before, after = (unicodedata.normalize("NFKC", t) for t in (before, after))
    def negations(text):
        # "不同路段的铺装不同" and "路面铺装各异" share a difference predicate.
        if re.search(r"(?:不同|各异|有差异)[。！？.!?]?$",text):
            text = re.sub(r"(?:不同|各异|有差异)(?=[。！？.!?]?$)","",text)
            text = re.sub(r"^不同(?=[\u3400-\u9fff]{1,6}的)","",text)
            return (True,len(_NEGATION.findall(text)))
        return (False,len(_NEGATION.findall(text)))
    if negations(before) != negations(after):
        return "negation_changed"
    # Counting negations globally misses reassignments across adjacent findings.
    def clause_polarity(text):
        return [negations(piece)[1] for piece in re.split(r"[。！？；;!?]|(?<!\d)\.(?=\s|$)",text) if piece.strip()]
    old_flags,new_flags=clause_polarity(before),clause_polarity(after)
    if len(old_flags)==len(new_flags) and old_flags!=new_flags:
        return "negation_changed"
    def signed_association(text):
        return [m.lastindex for m in re.finditer(
            r"(正(?:向)?相关|\bpositive(?:ly)?\s+(?:correlat|associat))|"
            r"(负(?:向)?相关|\bnegative(?:ly)?\s+(?:correlat|associat))",text,re.I)]
    if signed_association(before)!=signed_association(after):
        return "comparison_direction_changed"
    # Check explicit subject/object swaps even when the same verb and counts survive.
    def pairs(text):
        return {(m[1].casefold(),m[2].casefold()) for m in re.finditer(
            r"([A-Za-z][\w-]*?|[\u3400-\u9fff]{1,10})\s*"
            r"(?:高于|低于|大于|小于|导致|引起|造成|>|<|≥|≤|"
            r"\b(?:causes?|caused|leads? to|led to|(?:is |was )?(?:higher|lower|greater|less) than)\b)"
            r"\s*([\w-]+)",text,re.I)}
    original=pairs(before)
    if any(a!=b and (b,a) in original and (a,b) not in original for a,b in pairs(after)):
        return "comparison_direction_changed"
    def quantities(text):
        return [re.sub(r"\s+", "", value) for value in _QUANTITY.findall(text)]
    if quantities(before) != quantities(after):
        return "quantity_or_unit_changed"
    patterns = (r"上升|升至|升高|增加|增长|提高|提升|高于|大于|超过|增加至|≥|>|↑|\b(?:increas\w*|rose|higher|greater)\b",
                r"下降|降至|降低|减少|减小|低于|小于|不足|≤|<|↓|\b(?:decreas\w*|fell|lower|less)\b")
    def trends(text):
        return [m.lastindex for m in re.finditer("|".join(f"({p})" for p in patterns), text, re.I)]
    if trends(before) != trends(after):
        return "comparison_direction_changed"
    # Keep strict vs inclusive bounds, even when both point the same way.
    def bounds(text):
        normalized=text.replace("<=","≤").replace(">=","≥")
        return re.findall(r"[≤≥<>≈≠=](?=\s*[+−-]?(?:\d|\.\d))",normalized)
    if bounds(before)!=bounds(after):
        return "comparison_direction_changed"
    def estimates(text):
        return len(re.findall(r"\b(?:approximately|roughly|about|around|approx\.?)\s*(?=[+−-]?\d)"
                              r"|(?:大约|约为|约)\s*(?=[+−-]?\d)",text,re.I))
    if estimates(before)!=estimates(after):
        return "modality_changed"
    # When the same named groups remain, compare their individual trends.
    def assignments(text):
        marks={}
        for m in re.finditer(r"(?:\b([A-Za-z][A-Za-z0-9_-]*)\s+(increased|rose|decreased|fell)\b"
                             r"|([甲乙丙丁戊己庚辛壬癸A-Z]组)\s*(上升|升高|增加|降低|下降|减少))",text,re.I):
            key=(m[1] or m[3]).casefold()
            marks.setdefault(key,[]).append((m[2] or m[4]).casefold() in
                                             ("increased","rose","上升","升高","增加"))
        return marks
    first,last=assignments(before),assignments(after)
    if any(first[k]!=last[k] for k in first.keys() & last.keys()):
        return "comparison_direction_changed"
    for pattern in (r"模拟|仿真|\bsimulat(?:ion|ions|ed|ing)\b",
                    r"估计|估算|预测|预估|\b(?:estimate[ds]?|estimation|predict(?:ed|ion|s)?|projected)\b",
                    r"初步|预备性|\bpreliminary\b"):
        if bool(re.search(pattern,before,re.I)) != bool(re.search(pattern,after,re.I)):
            return "scope_changed"
    # Temporary effects must not become unqualified or persistent effects.
    for pattern in (r"短期|暂时|短暂|一过性|\b(?:temporary|temporarily|transient|short[- ]term)\b",
                    r"长期|持久|永久|\b(?:permanent|persist(?:ent|ently)|long[- ]term)\b"):
        if len(re.findall(pattern,before,re.I)) != len(re.findall(pattern,after,re.I)):
            return "scope_changed"
    # Treat association, intervention, uncertainty and scope as distinct commitments.
    for tag, pattern in (
        ("causality",r"相关|关联|伴随|\b(?:associat\w*|correlat\w*|linked|linkage)\b"),
        ("causality",r"导致|造成|引起|促使|引发|因果|归因于|\b(?:caus\w*|leads? to|led to|results? in|resulted in|drives?|induces?)\b"),
        ("modality",r"可能|或许|尚待|倾向|提示|推测|有望|似乎|\b(?:may|might|could|appears?|suggests?|possibly|potentially|likely|tentative)\b"),
        ("scope",r"仅限|只在|仅|限于|条件下|除非|如果|前提下|亚组|\b(?:only|unless|if|when|under|among|subgroup|except|restricted to)\b"),
        ("significance",r"显著|统计学意义|\bsignifican\w*\b")):
        if len(re.findall(pattern,before,re.I)) != len(re.findall(pattern,after,re.I)):
            return tag + "_changed"
    return None

_LABELS = {
    "method": ("研究方法", "Methods", "哪些对象参加了研究，观察持续了多久？"),
    "result": ("研究结果", "Results", "比较起点和终点时，分母与观察窗口是否一致？"),
    "limit": ("研究局限", "Limitations", "哪些条件限制了结论的适用范围？"),
    "context": ("研究问题", "Research question", "这项研究试图回答什么问题？"),
    "decision": ("后续研究", "Next steps", "还需要哪些证据才能作出决定？"),
    "conclusion": ("研究结论", "Conclusion", "哪些结论能从现有数据中直接得出？"),
}


def template_plan(candidates, constraints, brief, classify, heading=None):
    """Prefer a requested cover and named sections. Keep each body tied to its source."""
    cover = bool(re.search(r"封面|\b(?:cover|title slide)\b", brief, re.I)) and not re.search(
        r"(?:无|省略|不要|不含|不加)封面|(?:no|without) (?:a )?cover", brief, re.I)
    count = int(constraints.get("slide_count") or min(len(candidates) + int(cover and bool(heading)), 10))
    roles = {"方法": "method", "结果": "result", "局限": "limit", "限制": "limit",
             "结论": "conclusion", "背景": "context", "问题": "context",
             "methods": "method", "results": "result", "limitations": "limit", "conclusion": "conclusion"}
    requested = list(dict.fromkeys(roles[m.group().lower()] for m in
        re.finditer("|".join(roles), brief, re.I)))
    pool, seen = [], set()
    for s in candidates:
        text = s["claim"]
        if text in seen:
            continue
        seen.add(text)
        role = classify(text)
        if re.search(r"局限|没有设置|无法确定|未设置|不能推断|无法推断|未纳入|缺乏|no control|without a control", text, re.I):
            role = "limit"
        elif role == "context" and re.search(r"参加|纳入|招募|随机|分组|调查|participants|enrolled|randomized", text, re.I):
            role = "method"
        elif re.match(r"(?:结论|conclusion)", text, re.I):
            role = "conclusion"
        pool.append((role, s))
    plan = []
    if cover and (heading or pool):
        if heading:
            text = re.sub(r"^#{1,6}\s+", "", heading["text"]).strip()
            first = {"claim": text, "evidence": {"quote": text, "locator": heading["locator"]}}
        else:
            _, first = pool.pop(0)
        first.update(kind="cover", notes="先说明研究要回答的问题，再介绍证据。")
        plan.append(first)
    labels = {}
    while pool and len(plan) < count:
        slot = len(plan) - int(cover)
        preferred = requested[slot] if slot < len(requested) else None
        idx = next((i for i, (r, _) in enumerate(pool) if r == preferred), 0)
        role, item = pool.pop(idx)
        zh, en, cue = _LABELS[role]
        sentence = item["claim"]
        label = zh if re.search(r"[\u3400-\u9fff]", sentence) else en
        labels[label] = labels.get(label, 0) + 1
        if labels[label] > 1:
            label += " " + str(labels[label])
        item.update(kind=role, section_heading=label, bullets=[sentence], notes=cue)
        plan.append(item)
    return plan


_DECK_REFERENCE = re.compile(
    r"(?:第\s*\d+\s*页|(?:[图表]|\b(?:fig(?:ure)?s?|tab(?:le)?s?|slides?)\.?)"
    r"\s*[Ss]?\d+(?:[.-]\d+)*(?:[a-zA-Z](?![a-zA-Z]))?)", re.I)


def _migration_quantities(text):
    """Skip labels without shifting offsets into the original paragraph."""
    masked = _DECK_REFERENCE.sub(lambda m: "\ufffc" * len(m.group()), text)
    return _QUANTITY.finditer(masked)


def _migration_evidence(text, sources):
    """Match the source slice, tolerating only the width of horizontal spacing.

    A material reader may collapse repeated spaces. Never remove a separator,
    fold case or convert symbols. Prefer a literal hit in any document.
    """
    text = text.strip()
    if not text:
        return None
    for src in sources:
        found = _exact_match(text, src, src["blocks"], narrative=True)
        if found:
            return dict(found, match="exact")
    fields = re.split(r"[^\S\r\n\v\f]+", text)
    if len(fields)<2:
        return None
    pattern = re.compile(r"[^\S\r\n\v\f]+".join(map(re.escape,fields)))
    for src in sources:
        for block in src["blocks"]:
            for hit in pattern.finditer(block["text"]):
                # Anchor the actual material substring, never infer char_end
                # from the uncollapsed PowerPoint text.
                found = _exact_match(hit.group(),src,[block],narrative=True)
                if found:
                    return dict(found,match="horizontal_spacing",slide_text=text)
    return None


def migrate(source, materials, constraints, work_dir):
    """Rebuild a simple source deck on a different master without paraphrasing."""
    from pptx.enum.shapes import PP_PLACEHOLDER as PH
    path = Path(source)
    if not path.is_file():
        raise InputIssue("missing_input:starting_deck", "指定的原稿不存在。")
    prs = pptxout._read_presentation(path)
    source_id = f"S{len(materials['sources']) + 1}"
    blocks, slides, warnings, pages = [], [], [], []
    report = dict(source=path.name, sha256=sha256_file(path), pages=pages, warnings=warnings,
                  scope="原稿逐页转录。独立材料核对只覆盖正文的逐字匹配，不核实图像和讲稿的科研结论。")
    if constraints.get("slide_count") and str(len(prs.slides)) != str(constraints["slide_count"]):
        warnings.append({"issue": "retained_original_page_count", "actual": len(prs.slides)})
    positions = {s.slide_id:i for i,s in enumerate(prs.slides,1)}
    for pos, page in enumerate(prs.slides, 1):
        locator = f"{source_id}:p{pos}#b01"
        title_shape = page.shapes.title
        body, frames, rich = [], [], []
        row = dict(page=pos, slide_id=page.slide_id, locator=locator, material_matches=[])
        pages.append(row)
        def warn(reason, **details):
            warnings.append(dict(page=pos, issue=reason, **details))
        if page._element.xpath("./p:timing|./p:transition"):
            warn("animation_or_transition_not_transferred")
        for shape in page.shapes:
            if shape.is_placeholder and shape.placeholder_format.type in (PH.SLIDE_NUMBER, PH.FOOTER, PH.DATE):
                continue
            if shape.has_text_frame:
                for n,p in enumerate(shape.text_frame.paragraphs,1):
                    parts = pptxout._scientific_runs(p)
                    if parts:
                        rich.append(dict(source_id=shape.shape_id,source_paragraph=n,paragraph=p.text,parts=parts))
            if title_shape is not None and shape.shape_id == title_shape.shape_id:
                continue
            if shape.has_table:
                from .native_frames import table_link_targets
                targets=table_link_targets(shape)
                if targets is None:
                    warn("linked_table_needs_review",shape=shape.name)
                else:
                    frames.append(dict(kind="table",table_links=targets,id=shape.shape_id,left=shape.left,xml=shape._element.xml,
                                       cells=[[c.text for c in r.cells] for r in shape.table.rows]))
            elif shape.has_chart:
                from .native_frames import extract_chart
                item = extract_chart(shape)
                if item:
                    frames.append(item)
                else:
                    warn("unmapped_chart",shape=shape.name)
            elif shape.has_text_frame and shape.text.strip():
                body.append(shape.text)
            elif shape._element.tag != pptxout.qn("p:pic") and not shape.is_placeholder:
                warn("unmapped_object", shape=shape.name)
        title = title_shape.text if title_shape is not None else ""
        if not title.strip():
            if not body:
                raise InputIssue("missing_input:claims", "原页缺少可迁移文字，请单独指定页面内容。", page=pos)
            title = body.pop(0)
            row["title_from_first_text_frame"] = True
        if title in body:
            warn("duplicate_title_in_body")
        for frame_no, frame in enumerate(body or [title], 1):
            # PowerPoint separates paragraphs with LF and manual breaks with VT.
            # Keep source text intact for slide evidence and link reconstruction.
            for para_no, paragraph in enumerate(frame.split("\n"), 1):
                if not paragraph.strip():
                    continue
                found = _migration_evidence(paragraph,materials["sources"])
                location = dict(frame=frame_no, paragraph=para_no)
                row["material_matches"].append(dict(found, **location) if found and found["checked"] else None)
                if materials["sources"] and not row["material_matches"][-1]:
                    warn("no_exact_material_match", text=paragraph, **location)
        text = "\n".join([title, *body])
        blocks.append(dict(kind="slide_text", page=pos, idx=1, text=text, locator=locator,
                           slide_id=page.slide_id, original_title=title_shape.text if title_shape is not None else ""))
        note = page.notes_slide.notes_text_frame if page.has_notes_slide else None
        row["notes_from_source"] = bool(note and note.text)
        cover = title_shape is not None and title_shape.placeholder_format.type == PH.CENTER_TITLE
        measurements = {}
        for paragraph in body:
            for m in _migration_quantities(paragraph):
                unit = re.sub(r"^[+−\d,.\s-]+", "", m.group())
                if unit and unit.lower() not in {"and", "or", "to", "vs", "of", "in", "for"}:
                    # The question compares readings, not the spacing inherited
                    # from different source text frames.
                    measurements.setdefault(unit, []).append(" ".join(m.group().split()))
        pair = next((values for values in measurements.values() if len(values) == 2), None)
        if pair and pair[0] != pair[1]:
            question = f"{pair[0]}与{pair[1]}分别对应哪种条件，能否直接比较？"
        elif pair:
            question = f"两项读数同为 {pair[0]}，测量精度和观察条件是否一致？"
        elif frames:
            question = "图表中的各组如何定义，横纵轴或表头采用什么单位？"
        elif re.search(r"不能|仅|局限|缺乏|未知|无法", text):
            question = f"根据“{title}”，哪些情形尚未得到验证？"
        elif cover:
            question = f"“{title}”要回答什么问题？"
        else:
            question = f"“{title}”依赖哪些观察条件？"
        spec = dict(claim=title, bullets=body, question=question, kind="cover" if cover else "content",
                    notes=note.text if note is not None else "", evidence=dict(
                        locator=locator, source_id=source_id, page=pos, quote=text,
                        char_start=0, char_end=len(text)))
        from .native_frames import read_navigation,external_text_links
        if rich:
            row["scientific_runs"] = spec["scientific_runs"] = rich
        external=external_text_links(page,warn)
        if external:
            spec["external_text_links"]=external
        links = read_navigation(page,positions,warn)
        if links:
            spec["navigation"] = links
        if frames:
            spec["data_frames"] = sorted(frames, key=lambda a:a["left"] or 0)
        pictures = sorted(pptxout._pictures(page.shapes),
                          key=lambda pic: (pic.left or 0, pic.top or 0, pic.shape_id))
        selected = []
        for shape in pictures:
            try:
                if shape.rotation or any([shape.crop_left, shape.crop_right, shape.crop_top, shape.crop_bottom]):
                    warn("cropped_or_rotated_picture_needs_review", shape=shape.name)
                    continue
                image = shape.image
                width, height = image.size
                digest = hashlib.sha256(image.blob).hexdigest()
                target = Path(work_dir) / "original-media" / (digest + "." + image.ext)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(image.blob)
                alt = shape._element.xpath("./p:nvPicPr/p:cNvPr/@descr")
                selected.append(dict(sha256=digest, shape_id=shape.shape_id, name=shape.name,
                                     alt=alt[0] if alt else "", width=width, height=height, src=str(target.resolve())))
            except (KeyError, ValueError, AttributeError, OSError):
                warn("unreadable_picture", shape=shape.name)
        if selected:
            row["pictures"] = [{k:v for k,v in item.items() if k != "src"} for item in selected]
            if len(selected) == 1:
                row["picture"] = row["pictures"][0]
                spec["original_picture"] = selected[0]
            else:
                spec["original_pictures"] = selected
        slides.append(spec)
    materials["sources"].append(dict(source_id=source_id, kind="pptx", path=path.name, ext=".pptx",
        sha256=report["sha256"], size=path.stat().st_size, blocks=blocks, pages=[],
        char_count=sum(len(b["text"]) for b in blocks)))
    materials["warnings"] = [w for w in materials["warnings"] if w["issue"] != "no_readable_material"]
    return dict(slides=slides, migration=report)


def original_picture(slide):
    if slide.get("original_pictures"):
        slide["figures"] = [dict({k:v for k,v in item.items() if k != "src"}, locator=slide["evidence"]["locator"])
                            for item in slide["original_pictures"]]
        return slide["original_pictures"]
    image = slide.get("original_picture")
    if image:
        slide["figure"] = {k: v for k, v in image.items() if k != "src"}
        slide["figure"]["locator"] = slide["evidence"]["locator"]
    return image


def verify_transfer(native, spec, report):
    """Check the reopened deck against source-derived content and recorded slot choices."""
    migration = spec["migration"]
    for page, row, original, layout in zip(native.slides, migration["pages"], spec["slides"], report["slides"]):
        frames = [f.text for _, _, f in pptxout.native_text_frames(page.shapes)]
        expected = [original["claim"], *original["bullets"]]
        note = page.notes_slide.notes_text_frame if page.has_notes_slide else None
        checks = dict(text=all(any(line in value for value in frames) for line in expected),
                      notes=bool(note and original["notes"] in note.text),
                      requested_layout=not layout["requested_layout"] or page.slide_layout.name == layout["requested_layout"])
        if row.get("pictures"):
            pictures = {s.shape_id:s for s in pptxout._pictures(page.shapes)}
            slots = {s["original_id"]:s for s in layout["filled"] if s.get("field")=="image" and "original_id" in s}
            for image in row["pictures"]:
                placed = slots.get(image["shape_id"], {})
                pic = pictures.get(placed.get("shape_id"))
                good = bool(pic is not None and hashlib.sha256(pic.image.blob).hexdigest()==image["sha256"]
                            and not any([pic.crop_left,pic.crop_right,pic.crop_top,pic.crop_bottom])
                            and pic.height and abs((pic.width/pic.height)/(image["width"]/image["height"])-1)<.0005
                            and (not pic.is_placeholder or pic.placeholder_format.idx==placed["idx"]))
                checks[f"picture_{image['shape_id']}"] = good
                image.update(saved_id=placed.get("shape_id"), idx=placed.get("idx"), checked=good)
            checks["original_picture"] = len(pictures)==len(row["pictures"]) and all(
                item["checked"] for item in row["pictures"])
            original["placed_pictures"] = row["pictures"]
        for n,record in enumerate(original.get("scientific_runs",[])):
            shape = next((s for s in page.shapes if s.shape_id==record.get("saved_id")),None)
            matches = False
            if shape is not None and shape.has_text_frame:
                para = shape.text_frame.paragraphs[record["saved_paragraph"]-1]
                matches = para.text==record["paragraph"] and pptxout._scientific_runs(para)==record["parts"]
            checks[f"scientific_runs_{n}"] = record["checked"] = matches
        from .native_frames import verify_text_link
        for idx,link in enumerate(original.get("external_text_links",[])):
            checks[f"external_text_link_{idx}"]=link["checked"]=verify_text_link(page,link)
        for link in original.get("navigation", []):
            owner = next((s for s in page.shapes if s.shape_id==link.get("saved_id")), None)
            actual = owner.click_action.target_slide if owner is not None else None
            ok = actual is not None and actual.slide_id==native.slides[link["target_page"]-1].slide_id
            checks[f"navigation_{link['shape_id']}"] = link["checked"] = ok
        for obj in original.get("data_frames", []):
            saved = next((a for a in page.shapes if a.shape_id == obj.get("saved_id")), None)
            if obj["kind"]=="chart":
                checks[f"chart_{obj['id']}"] = bool(saved is not None and saved.has_chart and
                    hashlib.sha256(saved.chart.part.blob).hexdigest()==obj["chart_sha256"] and
                    hashlib.sha256(saved.chart.part.chart_workbook.xlsx_part.blob).hexdigest()==obj["book_sha256"])
                for key in ("xml","chart","book"):
                    obj.pop(key,None)
                continue
            checks[f"{obj['kind']}_{obj['id']}"] = bool(saved is not None and saved.has_table and not obj.get("overflow") and
                [[c.text for c in r.cells] for r in saved.table.rows]==obj["cells"])
            if obj.get("table_links"):
                from .native_frames import table_link_targets
                checks[f"table_links_{obj['id']}"] = bool(saved is not None and saved.has_table and
                    table_link_targets(saved)==obj["table_links"])
            obj.pop("xml",None)
        row["saved_checks"] = checks
        if not all(checks.values()):
            migration["warnings"].append(dict(page=row["page"], issue="transfer_mismatch",
                                               fields=[k for k, v in checks.items() if not v]))


def handle_partial_geometry(native, path, report):
    """Office treats a position-only layout transform as a zero-size title box."""
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    changed = False
    for page, row in zip(native.slides, report["slides"]):
        # When the last full-width punctuation misses a line by less than one
        # default inset, free that space without changing font or geometry.
        defaults = page.slide_layout.slide_master._element.xpath(".//p:bodyStyle/a:lvl1pPr")
        for slot in page.placeholders:
            if not defaults or not slot.has_text_frame or not slot.width or slot.placeholder_format.type not in (
                    pptxout.PH.BODY, pptxout.PH.OBJECT):
                continue
            base = page.slide_layout.placeholders.get(idx=slot.placeholder_format.idx)
            sizes = (base._element.xpath("./p:txBody/a:lstStyle/a:lvl1pPr/a:defRPr/@sz")
                     if base is not None else []) or defaults[0].xpath("./*[local-name()='defRPr']/@sz")
            if not sizes:
                continue
            frame = slot.text_frame
            free = slot.width.pt - frame.margin_left.pt - frame.margin_right.pt - int(defaults[0].get("marL",0))/12700
            size = int(sizes[0])/100
            for p in frame.paragraphs:
                # Reserve a second line for a short final measurement when the
                # existing column is wide enough for digits but not punctuation.
                tail = re.fullmatch(r"([\u3400-\u9fff]{3,})([−+-]?\d+(?:\.\d+)?)([\u3400-\u9fff%°℃]{1,3}[。！？])", p.text)
                if tail and len(frame.paragraphs)==1 and slot.height and slot.height.pt > size*3:
                    prefix = len(tail[1])*size
                    suffix = (len(tail[2])*.48 + len(tail[3]))*size
                    if suffix < prefix and 0 < prefix+suffix-free < size*1.15:
                        inset = frame.margin_right.pt + free - prefix - size*.25
                        row.setdefault("adjustments", []).append(dict(idx=slot.placeholder_format.idx,
                            reason="keep_measurement_together", old_right_pt=frame.margin_right.pt,
                            new_right_pt=round(inset,2)))
                        frame.margin_right = pptxout.Pt(inset)
                        changed = True
                        break
                if not re.fullmatch(r"[\u3400-\u9fff，、；：]+[。！？]", p.text):
                    continue
                overflow = len(p.text)*size - free
                if 0 < overflow <= frame.margin_right.pt:
                    row.setdefault("adjustments", []).append(dict(idx=slot.placeholder_format.idx,
                        reason="avoid_orphan_punctuation", old_right_pt=frame.margin_right.pt, new_right_pt=0))
                    frame.margin_right = 0
                    changed = True
                    break
        title = page.shapes.title
        if title is None:
            continue
        base = page.slide_layout.placeholders.get(idx=title.placeholder_format.idx)
        if base is not None and base._element.xpath("./p:spPr/a:xfrm[a:off and not(a:ext)]"):
            title.text_frame.word_wrap = False
            title.text_frame.vertical_anchor = MSO_ANCHOR.TOP
            # Office can position the CJK ascenders above the slide when the
            # inherited transform has a zero top offset but no explicit extent.
            offset = (title.top or 0) / 12700
            old_margin = title.text_frame.margin_top.pt
            if offset + old_margin < 20:
                title.text_frame.margin_top = pptxout.Pt(20-offset)
                row.setdefault("adjustments",[]).append(dict(idx=title.placeholder_format.idx,
                    reason="position_only_title_ascent",old_top_pt=old_margin,new_top_pt=20-offset))
            for paragraph in title.text_frame.paragraphs:
                paragraph.alignment = PP_ALIGN.LEFT
            row["fallbacks"].append(dict(field="title", reason="position_only_layout_transform",
                                         action="top_left_no_wrap"))
            changed = True
    if changed:
        native.save(path)
        return pptxout._read_presentation(path)
    return native


def _face(s):
    return re.sub(r"[^a-z0-9]", "", s.split("+")[-1].casefold())


def _installed_faces():
    try:
        import winreg
    except ImportError:
        return None
    names = set()
    for root in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root,r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts") as k:
                for i in range(winreg.QueryInfoKey(k)[1]):
                    names.add(_face(winreg.EnumValue(k,i)[0].split("(")[0]))
        except OSError:
            continue
    return sorted(names) or None


def _hans_family(face):
    """Compare PDF PostScript family names to their common theme aliases."""
    value = re.sub(r"[\s_-]", "", (face or "").split("+")[-1].casefold())
    value = re.sub(r"(?:bolditalic|bold|italic|regular|psmt)$", "", value)
    return {"微软雅黑": "microsoftyahei", "微软雅黑light": "microsoftyaheilight",
            "宋体": "simsun", "黑体": "simhei", "等线": "dengxian",
            "仿宋": "fangsong", "楷体": "kaiti"}.get(value, value)


def delivery_issue(mode, reports, checks):
    """Keep page-level recovery separate from a verified template or picture."""
    audit = checks.get("pdf",{}).get("native_text_audit",[])
    ppt = checks.setdefault("pptx",{}).setdefault("checks",{})
    problems = []
    if mode == "template":
        installed = _installed_faces()
        for row in reports.get("template_report",{}).get("slides",[]):
            page = row["slide"]
            errors = [e for e in row.get("fallbacks",[]) if e.get("reason") in {
                "requested_layout_missing","no_picture_placeholder","no_compatible_placeholder",
                "missing_content_slot","table_exceeds_slot","no_unique_link_source"}]
            row["requested_layout_used"] = not row.get("requested_layout") or row["layout"]==row["requested_layout"]
            row["required_placeholders_inherited"] = not any(e["field"]!="layout" for e in errors)
            row["release_issues"] = list(errors)
            if row.get("interval_chart") and not row["interval_chart"].get("verified"):
                row["release_issues"].append(dict(reason="interval_chart_unverified"))
            if not row["requested_layout_used"] and not errors:
                row["release_issues"].append(dict(reason="requested_layout_missing"))
            if page<=len(audit):
                a = audit[page-1]
                fonts = a.get("pdf_fonts",[])
                row["font_check"] = []
                for field in ("major_latin","minor_latin"):
                    face = row.get("theme",{}).get(field)
                    if not face or not _face(face):
                        continue
                    seen = [s for s in fonts if _face(s).startswith(_face(face))]
                    match = next((s for s in installed or [] if s.startswith(_face(face))),None)
                    row["font_check"].append(dict(field=field,requested=face,system_match=match,
                        pdf_match=seen,pdf_fonts=fonts))
                    if installed and not match and not seen:
                        row["release_issues"].append(dict(reason="font_substitution",field=field,requested=face))
                for sample in a.get("hans_fonts", []):
                    expected = _hans_family(sample["requested"])
                    actual = sample["pdf_fonts"]
                    reason = None
                    if not actual or not expected:
                        reason = "font_unconfirmed"
                    elif any(_hans_family(font) != expected for font in actual):
                        reason = "font_substitution"
                    row["font_check"].append(dict(sample, status=reason or "matched"))
                    if reason:
                        row["release_issues"].append(dict(sample, reason=reason))
                for k in ("orphan_punctuation","geometry_issues"):
                    if a.get(k):
                        row["release_issues"].append(dict(reason=k,detail=a[k]))
            if row["release_issues"]:
                problems.append(dict(page=page,items=row["release_issues"]))
        ppt["template_fidelity"] = not problems
    elif mode == "edit":
        for item in reports.get("edit_log",{}).get("picture_replacements",[]):
            row = next((r for r in audit if r["slide_id"]==item["slide_id"]),None)
            x,y,w,h = item["bounds_pt"]
            def covered(box):
                left,top,right,bottom = box
                overlap = max(0,min(x+w,right)-max(x,left))*max(0,min(y+h,bottom)-max(y,top))
                return w*h>0 and overlap >= .94*w*h and overlap >= .90*(right-left)*(bottom-top)
            item["pdf_bounds_verified"] = bool(row and any(covered(b) for b in row["image_boxes"]))
            if not item["pdf_bounds_verified"]:
                problems.append(dict(slide_id=item["slide_id"],shape=item["shape"],reason="image_bounds_unverified"))
        ppt["replacement_images_present"] = not problems
    if problems:
        return InputIssue("constraint_conflict","模板继承或换图显示未通过核查，详见逐页记录。",pages=problems)


def _check_interval(page, record, spans):
    """Compare the source-derived marks, actual chart cache, worksheet and visible PDF labels."""
    from decimal import Decimal
    from io import BytesIO
    from zipfile import ZipFile
    from lxml import etree
    from .native_frames import address
    def numeric(value):
        return Decimal(str(value).replace("−","-"))
    entry = record["interval_chart"]
    chart = next((sh.chart for sh in page.shapes if sh.has_chart and sh.shape_id==entry["shape_id"]),None)
    if chart is None:
        entry["verified"] = False
        return
    src = entry["source"]
    fields = [("lower","upper"),("estimate",)]
    x,y,w,h = entry["bounds_pt"]
    texts = [sp["text"] for sp in spans if x-2<=(sp["bbox"][0]+sp["bbox"][2])/2<=x+w+2 and
             y-2<=(sp["bbox"][1]+sp["bbox"][3])/2<=y+h+2]
    entry["visible_labels"] = texts
    part = chart.part
    book = part.chart_workbook.xlsx_part.blob
    with ZipFile(BytesIO(book)) as z:
        sheet = etree.fromstring(z.read("xl/worksheets/sheet1.xml"))
        cells = {c.get("r"):c.findtext("{*}v") for c in sheet.findall(".//{*}c")}
    checks = entry["checks"] = dict(chart=hashlib.sha256(part.blob).hexdigest()==entry["chart_sha256"],
                                      workbook=hashlib.sha256(book).hexdigest()==entry["workbook_sha256"])
    series = part._element.xpath(".//c:scatterChart/c:ser")
    marks = entry["marks"] = {}
    for ser,keys in zip(series[1:],fields):
        cached = ser.xpath("./c:xVal//c:pt/c:v/text()")
        for i,key in enumerate(keys):
            cell = address(ser,"xVal",i)
            marks[key] = dict(cell=cell,original=src[key],cached=cached[i],workbook=cells.get(cell))
            checks[key] = numeric(src[key])==numeric(cached[i])==numeric(cells.get(cell))
    checks["zero_line"] = len(series)==3 and series[0].xpath("./c:xVal//c:pt/c:v/text()")==["0","0"]
    checks["source_marks"] = set(marks)=={"lower","upper","estimate"}
    labels = [src["zero_label"],src["lower"],src["upper"],src["estimate"]+" "+src["unit"]]
    def compact(s):
        return "".join(s.split()).replace("−","-")
    checks["pdf_labels"] = all(compact(t) in compact("".join(texts)) for t in [*labels,src["axis_caption"]])
    checks["pptx_labels"] = part._element.xpath(".//c:scatterChart//c:dLbl//a:t/text()")==labels
    entry["verified"] = all(checks.values())


def verify_pdf(native, pdf_path, *, template_rows=None):
    """Flag likely clipped text or missing glyphs, including runs split by emphasis."""
    import pymupdf
    def canonical(value):
        return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value))
    rows = []
    with pymupdf.open(pdf_path) as pdf:
        for pos, (page, rendered) in enumerate(zip(native.slides, pdf), 1):
            # PowerPoint may add invisible, overlapping link labels to its PDF.
            # Exclude them both from clipping checks and from evidence of visible text.
            blocks=rendered.get_text("dict",flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"]
            lines=[[s for s in line["spans"] if s.get("alpha",255)>0 and
                    s.get("char_flags",16) & 24] for b in blocks for line in b.get("lines",[])]
            visible_lines=["".join(s["text"] for s in line) for line in lines]
            text=canonical("".join(visible_lines))
            missing = []
            required_counts = {}
            for name, cell, frame in pptxout.native_text_frames(page.shapes):
                for paragraph in frame.paragraphs:
                    if paragraph._p.xpath("./a:fld"):
                        continue  # PowerPoint refreshes cached slide numbers and dates.
                    expected=canonical(paragraph.text)
                    if not expected:
                        continue
                    required_counts[expected]=required_counts.get(expected,0)+1
                    rendered_count=text.count(expected)
                    if rendered_count<required_counts[expected]:
                        missing.append(dict(shape=name,cell=cell,text=paragraph.text,
                                            expected_occurrence=required_counts[expected],rendered_count=rendered_count))
            punctuation = [line.strip() for line in visible_lines
                           if re.fullmatch(r"[，。！？；、]+", line.strip())]
            spans = [s for line in lines for s in line if s["text"].strip()]
            boxes = [pymupdf.Rect(s["bbox"]) for s in spans]
            issues = []
            bounds = rendered.rect + (-1,-1,1,1)
            for i,b in enumerate(boxes):
                if not bounds.contains(b):
                    issues.append(dict(reason="outside_page",text=spans[i]["text"],bounds=list(b)))
                for j in range(i):
                    other = boxes[j]
                    if (b & other).get_area() > .45*min(b.get_area(),other.get_area()):
                        issues.append(dict(reason="overlap",texts=[spans[i]["text"],spans[j]["text"]],
                                           bounds=[list(b),list(other)]))
            rows.append(dict(page=pos, slide_id=page.slide_id, missing=missing,
                             image_boxes=[list(im["bbox"]) for im in rendered.get_image_info()],
                             pdf_fonts=sorted({s["font"] for s in spans}),geometry_issues=issues,
                             orphan_punctuation=punctuation))
            if template_rows and pos <= len(template_rows):
                # Match each placeholder separately. A correctly rendered body
                # cannot validate an unrelated title that used a fallback font.
                if template_rows[pos-1].get("interval_chart"):
                    _check_interval(page,template_rows[pos-1],spans)
                samples = rows[-1]["hans_fonts"] = []
                for entry in template_rows[pos-1].get("filled", []):
                    info = entry.get("hans")
                    if not info:
                        continue
                    slot = page.placeholders[entry["idx"]]
                    box = pptxout._bounds(slot)
                    letters, faces = [], []
                    for sp, bounds in zip(spans, boxes):
                        if None not in box:
                            x, y, w, h = box
                            cx, cy = (bounds.x0+bounds.x1)/2, (bounds.y0+bounds.y1)/2
                            if not (x-2 <= cx <= x+w+2 and y-2 <= cy <= y+h+2):
                                continue
                        chars = re.findall(r"[\u3400-\u9fff]", sp["text"])
                        letters.extend(chars)
                        faces.extend([sp["font"]] * len(chars))
                    content = "".join(letters)
                    start = 0
                    for n in info["paragraphs"]:
                        original = slot.text_frame.paragraphs[n-1].text
                        key = "".join(re.findall(r"[\u3400-\u9fff]", original))
                        offset = content.find(key, start)
                        seen = []
                        if offset >= 0:
                            start = offset + len(key)
                            seen = sorted(set(faces[offset:start]))
                        samples.append(dict(field=info["source"], role=entry["field"], idx=entry["idx"],
                                            paragraph=n, text=original, requested=info["requested"], pdf_fonts=seen))
    return rows


def _native_objects(shapes):
    """Expose paragraph coordinates, table cells, embedded picture and chart parts."""
    from lxml import etree
    for shape in shapes:
        ident = dict(shape_id=shape.shape_id, shape=shape.name)
        if hasattr(shape, "shapes"):
            yield from _native_objects(shape.shapes)
        elif shape._element.tag == pptxout.qn("p:pic"):
            try:
                digest = hashlib.sha256(shape.image.blob).hexdigest()
            except (ValueError, KeyError, OSError, AttributeError):
                digest = None
            yield dict(ident, kind="picture", sha256=digest)
        elif shape.has_chart:
            try:
                part = shape.chart.part
                xml = etree.fromstring(part.blob)
                data = []
                for node in xml.findall(".//"+pptxout.qn("c:ser")):
                    def points(local):
                        return [v.text for v in node.findall(".//"+pptxout.qn("c:"+local)+"//"+pptxout.qn("c:v"))]
                    def indexed(local):
                        return {pt.get("idx"):pt.findtext(pptxout.qn("c:v"))
                                for pt in node.findall(".//"+pptxout.qn("c:"+local)+"//"+pptxout.qn("c:pt"))}
                    category = indexed("cat")
                    data.append(dict(name=points("tx"), categories=points("cat"), values=points("val"),
                                     x=points("xVal"), y=points("yVal"), points=[
                                         dict(index=idx, category=category.get(idx), value=value)
                                         for idx, value in indexed("val").items()]))
                workbooks = [dict(part=str(r.target_part.partname), sha256=hashlib.sha256(r.target_part.blob).hexdigest())
                             for r in part.rels.values() if not r.is_external and r.reltype.endswith("/package")]
                axes=[]
                for axis in xml.findall(".//"+pptxout.qn("c:valAx")):
                    def setting(key):
                        node=axis.find(pptxout.qn("c:scaling")+"/"+pptxout.qn("c:"+key))
                        return node.get("val") if node is not None else "auto"
                    axes.append(dict(minimum=setting("min"),maximum=setting("max")))
                bars=xml.find(".//"+pptxout.qn("c:barChart")) is not None
                yield dict(ident, kind="chart", part=str(part.partname), series=data, workbooks=workbooks,
                           value_axes=axes, bar_chart=bars,
                           sha256=hashlib.sha256(part.blob).hexdigest())
            except (ValueError, KeyError, OSError, AttributeError, NotImplementedError):
                yield dict(ident, kind="chart", sha256=None)
        else:
            for _, cell, frame in pptxout.native_text_frames([shape]):
                for no, p in enumerate(frame.paragraphs, 1):
                    if p.text.strip() and not p._p.xpath("./a:fld"):
                        yield dict(ident, kind="table_cell" if cell else "text", cell=cell, paragraph=no,
                                   text=p.text)


def _detached_qualifier(text, before, after):
    """Only for paper evidence of migrated text. A source substring can change a claim."""
    if (re.search(r"[A-Za-z0-9_]$",before) and re.match(r"[A-Za-z0-9_]",text)) or (
            re.search(r"[A-Za-z0-9_]$",text) and re.match(r"[A-Za-z0-9_]",after)):
        return True
    # A simulation or estimate supports a conditional prediction, not an
    # unrestricted statement about observed measurements.
    if re.search(r"(?:模拟|仿真|预测|估算|估计)(?:中|结果|值)?(?:发现|表明|显示|提示|得到)?[：:，,]?\s*$"
                 r"|\b(?:simulated|estimated|predicted|projected|modelled|modeled|"
                 r"(?:simulations?|models?)\s+(?:showed|indicated|suggested|found))"
                 r"(?:\s+that)?[,:]?\s*$",before,re.I):
        return True
    if re.match(r"\s+(?:in|under)\s+(?:(?:the|a|our)\s+)?(?:simulations?|modeled conditions)\b",after,re.I):
        return True
    # Do not cite an embedded proposition when the surrounding sentence
    # explicitly rejects it. An independent later match is still eligible.
    right=after.lstrip().lstrip("”’」』").lstrip()
    if re.match(r"(?:的|这一|这个|该)?(?:假设|结论|说法|观点|推断|推论|判断)"
                r"(?:并不成立|不成立|被否定|未获支持|未得到支持|缺乏依据|证据不足|"
                r"(?:尚未|未被|没有得到|未得到|无法|不能)(?:证实|证明|确认|支持))",right):
        return True
    if (re.search(r"\b(?:hypothesis|claim|assertion|conclusion|assumption|idea)\s+that\s*$",before,re.I)
            and re.match(r"(?:was|is|has been|remains)\s+(?:not\s+(?:supported|confirmed|proven|established)"
                         r"|unsupported|unconfirmed|unproven|rejected|refuted)\b",right,re.I)):
        return True
    left = before.rstrip()
    # Reject a detached conclusion after an explicit denial of supporting evidence.
    # Keep the check at the end of the same clause and allow later independent hits.
    if re.search(r"(?:不能|无法|尚未|未能|并未|不足以|难以|不能够|未|没有(?:充分|足够)?证据)"
                 r"(?:据此|直接|明确|充分|可靠地)?(?:证明|证实|支持|表明|说明|断定|得出|确认)"
                 r"(?:了|以下结论)?[：:]?$",left):
        return True
    if re.search(r"\b(?:(?:no|insufficient|not enough)\s+(?:clear\s+|sufficient\s+)?evidence"
                 r"(?:\s+to\s+(?:conclude|show|establish|suggest|prove))?"
                 r"|(?:not|cannot|never|failed to|unable to)\s+(?:clearly\s+)?"
                 r"(?:show|prove|establish|conclude|confirm|find|observe|demonstrate|support))"
                 r"(?:\s+that)?(?:\s+(?:a|an|any|the))?:?$",left,re.I):
        return True
    if re.search(r"(?:\b(?:not|never|no|without|neither|nor|only|possibly|may|might|could)"
                 r"|并未|未能|不能|并非|没有|不|未|无|仅|可能|尚未|未见|无法)$",left,re.I):
        return True
    if re.match(r"[−+-]?(?:\d|\.\d)",text):
        return bool(re.search(r"(?:[<>≤≥≈≠~]|[<>!]=|不超过|至多|至少|不低于|小于|大于|低于|高于|约为|约"
                              r"|\b(?:approximately|about|around|roughly|at least|at most|less than|more than))$",left,re.I))
    return False


def _exact_match(text, src, blocks, *, narrative=False):
    if not text:
        return None
    for block in blocks:
        for m in re.finditer(re.escape(text), block["text"]):
            # A standalone table value must not match a suffix of a larger number.
            before, after = block["text"][:m.start()], block["text"][m.end():]
            if narrative and _detached_qualifier(text, before, after):
                continue
            if ((text[0].isdigit() and re.search(r"[\d.−+-]$", before)) or
                    (text[-1].isdigit() and re.match(r"\d|\.\d", after))):
                continue
            return dict(source_id=src["source_id"], locator=block["locator"], page=block.get("page"),
                        char_start=m.start(), char_end=m.end(), quote=text, checked=True)


def _category_match(label, value, papers):
    """Only attribute a chart/table value when a unique clause carries its category."""
    if not label or not value:
        return None
    hits = []
    for src in papers:
        for block in src["blocks"]:
            if label not in block["text"] or value not in block["text"]:
                continue
            for clause in re.finditer(r"[^。；;！？!?\n]+", block["text"]):
                if label not in clause.group() or value not in clause.group():
                    continue
                numbers = re.findall(r"[+−-]?\d+(?:\.\d+)?", clause.group().replace(label, "", 1))
                if numbers != [value]:
                    continue
                anchor = _exact_match(value, src, [dict(block, text=clause.group())])
                if anchor:
                    anchor["char_start"] += clause.start()
                    anchor["char_end"] += clause.start()
                    anchor["category"] = label
                    anchor["context"] = clause.group()
                    hits.append(anchor)
    return hits[0] if len(hits)==1 else None


def trace_objects(native, slides, materials, source, edit_log):
    """Keep page-level claims separate from the physical evidence for each object."""
    original = pptxout._read_presentation(source) if source else None
    by_id = {p.slide_id: (i, p) for i,p in enumerate(original.slides, 1)} if original else {}
    embedded = next((s for s in materials["sources"] if s["kind"] == "pptx"), None)
    papers = [s for s in materials["sources"] if s["kind"] != "pptx"]
    replacements = (edit_log or {}).get("picture_replacements", [])
    def coordinate(item):
        return (item["shape_id"], item.get("cell"), item.get("paragraph"))
    for pos, (saved, spec) in enumerate(zip(native.slides, slides), 1):
        if edit_log and original:
            page_no, page = by_id[saved.slide_id]
        elif original:
            page_no, page = pos, original.slides[pos-1]
        else:
            page_no, page = None, None
        previous = list(_native_objects(page.shapes)) if page is not None else []
        blocks = [b for b in embedded["blocks"] if b.get("page") == page_no] if embedded else []
        objects = spec["objects"] = list(_native_objects(saved.shapes))
        labels = {(o["shape_id"],o["cell"][0]):o["text"] for o in objects
                  if o.get("cell") and o["cell"][1]==1 and o["paragraph"]==1}
        for item in objects:
            if edit_log:
                matches = [obj for obj in previous if coordinate(obj)==coordinate(item) and obj["kind"]==item["kind"]]
            elif item["kind"]=="picture" and spec.get("placed_pictures"):
                source_ids = {pic["shape_id"] for pic in spec["placed_pictures"] if pic.get("saved_id")==item["shape_id"]}
                matches = [obj for obj in previous if obj["kind"]=="picture" and obj["shape_id"] in source_ids]
            elif any(f.get("saved_id")==item["shape_id"] for f in spec.get("data_frames",[])):
                prior_id = next(f["id"] for f in spec["data_frames"] if f.get("saved_id")==item["shape_id"])
                matches = [obj for obj in previous if obj["shape_id"]==prior_id and
                           coordinate(obj)[1:]==coordinate(item)[1:] and obj["kind"]==item["kind"]]
            elif "text" in item:
                matches = [obj for obj in previous if obj.get("text")==item["text"]]
            else:
                matches = [obj for obj in previous if obj.get("sha256") and obj["sha256"]==item.get("sha256")]
            old = matches[0] if len(matches)==1 else None
            if old:
                item["original"] = dict(path=Path(source).name, page=page_no, slide_id=page.slide_id,
                                        **{k:v for k,v in old.items() if k not in ("kind","series","workbooks")})
            elif len(matches)>1:
                item["ambiguous_original_ids"] = [m["shape_id"] for m in matches]
            if "text" not in item:
                item["same_bytes"] = bool(old and old["sha256"] and old["sha256"]==item["sha256"])
                if item["kind"]=="chart":
                    item["same_workbooks"] = bool(old and old.get("workbooks") and
                        [w["sha256"] for w in old["workbooks"]]==[w["sha256"] for w in item.get("workbooks",[])])
                    for series in item.get("series", []):
                        for point in series["points"]:
                            point["paper"] = _category_match(point["category"], point["value"], papers)
                elif spec.get("figure"):
                    item["figure"] = spec["figure"]
                elif old and spec.get("figures"):
                    item["figure"] = next((f for f in spec["figures"] if f["shape_id"]==old["shape_id"]),None)
                for edit in replacements:
                    if edit["slide_id"]==saved.slide_id and edit["shape_id"]==item["shape_id"]:
                        item["replacement"] = dict(image=edit["image"], checked=edit["after_sha256"]==item["sha256"])
                continue
            text = item["text"]
            prior = old["text"] if old else text
            if embedded:
                item["source_span"] = _exact_match(prior, embedded, blocks)
            if item["cell"] and item["cell"][1]>1 and re.fullmatch(r"[+−-]?\d+(?:\.\d+)?", text):
                label = labels.get((item["shape_id"],item["cell"][0]))
                item["paper"] = _category_match(label, text, papers)
            elif original is not None and edit_log is None:
                ref = _migration_evidence(text,papers)
                if ref:
                    item["paper"] = ref
            else:
                for src in papers:
                    ref = _exact_match(text, src, src["blocks"]) or _exact_match(prior, src, src["blocks"])
                    if ref:
                        item["paper"] = ref
                        break
            if old:
                item["same_text"] = text == prior
            item["quantities"] = []
            # Only P9 migration has a source presentation without an edit log.
            quantities = _migration_quantities if original is not None and edit_log is None else _QUANTITY.finditer
            for index,m in enumerate(quantities(text)):
                value = dict(raw=m.group(), start=m.start(), end=m.end())
                for field in ("source_span", "paper"):
                    anchor = item.get(field)
                    if not anchor:
                        continue
                    span = anchor["quote"]
                    if anchor.get("match")=="horizontal_spacing":
                        # Repeated values are disambiguated by the verified
                        # paragraph, including spaces between number and unit.
                        matches=list(quantities(span))
                        if index<len(matches):
                            q=matches[index]
                            if q.group().split()==m.group().split():
                                value[field]=dict(locator=anchor["locator"],
                                    char_start=anchor["char_start"]+q.start(),
                                    char_end=anchor["char_start"]+q.end())
                        continue
                    if text == span:
                        start = m.start()
                    else:
                        positions = [q.start() for q in quantities(span) if q.group()==m.group()]
                        if len(positions) != 1:
                            continue
                        start = positions[0]
                    absolute = anchor["char_start"] + start
                    value[field] = dict(locator=anchor["locator"], char_start=absolute,
                                        char_end=absolute+len(m.group()))
                item["quantities"].append(value)

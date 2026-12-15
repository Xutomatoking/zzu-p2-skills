"""P7-only guards on the current native paragraph, reference and chart source."""
import re
import unicodedata


_FIGURE = re.compile(
    r"(?P<label>(?<![A-Za-z0-9])(?:fig(?:ure)?|tab(?:le)?)\.?|[图表])\s*"
    r"(?:[A-Za-z]?\d+(?:[.-]\d+)*(?:[A-Za-z]|\([A-Za-z]\))?|[一二三四五六七八九十百]+)"
    r"(?![A-Za-z0-9]|[.-]\d|\([A-Za-z]\))", re.I)
_GROUP = re.compile(
    r"(?:试验|实验|对照|干预|治疗|安慰剂|观察|基线|低剂量|高剂量|常规|暴露|未暴露|[甲乙丙丁戊己庚辛壬癸]|[A-Z]\d*|第?[一二三四五六七八九十\d]+)组"
    r"|(?:[东西南北中甲乙丙丁]{1,2}站|早高峰|晚高峰|上午|下午|工作日|周末|男性|女性)"
    r"|\b(?:(?:group|arm|site|cohort)\s+[a-z\d-]+|(?:control|treatment|intervention|placebo|baseline)(?:\s+(?:group|arm))?)\b",
    re.I)
_NUMBER = re.compile(r"[+−-]?\d+(?:\.\d+)?")
_HAN = r"[\u3400-\u9fff]"


def _groups(text):
    text = unicodedata.normalize("NFKC", text)
    return [re.sub(r"\s+", "", m.group()).casefold() for m in _GROUP.finditer(text)]


def check_groups(before, after):
    """A quantity list alone cannot detect reassigned study arms."""
    names = _groups(before)
    updated = _groups(after)
    # A compact numeric label can omit the generic suffix on a single named arm.
    if len(names) == len(updated) == 1 and names != updated:
        m = re.fullmatch(r"(control|treatment|intervention|placebo|baseline)(?:group|arm)", names[0])
        src, dst = (unicodedata.normalize("NFKC", s).strip() for s in (before, after))
        if (m and updated[0] == m[1] and re.match(m[1] + r"\s*:\s*[+−-]?\d", dst, re.I)
                and _NUMBER.findall(src) == _NUMBER.findall(dst)
                and not re.search(r"没有|未|不|无|\b(?:not|no|never|without|neither|nor)\b", src+" "+dst, re.I)):
            updated = names
    if names != updated and (names or updated) and (_NUMBER.search(before) or len(names) >= 2):
        return "group_assignment_changed"
    # Keep the same ordering of explicit labels, measurements and signs.
    if len(names) > 1:
        def events(text):
            text = unicodedata.normalize("NFKC", text)
            return re.findall(r"[+−-]?\d+(?:\.\d+)?|@|没有|未|不|无|\b(?:not|no|never|without)\b",
                              _GROUP.sub("@", text), re.I)
        if events(before) != events(after):
            return "group_assignment_changed"


def _standalone_category(label, clause, series, at=None):
    """Only accept a complete named category; '北站' is not '西北站'."""
    for m in re.finditer(re.escape(label), clause):
        if at is not None and m.start() != at:
            continue
        left, right = clause[:m.start()], clause[m.end():]
        if left and left[-1].isalnum() and label[0].isalnum():
            if not (re.match(_HAN, label[0]) and re.search(r"(?:^|[\s，,：:])(?:在|于|来自|对于|其中|记录显示|站点为)$", left)):
                continue
        if right and right[0].isalnum() and label[-1].isalnum():
            if not (re.match(_HAN, label[-1]) and
                    ((series and right.startswith(series)) or re.match(r"(?:的|为|测得|记录|数值|均值|值为)", right))):
                continue
        return True
    return False


def _references(text):
    return [(m.start(), m.group()) for m in _FIGURE.finditer(text)]



# These distinctions change what the same printed numbers mean. Treat explicit
# English and Chinese names as equivalent. Do not infer a statistic from "±".
_STATS = (
    ("spread", (
        r"\b(?:standard deviations?|SD)\b|标准差",
        r"\b(?:standard errors?(?: of the mean)?|S[.]?E[.]?M?|stderr)\b|标准误(?:差)?",
        r"\b(?:variance|variances)\b|方差",
        r"\b(?:interquartile range|IQR)\b|四分位距")),
    ("interval", (
        r"\b(?:confidence intervals?|CIs?)\b|置信区间",
        r"\b(?:prediction intervals?|PIs?)\b|预测区间",
        r"\b(?:credible intervals?|CrIs?)\b|可信区间")),
    ("central", (
        r"\b(?:means?|averages?)\b|均值|平均数|平均值",
        r"\bmedians?\b|中位数")),
    ("endpoint", (
        r"\bprimary(?:\s+(?:study|efficacy))?\s+(?:outcomes?|endpoints?|analys[ie]s|measures?)\b|主要(?:结果|结局|终点|指标|分析)",
        r"\bsecondary(?:\s+(?:study|efficacy))?\s+(?:outcomes?|endpoints?|analys[ie]s|measures?)\b|次要(?:结果|结局|终点|指标|分析)",
        r"\b(?:exploratory|post[- ]hoc)\b|探索性|事后分析")),
    ("adjustment",(
        r"\badjusted\b|(?<![未不])(?:校正|调整)后|经(?:校正|调整)",
        r"\b(?:unadjusted|crude)\b|未(?:经)?(?:校正|调整)"))
)


def check_statistics(before, after):
    a,b=(unicodedata.normalize("NFKC",t) for t in (before,after))
    if _NUMBER.search(a) or _NUMBER.search(b):
        def tags(text, patterns):
            found = [(m.start(),i) for i,rx in enumerate(patterns)
                     for m in re.finditer(rx,text,re.I)]
            out=[]
            for _,i in sorted(found):
                if not out or out[-1]!=i:
                    out.append(i)
            return out
        for family,patterns in _STATS:
            x,y=tags(a,patterns),tags(b,patterns)
            if x!=y:
                # "mean" can also be a verb. Enforce it only for a clear
                # mean-versus-median substitution or omission of a median.
                if family=="central" and 1 not in x+y:
                    continue
                return "statistic_"+family+"_changed"
        def letter_codes(text):
            return re.findall(r"(?:^|[,;:.]\s*|\b(?:and|but|while|whereas)\s+)"
                              r"([A-Z])(?=\s*(?:[:=]|(?:increased|rose|fell|decreased|was|had|showed)\b))",text)
        x,y=letter_codes(a),letter_codes(b)
        if len(x)>=2 and sorted(x)==sorted(y) and x!=y:
            return "group_assignment_changed"
    def clauses(text):
        return [int(bool(re.search(r"未|非显著|没有|不显著|无显著|\b(?:not|never|without|no)\b",q,re.I)))
                for q in re.split(r"[,，;；。]|\b(?:but|whereas|while)\b",text) if q.strip()]
    x,y=clauses(a),clauses(b)
    if len(x)==len(y)>1 and sum(x)==sum(y) and x!=y:
        return "negation_changed"


def check_conclusions(before,after):
    """Keep the polarity of explicit research findings, including lexical negatives."""
    a,b = (unicodedata.normalize("NFKC",s) for s in (before,after))
    # Counting whole-paragraph negations cannot distinguish a lack of
    # evidence from evidence against an effect. Test their scopes separately.
    missing = (r"\b(?:no|insufficient|inadequate|little|without|lack(?:ed)? of)\s+"
               r"(?:(?:clear|convincing|reliable|statistical|strong|sufficient)\s+)*evidence\b|"
               r"\b(?:not|never|failed to|unable to|cannot|could not|didn['’]t)\s+"
               r"(?:demonstrate|show|confirm|establish|prove|find|rule out)\b|"
               r"(?:未|不能|无法|不足以|没有)(?:能|够|得以)?(?:证实|证明|显示|确认|发现|排除|支持)|"
               r"(?:无|没有|缺乏|缺少)(?:足够|充分|明确|可靠|直接|统计学)?证据")
    adverse = (r"\bevidence\s+(?:of\s+no\b|against\b|for\s+no\b)|"
               r"(?:已|可)?(?:证明|证实|确认|显示|证据支持)(?:了)?(?:无|不|未)")
    for expression in (missing,adverse):
        if len(re.findall(expression,a,re.I))!=len(re.findall(expression,b,re.I)):
            return "evidence_polarity_changed"
    # A prefix or an endpoint substitution may change the conclusion even
    # when all values, group names and explicit negation counts are identical.
    distinctions = (
        ("significance",r"非(?:统计学)?显著|\b(?:non[- ]?|in)significan\w*\b"),
        ("inference",r"结论不确定|尚无定论|\binconclusive\w*\b"),
        ("equivalence",r"等效(?:性)?|\bequivalen(?:t|ce|cy)\b"),
        ("noninferiority",r"非劣(?:效)?(?:性)?|\bnon[- ]?inferior(?:ity)?\b"),
        ("superiority",r"优效(?:性)?|优于|\bsuperior(?:ity)?\b"),
    )
    for family,expression in distinctions:
        if len(re.findall(expression,a,re.I))!=len(re.findall(expression,b,re.I)):
            return "conclusion_"+family+"_changed"
    def endpoints(text):
        return [m.lastindex for m in re.finditer(
            r"(死亡率|病死率|\bmortality(?: rate)?\b)|"
            r"(生存率|存活率|\bsurvival(?: rate)?\b)",text,re.I)]
    if endpoints(a)!=endpoints(b) and (_NUMBER.search(a) or (endpoints(a) and endpoints(b))):
        return "statistic_endpoint_changed"


class Review:
    def __init__(self, materials):
        self.blocks = {b["locator"]: b["text"] for s in materials["sources"] for b in s["blocks"]}
        self.documents = {b["locator"]: (s.get("source_id") or b["locator"].split(":")[0], b.get("page", 1))
                          for s in materials["sources"] if s.get("kind") != "pptx" for b in s["blocks"]}

    def anchor_edits(self, slides, operations, supplied):
        """Prefer the accepted edit's source sentence over a table header or a whole text frame."""
        for page in slides:
            sid = page["slide_id"]
            if supplied.get(str(sid)):
                continue
            edits = [e for e in operations if e.get("slide_id") == sid and e.get("target") != "notes"]
            for edit in sorted(edits, key=lambda e: e["op"] != "chart_point"):
                if edit["op"] == "chart_point":
                    ref = edit.get("source") or {}
                    loc, value = ref.get("locator"), ref.get("quote")
                    if loc not in self.documents or not value or not ref.get("checked"):
                        continue
                    text, start, end = self.blocks[loc], ref["char_start"], ref["char_end"]
                    if text[start:end] != value:
                        continue
                    context = ref.get("context", "")
                    pos = text.rfind(context, 0, start + len(context))
                    if not context or pos < 0 or not pos <= start < end <= pos + len(context):
                        continue
                    start, end = pos, pos + len(context)
                    if text[end:end+1] in ("。", ".", "!", "！", "?", "？"):
                        end += 1
                elif edit["op"] == "shorten" and edit.get("replacement") in page["claim"]:
                    needle = edit["text"].strip()
                    if len(needle) < 6:
                        continue
                    hits = [(k, m.start(), m.end()) for k in self.documents
                            for m in re.finditer(re.escape(needle), self.blocks[k])]
                    if len(hits) != 1:
                        continue
                    loc, start, end = hits[0]
                    text = self.blocks[loc]
                else:
                    continue
                src, num = self.documents[loc]
                ev = page["evidence"]
                page["evidence"] = dict(locator=loc, source_id=src, page=num, char_start=start,
                                        char_end=end, quote=text[start:end], match="exact",
                                        operation=edit["op"], slide_id=sid)
                if ev.get("figure"):
                    page["evidence"]["figure"] = ev["figure"]
                break

    def bar_axis(self, slide, edit):
        """Only touch explicitly authorized native bar axes, never infer a unit or recalculate data."""
        from decimal import Decimal, InvalidOperation
        from hashlib import sha256
        spec = edit if edit["op"]=="bar_axis" else edit.get("axis")
        if (not isinstance(spec,dict) or type(spec.get("minimum")) not in (int,float)
                or spec["minimum"] != 0 or "before" not in spec):
            return "requires_explicit_zero_baseline"
        matching = [s for s in slide.shapes if s.has_chart and s.name==edit.get("shape")]
        if len(matching)!=1:
            return "ambiguous_chart"
        shape = matching[0]
        part = shape.chart.part
        root = part._element
        axes = root.xpath(".//c:valAx")
        if (len(axes)!=1 or len(root.xpath(".//c:plotArea/*[contains(local-name(),'Chart')]"))!=1
                or not root.xpath(".//c:barChart") or root.xpath(".//c:logBase|.//c:dispUnits|.//c:scaling/c:orientation[@val='maxMin']")
                or root.xpath(".//c:barChart/c:grouping[@val='percentStacked']|.//c:valAx/c:delete[@val='1']")):
            return "unsupported_bar_axis"
        if (any(r.is_external for r in part.rels.values()) or
                sum(1 for p in part.package.iter_parts() for r in p.rels.values()
                    if not r.is_external and r.target_part is part)!=1):
            return "linked_or_shared_chart"
        axis = axes[0]
        current = axis.xpath("./c:scaling/c:min/@val")
        old = current[0] if current else "auto"
        try:
            if not (old==spec["before"]=="auto" or Decimal(old)==Decimal(str(spec["before"]))):
                return "axis_minimum_changed"
            vals = [Decimal(v) for v in root.xpath(".//c:barChart/c:ser/c:val//c:pt/c:v/text()")]
            if edit["op"]=="chart_point":
                vals.append(Decimal(str(edit["value"])))
            if not vals or not all(v.is_finite() and v>=0 for v in vals):
                return "negative_or_unknown_bar"
            top = axis.xpath("./c:scaling/c:max/@val")
            if top and (Decimal(top[0])<=0 or Decimal(top[0])<max(vals)):
                return "axis_would_clip_values"
        except (InvalidOperation,ValueError,TypeError):
            return "axis_minimum_changed"
        title = spec.get("title")
        anchor = None
        if "title" in spec:
            if axis.xpath("./c:title"):
                return "existing_axis_title"
            names = root.xpath(".//c:barChart/c:ser/c:tx//c:v/text()")
            if (not isinstance(title,str) or len(title)>48 or len(names)!=1
                    or not re.fullmatch(re.escape(names[0])+r"\s*[(（][^()（）\n]{1,15}[)）]",title)):
                return "axis_label_must_match_series"
            hits = [(k,m.start()) for k in self.documents for m in re.finditer(re.escape(title),self.blocks[k])
                    if self.blocks[k].strip()==title]
            if len(hits)!=1:
                return "axis_title_unverified"
            loc, start=hits[0]
            anchor = dict(locator=loc,quote=title,char_start=start,char_end=start+len(title),checked=True)
        return dict(slide_id=slide.slide_id,shape_id=shape.shape_id,shape=shape.name,
                    before=old,minimum=0,title=title,source=anchor,
                    chart_before=sha256(part.blob).hexdigest())

    @staticmethod
    def apply_bar_axis(slide, record):
        from hashlib import sha256
        shape = next(s for s in slide.shapes if s.shape_id==record["shape_id"])
        axis = shape.chart.value_axis
        axis.minimum_scale = 0
        if record["title"]:
            axis.has_title = True
            axis.axis_title.text_frame.text = record["title"]
        record["chart_after"] = sha256(shape.chart.part.blob).hexdigest()

    def check(self, edit):
        if edit["op"]=="write_notes":
            if set(edit)!={"op","target","slide_id","mode","before","replacement"} or edit.get("target")!="notes":
                return "ambiguous_notes_target"
            if any(ord(c)<32 and c not in "\n\t" for c in edit["replacement"]):
                return "invalid_notes_text"
            return
        if edit["op"] == "chart_point":
            source = edit["source"]
            if not _standalone_category(edit["category"], source["context"], edit["series"]):
                return "category_not_standalone"
        if edit["op"] != "replace_figure" or "text" not in edit:
            return
        old, new = edit["text"], edit["replacement"]
        a, b = _FIGURE.fullmatch(old), _FIGURE.fullmatch(new)
        if not a or not b:
            return "invalid_figure_reference"
        def kind(label):
            return "table" if label.lower().startswith("tab") or label == "表" else "figure"
        if kind(a["label"]) != kind(b["label"]):
            return "figure_kind_changed"
        records = self.documents if edit.get("image") else self.blocks
        if (records or not edit.get("image")) and not any(
                name == new for loc in records for _, name in _references(self.blocks[loc])):
            return "replacement_reference_not_found"

    def reference_positions(self, text, old):
        return [i for i, name in _references(text) if name == old]

    def rewrite(self, before, after):
        return check_groups(before, after) or check_statistics(before, after) or check_conclusions(before,after)

    def check_evidence(self, slides):
        """Remove prefix-only table/category citations and figure labels counted as data."""
        for slide in slides:
            objects = slide.get("objects", [])
            headers = {(o["shape_id"], o["cell"][1]): o["text"] for o in objects
                       if o.get("cell") and o["cell"][0] == 1}
            for obj in objects:
                text = obj.get("text", "")
                if obj.get("quantities"):
                    refs = list(_FIGURE.finditer(text))
                    obj["quantities"] = [q for q in obj["quantities"] if not any(
                        m.start() <= q["start"] < m.end() for m in refs)]
                cell, paper = obj.get("cell"), obj.get("paper")
                if cell and cell[0] > 1 and paper:
                    if cell[1] == 1:
                        block = self.blocks.get(paper["locator"], "")
                        head = (obj["shape_id"], 2)
                        valid = _standalone_category(text, block, headers.get(head), at=paper["char_start"])
                    elif paper.get("category"):
                        name = headers.get((obj["shape_id"], cell[1]))
                        valid = _standalone_category(paper["category"], paper["context"], name)
                    else:
                        continue
                    if not valid:
                        obj.update(paper=None, paper_issue="category_not_standalone")
                        for item in obj.get("quantities", []):
                            item.pop("paper", None)
                for series in obj.get("series", []):
                    for point in series.get("points", []):
                        ref = point.get("paper")
                        if ref and not _standalone_category(point["category"], ref["context"],
                                                            "".join(series.get("name", []))):
                            point.update(paper=None, paper_issue="category_not_standalone")


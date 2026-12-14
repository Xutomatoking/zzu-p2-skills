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
            edits = [e for e in operations if e.get("slide_id") == sid]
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

    def check(self, edit):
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
        return check_groups(before, after)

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


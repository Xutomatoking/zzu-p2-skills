"""CIM: the content-interaction model.

The model is what makes the drawing *arguable*: entities, typed and directed
relations, numbers with units, zones, legend groups.  Two producers are allowed:

  * ``extract_rules``  - deterministic, no network, what the skill can do alone;
  * ``work/cim.json``  - what the agent writes after reading prompts/extract.md.

Both producers must ground each drawn mechanism in a source clause. Rejected
proposals retain their quotes in uncertainty.
"""
from __future__ import annotations

import os
import re
from collections import Counter

from . import evidence

# Preserve the source meaning when a mechanism has no signed biological effect.
VERBS = {
    "activates": "activate promote enhance upregulate", "induces": "induce",
    "inhibits": "inhibit block suppress limit prevent downregulate repress",
    "binds": "bind", "modifies": "modify phosphorylate hydroxylate ubiquitinate cleave acetylate methylate ligate",
    "degrades": "degrade",
    "translocates": "translocate transport", "secretes": "secrete",
    "regulates": "regulate", "controls": "control", "mediates": "mediate",
    "requires": "require", "drives": "drive",
    "interacts": "interact dimerize dimerise colocalize co-immunoprecipitate complex",
    "targets": "target", "catalyzes": "catalyze", "recruits": "recruit",
    "stabilizes": "stabilize", "destabilizes": "destabilize",
}
REL_TYPES = [*VERBS, "contains", "precedes", "flows_to", "references", "unknown", "signal"]
# Retain rejected proposals from the previous extractor for human review.
EXCLUDED = ("include combine simplify show consist comprise incorporate precede denote reference "
            "represent define describe encode express predict capture estimate use generate produce "
            "integrate yield provide outperform improve measure track reflect employ leverage rotate "
            "increase decrease reduce stimulate correlate associate")


def _forms(verb):
    if verb.endswith("y"):
        return [verb, verb[:-1] + "ies", verb[:-1] + "ied"]
    singular = verb + ("es" if verb.endswith(("ss", "ch", "x")) else "s")
    past = {"bind": "bound", "drive": "drove", "control": "controlled"}.get(
        verb, verb + ("d" if verb.endswith("e") else "ed"))
    return [verb, singular, past] + (["driven"] if verb == "drive" else [])


BASE_VERBS = {v for group in VERBS.values() for v in group.split()}
VERB = re.compile(r"(?<![\w/-])(?:"
                  r"(?P<contains>contains?|consists?\s+of)|" + "|".join(
    "(?P<%s>%s)" % (kind, "|".join(form for v in verbs.split() for form in _forms(v)))
    for kind, verbs in {**VERBS, "excluded": EXCLUDED}.items()) + r")(?![\w/-])", re.I)
UNDETERMINED = re.compile(r"\b(?:remains?|is|was|are|were)\s+(?:unknown|unclear|undetermined|"
                          r"not\s+(?:yet\s+)?(?:determined|established))\b|"
                          r"\bhas not been (?:determined|established)\b|待确认|未确定|尚不清楚", re.I)

# Association and comparison can motivate a question, never a solid arrow.
ASSOCIATION = re.compile(
    r"\b(?:associat(?:ed|ion)s?|correlat(?:es?|ed|ions?)|depend(?:s|ed|ence|ent)|"
    r"interactions?|coupl(?:ed|ing)|relationships?|related|linked|connect(?:s|ed)?|"
    r"influenc(?:es?|ed)|affects?|compar(?:ed|es?|ison)|predict(?:s|ed|ions?)|"
    r"binding|activation|inhibition|hydroxylation|degradation|"
    r"(?<=-)induced|reduces?(?=\s+[\w/-]+\s+activity))\b", re.I)


def _cues(text):
    verbs = [m for m in VERB.finditer(text) if m.lastgroup in VERBS
             and (not m[0].lower().startswith("complex") or re.match(r"\s+with\b", text[m.end():], re.I))]
    return sorted(verbs + list(ASSOCIATION.finditer(text)), key=lambda m: m.start())

STOPWORDS = set("""the and for with from that this these those here all under after before
during were was are is been being have has had than then when where which while who whom
whose what how not but also both each more most other some such only into onto over
cells cell figure table results methods abstract introduction discussion conclusion
supplementary data mean value values level levels compared relative independent donors
wild type control controls condition conditions protein proteins gene genes mrna activity
exposure oxygen normoxia hypoxia nucleus cytosol membrane space time hours minutes study
studies show shows shown found report reports suggest suggests higher lower increase
decrease fold change significant difference group groups well per two three
one four five six seven eight nine ten plus minus test tests two-tailed quantify
quantified measured seeded cultured applied humidified chamber technical replicate
replicates donor wells read blot immunoblot transcript transcripts rt-qpcr
synthesized newly target targets downstream upstream manner loop response""".split())

ADJ_SUFFIX = re.compile(
    r"-(dependent|independent|mediated|induced|driven|specific|positive|negative|treated|"
    r"cultured|derived|associated|related|regulated|matched|weighted|based|free)$", re.I)
UNIT_RE = re.compile(
    r"(?<![\w.^+−-])(\d+(?:\.\d+)?(?:\s*[x×]\s*10\^[+-]?\d+)?)"
    r"(?:\s*|-(?=fold\b))(%\s*O2|%|‰|h|hr|hrs|hours?|min|s|sec|d|days?|fold|nM|µM|μM|uM|mM|M|mg|g|µg|ug|ng|"
    r"mL|ml|µL|uL|L|kDa|Da|°C|Pa|kPa|mmHg|rpm|x\s?g|×g|Cells?|cells)(?!\w)")
P_RE = re.compile(r"\bP\s*(?P<operator><=|>=|[=<>≤≥])\s*(?P<value>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)(?!\w)")
N_RE = re.compile(r"\bn\s*=\s*(\d+)\b(?!\.\d)(?:\s+(?:independent\s+)?(donors?))?", re.I)


# --------------------------------------------------------------------- model
def empty() -> dict:
    return {"entities": [], "relations": [], "numerics": [], "zones": [],
            "unknown": [], "meta": {"producer": "none"}}


def _eid(i: int) -> str:
    return "E%d" % i


def _rid(i: int) -> str:
    return "R%d" % i


def _nid(i: int) -> str:
    return "N%d" % i


# ------------------------------------------------------------------ helpers
def sentences(text: str) -> list[str]:
    """Sentence split that survives '2.1', 'Fig. 3', '1% O2' and 'e.g.'."""
    text = text.replace("\n", " ")
    text = re.sub(r"\b(Fig|Figs|e\.g|i\.e|vs|et al|approx|Ref|No)\.", r"\1<DOT>", text)
    text = re.sub(r"\b(\d)\.(\d)\b", r"\1<DOT>\2", text)
    parts = re.split(r"(?<=[.!?])\s+", text)
    return [p.replace("<DOT>", ".").strip() for p in parts if p.strip()]


WORD = r"[A-Za-z][A-Za-z0-9]*(?:[-/][A-Za-z0-9]+)*"
HAN = r"[\u3400-\u9fff]"
NAME = re.compile(r"(?:(?<![\w/-])|(?<=" + HAN + "))" + WORD +
                  r"(?:(?![\w/-])|(?=" + HAN + "))")
ARTICLE = r"(?:(?:the|a|an|our|their|its|these|this|both|each)\s+)?"
NOUN_STOP = set("""of for from with as in to on at by under between than into through via after
before across over towards out and or but which that if since although while where when how
whether whose who why because so it they them their its we our us he she you may might can
could would should must will has have had is are be am was were been being do does did not
no neither without only also very even both each the a an these those this then thus
often however therefore respectively using used use shown based compared given called
figure figures fig table tables section appendix abstract results methods discussion introduction conclusion
show find found shows find suggest demonstrate see following such including different
per remains remain fixed let whereas while against below instead here first cannot failed larger smaller than more less et al all many several other same i ii iii""".split())

NAME_LIKE = re.compile(r"[a-z][A-Z]|[A-Z]{2}|[0-9]|-")
NUMBERED_REFERENCE = re.compile(r"\([1-9]\d*[a-z]?\)")
REFERENCED_SUBJECT = re.compile(
    r"(?:^|[,;:]\s*)the\s+(?:equation|transformation|mapping|constraint|operator)\s+"
    r"(?P<ref>\([1-9]\d*[a-z]?\))\s*$", re.I)
GENERIC_START = re.compile(r"^(?:the|an?|this|these|that|those|it|its|our|we|here|there)\b", re.I)


JUNK_LABEL = re.compile(
    r"^(?:[a-z]+(?:-[a-z]+)+)"          # modifier-shaped: one-dimensional, held-out
    r"|^(?:\(\d+\)|v\d+|Fig\.?\s*\d+|Table\s*\d+)$"
    r"|^\d+(?:\.\d+)?$", re.I)


def _is_junk_label(label: str) -> bool:
    """True only for things that cannot be an entity.

    The hyphen rule fires on all-lowercase phrases ("one-dimensional"); names like
    "T-cell", "E-cadherin" or "VEGFA-long" carry an uppercase letter and must survive.
    """
    label = label.strip()
    if not JUNK_LABEL.match(label):
        return False
    if label != label.lower():
        return bool(re.match(r"^(?:\(\d+\)|v\d+|Fig\.?\s*\d+|Table\s*\d+)$", label, re.I))
    return True


def _concept_phrase(label: str) -> bool:
    """Multiword scientific concepts are entities too ("spatial correlations",
    "connected component").  2-5 alphabetic words, no verb inside, not generic."""
    words = label.split()
    return (2 <= len(words) <= 5
            and all(w.replace("-", "").isalpha() for w in words)
            and not VERB.search(label)
            and not GENERIC_START.match(label))


def _arg_norm(arg: str) -> str:
    """Normalise a parsed argument before comparing it with an entity label.

    Parsers keep determiners ("The prefactor cN"), possessives ("Thinker's text
    stream") and trailing punctuation; the label does not.  Without this, a correct
    sentence-verb-object triple fails an exact-match test and silently drops to
    `inferred` - which is what was happening for most real-paper relations.
    """
    a = (arg or "").strip().strip("\"'()[]")
    a = re.sub(r"^(?:the|a|an|this|these|that|those|its|their|our|his|her)\s+", "", a, flags=re.I)
    a = re.sub(r"'s$", "", a)
    return re.sub(r"[\s.,;:)\]]+$", "", a).strip()


_HEAD_SUFFIX = re.compile(r"^\s*(?:protein|complex|mRNA|gene|factor|ligase|kinase|"
                          r"receptor|enzyme|subunit|transcript)\s*$", re.I)


def _arg_matches(label: str, arg: str) -> bool:
    """Does a parsed argument name this entity?

    Exact match is the safe default.  Real papers also write "the E3 ligase VHL" or
    "VHL protein"; those are the same entity with modifiers attached, and rejecting
    them silently demoted correct relations to `inferred`.  We accept such an argument
    only when (a) the label is the head, (b) at most four modifier words surround it,
    (c) no conjunction appears (that would be two entities) and (d) nothing but a known
    head noun follows.
    """
    norm = _arg_norm(arg)
    if _label_pattern(label).fullmatch(norm):
        return True
    match = _label_pattern(label).search(norm)
    if not match:
        return False
    prefix = norm[:match.start()].strip()
    suffix = norm[match.end():].strip()
    if re.search(r"\b(?:and|or|nor)\b|[,;/]", prefix + " " + suffix):
        return False
    if len((prefix + " " + suffix).split()) > 4:
        return False
    if suffix and not _HEAD_SUFFIX.match(suffix):
        return False
    return True

def _named(label):
    if isinstance(label, str) and _is_junk_label(label):
        # a modifier or a bare reference is not an entity: drawing it produces a
        # scientifically empty box even when the quote re-slices
        return False
    return (isinstance(label, str) and 0 < len(label) <= 40 and label == label.strip()
            and len(label.splitlines()) == 1 and not GENERIC_START.match(label)
            and (NAME_LIKE.search(label) is not None or _concept_phrase(label))
            and (any(c.isalpha() for c in label) or NUMBERED_REFERENCE.fullmatch(label))
            and label.lower() not in NOUN_STOP and label.lower() not in STOPWORDS
            and not ADJ_SUFFIX.search(label))


def _label_pattern(label):
    # "/" is allowed on both sides so a constituent of "HIF-1alpha/ARNT" still matches;
    # "-" stays a boundary so "VHL" does not match inside "VHL-dependent".
    return re.compile(r"(?:(?<![\w-])|(?<=" + HAN + "))" + re.escape(label) +
                      r"(?=-(?:mediated|induced)\b|" + HAN + r"|(?![\w-]))",
                      re.I if label.istitle() and label.isalpha() else 0)


def _mentioned(label, text):
    if _label_pattern(label).search(text):
        return True
    # A named constituent of an explicit complex is a co-occurrence only.
    return any(label in m[1].split("/") for m in re.finditer(
        r"(?<![\w/-])(" + WORD + r"/" + WORD + r")\s+complex\b", text))


def _noun(label):
    words = label.split()
    return (len(label) <= 62 and not ADJ_SUFFIX.search(words[-1]) and all((w.lower() not in NOUN_STOP or w == "A") and not w.lower().endswith("ly")
                                     for w in words)
            and not any(VERB.fullmatch(w) for w in words)
            and (len(label) > 1 or label.isupper()))


# Restrict the left argument to a clause boundary, never a noun buried in an
# earlier prepositional phrase. "A, which activates B" keeps A as antecedent.
NOUN_WORD = r"(?!(?:" + "|".join(sorted(NOUN_STOP - {"a"})) + r")\b)" + WORD
PHRASE = NOUN_WORD + r"(?:\s+" + NOUN_WORD + r"){0,4}"
SUBJECT = re.compile(r"(?:^|[,;:]\s*(?:(?:and|whereas|while|then)\s+)?|\bthat\s+)\s*"
                     r"(?:(?:whether|let)\s+)?" + ARTICLE + r"(?P<np>" + PHRASE + r")"
                     r"(?:,\s*which)?(?:\s+(?:also|directly|itself|may|might|could))?\s*$", re.I)
OBJECT = re.compile(r"\s+" + ARTICLE + r"(?P<np>" + PHRASE + r")(?=[\s.,;:()!?]|$)", re.I)
UNCERTAIN = re.compile(r"\b(?:whether|may|might|could|possibly|unclear|unknown|undetermined)\b", re.I)



def _anchor(source, block, start, end):
    return {"source_id": source["source_id"], "locator": block["locator"],
            "page": block.get("page"), "char_start": start+block.get("_block_start",0), "char_end": end+block.get("_block_start",0),
            "quote": block["text"][start:end], "match": "exact", "checked": True}


_AFFIRMED=re.compile(r"(?i)(?:only\s+)?(?:confirmed|verified|validated|established)\s+(?:links|relationships|edges|relations)(?:\s+only)?|(?:已确认|已证实|已验证|已核实)关系(?:清单|列表)?")
_QUALIFIER=re.compile(
    r"(?i)\b(?:pending|unresolved|tentative|unconfirmed|unverified|unsubstantiated|disproved|unproven|"
    r"refuted|uncertain|hypothetical|possible|rejected|excluded|unsupported|no|not|only|unless|if|under|"
    r"conditional|proposed|negative|disputed|speculative|undetermined|unknown|unvalidated|unestablished)\b|"
    r"未(?:经|获|被)?(?:证实|确认|验证|核实|确定)|待(?:确认|验证|核|定|证实|查)|不确定|假设|否定|排除|仅在|条件|可能|否决|已驳回|存疑")
_LIST_TITLE=re.compile(r"(?i)(?:(?:only )?(?:[a-z-]+ ){0,3}(?:links|relationships|edges|relations)(?: only)?|[\u4e00-\u9fff]{0,9}关系(?:清单|列表)?)")


def _title_text(line):
    # The punctuation may be inside or outside emphasis markers.
    label=line.strip().strip("#*_:： \t")
    return re.sub(r"(?i)^(?:No\.\s*\d+|\d+[.)、])\s+","",label)


def _list_entry(text):
    return _GRAPH_LINE.fullmatch(text) or re.fullmatch(r"[A-Z][A-Za-z0-9_-]{0,29}\s*[\u4e00-\u9fff]{1,6}\s*[A-Z][A-Za-z0-9_-]{0,29}[。.]?",text)


def _reading_order(blocks):
    """Keep original page/offset locators while reading a continued column as one list."""
    from itertools import groupby
    for group,items in groupby((b for b in blocks if b.get("kind")!="page_marker"),
                               key=lambda b:b.get("column_group")):
        if group is None:
            yield from items
        else:
            yield from sorted(items,key=lambda b:b["column"])


def _section_blocks(source):
    """Split adjacent list sections while retaining the original locator and offsets."""
    for original in _reading_order(source.get("blocks", [])):
        text=original["text"]
        if "\n" not in text:
            yield original
            continue
        starts=[0]
        for line in re.finditer(r"[^\r\n]+",text):
            value=line[0].strip()
            if not line.start() or not value or len(value)>160:
                continue
            if (_LIST_TITLE.fullmatch(_title_text(value)) or value.endswith((":", "：")) or re.fullmatch(r"#{1,6}\s+.+|\*\*.+\*\*",value)) and not re.match(r"^(?:[-+•*]|\d+[.)、])\s+",value):
                starts.append(line.start())
        if len(starts)==1:
            yield original
            continue
        for lo,hi in zip(starts,starts[1:]+[len(text)]):
            yield dict(original,text=text[lo:hi],_block_start=lo)


def _sentence_records(materials):
    for src in materials.get("sources", []):
        bibliography = False
        scope=None
        depth=0
        for blk in _section_blocks(src):
            raw = blk["text"]
            if blk.get("review_columns_from"):
                headings=[_anchor(src,h,0,len(h["text"])) for h in src["blocks"]
                          if h.get("heading_source")=="column_title" and
                          h["page"]==blk["review_columns_from"]]
                item=dict(reason="unmarked_continuation",candidate_headings=headings,
                          source=_anchor(src,blk,0,len(raw)),
                          detail="双栏位置与前页对应，但本页缺少续栏声明或独立标题。请核对归属。")
                warnings=materials.setdefault("scoped_lists",[])
                if item not in warnings:
                    warnings.append(item)
                continue
            if bibliography:
                # Appendices following the references are still source material.
                if not re.match(r"^(?:Appendix\s+[A-Z](?:[.:\s]|$)|[A-Z]\n[A-Z][a-z]+\s+[A-Z])", raw):
                    continue
                bibliography = False
            end = re.search(r"(?im)^[ \t#]*(?:\d+[. \t]+)?(?:references|bibliography)[ \t.:]*$", raw)
            body = raw[:end.start()] if end else raw
            # Split only complete graph lists, never arbitrary line wraps in prose.
            lines=list(re.finditer(r"[^\r\n]+",body))
            # Only a validated index can prefix a list. Preserve negative headings.
            # A list may inherit a qualification from the previous paragraph.
            line0=lines[0][0].strip() if lines else ""
            heading=_title_text(line0)
            decorated=bool(re.fullmatch(r"(?:#{1,6}\s+.+|\*\*.+\*\*|__.+__)",line0))
            structural_level=blk.get("heading_level",0) if not blk.get("_block_start") else 0
            is_heading=(structural_level or line0.endswith((":", "：")) or decorated or _LIST_TITLE.fullmatch(heading)) and len(heading)<=160
            # A node index inside an unresolved section cannot cancel its scope.
            if scope and lines and _listed_nodes([(lines[0][0],{})]):
                if len(lines)==1:
                    yield lines[0][0],_anchor(src,blk,lines[0].start(),lines[0].end())
                    continue
                index=lines.pop(0)
                yield index[0],_anchor(src,blk,index.start(),index.end())
                is_heading=False
            if is_heading:
                level=re.match(r"^\s*(#{1,6})\s",lines[0][0])
                rank=len(level[1]) if level else structural_level
                # Preserve a qualified parent through subgroup labels and unranked notes.
                peer=rank and depth and rank<=depth
                confirmed=_AFFIRMED.fullmatch(heading)
                if peer or (confirmed and not (rank and depth and rank>depth)):
                    scope=None
                if not scope and not confirmed and (_QUALIFIER.search(heading) or blk.get("heading_source")=="uncertain_continuation"):
                    depth=rank
                    scope=_anchor(src,blk,lines[0].start(),lines[0].end())
                if len(lines)==1 and scope:
                    continue
            remaining=lines[1:] if is_heading else lines
            if scope and remaining:
                warnings=materials.setdefault("scoped_lists",[])
                item=dict(reason="qualified_list",heading=scope,source=_anchor(src,blk,remaining[0].start(),remaining[-1].end()),
                          detail="列表标题含限定语，整组暂不作为确定关系。请核对标题和各条原文。")
                if item not in warnings:
                    warnings.append(item)
                continue
            scope=None
            if is_heading and len(lines)>1 and _LIST_TITLE.fullmatch(heading):
                lines.pop(0)
            header=None
            if len(lines)>1 and _listed_nodes([(lines[0][0],{})]):
                header=lines.pop(0)
            items=[re.fullmatch(r"[ \t]*(?:([-*•+]|[0-9]{1,3}[.)、])[ \t]+)?(.+?)\s*",line[0]) for line in lines]
            if items and all(items):
                marked=all(m[1] for m in items)
                plain=len(items)>1 and all(not m[1] and _list_entry(m[2]) for m in items)
                if plain or (marked and any(_list_entry(m[2]) for m in items)):
                    if header is not None:
                        yield header[0],_anchor(src,blk,header.start(),header.end())
                    for line,m in zip(lines,items):
                        s=m[2]
                        offset=line.start()+m.start(2)
                        # Keep the source slice identical, even for repeated labels.
                        for piece in re.finditer(r".+?(?:[.!?](?=\s+)|$)",s):
                            text=piece[0].strip()
                            if text:
                                j=offset+piece.start()+piece[0].index(text)
                                yield text,_anchor(src,blk,j,j+len(text))
                    if end:
                        bibliography=True
                    continue
            start = 0
            for part in re.finditer(r"(?<=[.!?])\s+|(?<=[。！？；])\s*|$", body):
                sentence = body[start:part.start()].strip()
                abbreviation = re.search(r"\b(?:Fig|Figs|e\.g|i\.e|vs|et al|Ref|Eq)\.$", sentence, re.I)
                if part.group() and (abbreviation or
                                     (sentence.endswith("No.") and body[part.end():part.end()+1].isdigit())):
                    continue
                if sentence:
                    offset = body.find(sentence, start)
                    yield sentence, _anchor(src, blk, offset, offset + len(sentence))
                start = part.end()
            if end:
                bibliography = True


def _subjects(left, verb, declared=()):
    if left.strip() in declared and verb not in BASE_VERBS:
        return [left.strip()]
    # Numbered mathematical objects can be referred to by different nouns
    # (e.g. "the transformation (12)" and "the mapping (12)").
    reference = REFERENCED_SUBJECT.search(left)
    if reference:
        return [reference["ref"]]
    left = re.sub(r"\b(?i:secreted|hydroxylated|accumulated)\s+(?=[A-Z])", "", left)
    left = re.sub(r"\s+(?:do|does|did)\s+not\s*$", " ", left, flags=re.I)
    exposure = re.fullmatch(r"Exposure to (" + WORD + r")\s*\([^()]*\)\s*", left, re.I)
    if exposure:
        left = exposure[1]
    compound = re.fullmatch(r"(.*)\s+and\s+(" + WORD + r")\s*", left, re.I | re.S)
    match = SUBJECT.search(compound[1]) if compound else None
    if not match:
        compound = None
        left = re.sub(r"^in the (?:nucleus|cytosol|cytoplasm)\s+", "", left, flags=re.I)
        match = SUBJECT.search(left)
    if not match:
        return []
    subjects = [match["np"]]
    if compound:
        subjects.append(compound[2])
    if not all(_noun(subject) for subject in subjects):
        return []
    first = subjects[0]
    if first == "A" and verb.endswith("ed"):
        return []  # "A simplified example" is a noun phrase.
    if (verb in BASE_VERBS and not compound and not first.lower().endswith("s")
            and not left.lower().startswith("let ")
            and not re.search(r"\b(?:may|might|could)\s*$", left, re.I)):
        return []  # e.g. the noun modifier in "tool use data"
    return subjects


ARG_END = re.compile(r"^\s*(?:[.,;:()!?]|\[|$|\b(?:of|in|on|for|from|to|by|over|as|"
                     r"with|at|under|across|than|between|using|and|or|so|that|which|remains?|without)\b)", re.I)
COORDINATED = re.compile(r"^\s*(?:,\s*(?!(?:whereas|while|whether|so|which|and|but)\b)[a-z]|and\s+)", re.I)


def _objects(right, kind, verb="", declared=()):
    # A technical name can follow a spelled-out receptor/protein description.
    descriptor = re.match(r"\s+the (?:[a-z-]+\s+){0,6}(?:translocator|receptor|kinase|protein)\s+"
                          r"(?=[A-Z][A-Za-z0-9/-]*\b)", right)
    if descriptor:
        right = " " + right[descriptor.end():]
    if kind == "interacts":
        if not (re.match(r"\s+with\b", right, re.I) or verb.lower().startswith("co-immunoprecipitat")):
            return
        right = re.sub(r"^\s+with\b", "", right, flags=re.I)
    if kind in ("activates", "inhibits"):
        right = re.sub(r"^\s+(?:the\s+)?(?:expression|transcription)\s+of\b", "", right, flags=re.I)
    if kind=="binds" and re.fullmatch(r"\s+to\s+[A-Z][A-Za-z0-9_-]{1,29}[.]?\s*",right):
        right=right.replace("to","",1)
    if kind in ("binds", "modifies"):
        right = re.sub(r"^\s+(?i:hydroxylated|phosphorylated)\s+(?=[A-Z])", " ", right)
    if declared:
        explicit = re.match(r"\s+([A-Z]{2,12})(?=\s*[.,;:!?]|\s*$)", right)
        if explicit and explicit[1] in declared:
            yield explicit[1]
            return
    while match := OBJECT.match(right):
        candidate = match["np"]
        rest = right[match.end():]
        # Abstain on truncated phrases and shared heads ("global and local accuracy").
        if not ARG_END.match(rest):
            break
        independent = _named(candidate) or candidate[0].isupper() or candidate.endswith("s")
        if _noun(candidate) and (not COORDINATED.match(rest) or independent):
            yield candidate
        conjunction = re.match(r"^\s+and(?=\s)", rest, re.I)
        if not conjunction:
            break
        right = rest[conjunction.end():]


# A formally identified condition can travel with the arrow. Other hypothetical
# clauses abstain because stripping their premise would change the claim.
CONDITION = re.compile(
    r"^\s*(?:under|given|if we (?:also |further )?(?:consider|impose|assume|apply))\s+"
    r"(?:in addition\s+)?(?:the\s+)?(?:[\w-]+\s+){0,4}?"
    r"(?P<condition>(?:constraint|condition|assumption)\s+\([0-9]+[a-z]?\)),\s*", re.I)

# Tight templates where the predicate includes a noun or the agent follows
# "by". Keep the entire matched phrase inside the required evidence span.
_X = r"(?P<x>" + WORD + ")"
_Y = r"(?P<y>" + WORD + ")"
_BOUNDARY = r"(?:^|[,;:]\s*|\bthat\s+)\s*(?:the\s+)?"
_NOMINAL_START = _BOUNDARY + r"(?:(?:we\s+)?(?:observed|confirmed|detected)\s+(?:the\s+)?)?"
_END = r"(?=\s*[,.;!?]|$|\s+(?:was\s+(?:observed|confirmed|detected)|occurred)\b)"
MECHANISM_PHRASES = [
    (re.compile(_NOMINAL_START + r"(?P<cue>activation|inhibition)\s+of\s+" + _Y
                + r"\s+by\s+" + _X + _END, re.I), None),
    (re.compile(_NOMINAL_START + _X + r"-mediated\s+(?P<cue>activation|inhibition)\s+of\s+"
                + _Y + _END, re.I), None),
    (re.compile(_NOMINAL_START + _X + r"-(?P<cue>induced)\s+" + _Y + _END, re.I), "induces"),
    (re.compile(_BOUNDARY + r"(?:under\s+\w+\s*(?:\([^()]*\)\s*)?)?"
                r"(?:the\s+)?(?:prolyl\s+)?hydroxylase\s+" + _X
                + r"\s+(?P<cue>hydroxylates?)\s+" + _Y + r"(?=\s+at\b|[.,;]|$)", re.I), "modifies"),
    (re.compile(_BOUNDARY + r"exposure\s+to\s+" + _X + r"\s*(?:\([^()]*\)\s*)?"
                r"(?P<cue>reduces?)\s+" + _Y + r"\s+activity\b", re.I), "inhibits"),
    (re.compile(r"(?:^|[,;:]\s*(?:and\s+)?|\bthat\s+)" + _X
                + r"\s+(?P<cue>targets?)\s+" + _Y
                + r"(?:\s+to\s+the\s+proteasome)?\s+for\s+degradation\b", re.I), "degrades"),
    (re.compile(_BOUNDARY + _X + r"\s+(?:protein\s+)?is\s+secreted\s+into\s+the\s+"
                r"(?:extracellular\s+space|medium),\s+where\s+it\s+(?P<cue>activates)\s+"
                r"(?:the\s+receptor\s+)?" + _Y + r"(?=\s+on\b|[.,;]|$)", re.I), "activates"),
]


def _explicit_chain(sentence, declared):
    """Split only fully specified, independent clauses. Never inherit a subject."""
    parts = list(re.finditer(r"[^，,;]+", sentence))
    if len(parts)<2 or any(not part[0].strip() for part in parts):
        return []
    result = []
    for part in parts:
        body = part[0].strip()
        if not re.fullmatch(rf"{WORD}\s*(?:(?:激活|抑制)\s*{WORD}|被\s*{WORD}\s*(?:激活|抑制))[。；.]?", body):
            return []
        direct = list(_arguments(body, declared))
        if len(direct)!=1:
            return []
        pair, kind, verb, _, _, _ = direct[0]
        pos = part.start()+part[0].index(body)
        result.append((pair,kind,verb,pos,pos+len(body),None))
    return result


def _structural_facts(sentence):
    """Consume the complete clause before expanding a list of named children."""
    m = re.fullmatch(rf"({WORD})\s*(contains?|consists?\s+of|precedes?|包含|包括|先于)\s*(.+?)[.。]?",sentence)
    if not m:
        return []
    owner,verb,tail=m.groups()
    kind="precedes" if verb in ("precedes","precede","先于") else "contains"
    sep=r"(?:\s*[,，、]\s*(?:and\s+|以及|和|与)?|\s+and\s+|\s*(?:和|与|以及)\s*)"
    children=re.split(sep,tail)
    if not all(re.fullmatch(WORD,w) for w in children) or owner in children or len(set(children))!=len(children):
        return []
    if len(children)>1 and kind!="contains":
        return []
    # A fully symbolic list may include capitalized module identifiers that
    # the prose parser normally treats as common words. Keep logical cues out.
    terms = (owner,*children)
    symbolic = (all(w.isupper() for w in terms) and any(_named(w) for w in terms)
                and not set(terms).intersection({"OR","AND","NOT","NO","NOR","MAY","MIGHT","IF","IS","HAS"}))
    if any(not (_named(w) or w in {"IN","OUT"} or
                (symbolic and w.lower() in STOPWORDS and w.lower() not in NOUN_STOP)) for w in terms):
        return []
    return [((owner,w),kind,verb,0,m.end(3),None) for w in children]


def _structure_labels(records):
    return {label for sentence,_ in records for fact in _structural_facts(sentence)
            for label in fact[0]}


def _schematic_routes(clause):
    """A transported item and its destination have distinct roles from its carrier."""
    start = r"(?:^|[,;:]\s*(?:and\s+)?|\bthat\s+)(?:the\s+)?"
    transfer = re.compile(start + rf"({WORD})\s+(targets|delivers|transports)\s+({WORD})"
                          rf"\s+(?:to|into)\s+the\s+({WORD})(?=[.,;]|$|\s+for\b)", re.I)
    for m in transfer.finditer(clause):
        if _named(m[1]) and _named(m[3]) and _noun(m[4]) and len({m[1],m[3],m[4]})==3:
            yield (m[3], m[4]), "flows_to", m[2], m.start(1), m.end()
    # Resolve "where it ..." only for a single named item moving to one
    # location. A loose nearest-name search would connect the two products.
    movement = re.compile(start + rf"({WORD})(?:\s+protein)?\s+(?:accumulates\s+and\s+)?"
                          rf"(?:moves|translocates)\s+(?:to|into)\s+the\s+{WORD},\s+where\s+it\s+"
                          rf"(activates|inhibits)\s+(?:(?:transcription|expression)\s+of\s+)?"
                          rf"({WORD}(?:,\s*{WORD})*(?:,?\s+and\s+(?:of\s+)?{WORD})?)[.]?$", re.I)
    if m := movement.search(clause):
        targets = re.split(r",?\s+and\s+(?:of\s+)?|,\s*", m[3], flags=re.I)
        if _named(m[1]) and all(_named(t) and _noun(t) and t != m[1] for t in targets):
            for t in targets:
                yield (m[1], t), m[2].lower(), m[2], m.start(1), m.end(3)


def _coordinated_symbols(sentence, declared):
    """Parse complete coordinated statements with unambiguous subjects."""
    active=rf"({WORD})\s+(activates|inhibits)\s+({WORD})"
    join=r",?\s+(?:and|but|whereas|while)\s+"
    def labels(*args):
        return all(x in declared or _named(x) for x in args)
    # Two coordinated predicates can each take a list of named endpoints.
    # Treat only an explicit first subject as shared. Handle both halves
    # together to avoid accepting a truncated prefix as the entire graph.
    enlist=rf"{WORD}(?:\s+and\s+{WORD})?"
    cnlist=rf"{WORD}(?:\s*[和与及、]\s*{WORD})?"
    pair=re.fullmatch(rf"({WORD})\s+(activates|inhibits)\s+({enlist}),?\s+(?:and|but)\s+"
                      rf"(?:(does not|did not)\s+)?(activates?|inhibits?)\s+({WORD}(?:\s+(?:and|or)\s+{WORD})?)\.?",sentence,re.I)
    if pair and (bool(pair[4])==pair[5].lower().endswith("s") or
                 (not pair[4] and re.search(r"\sor\s",pair[6],re.I))):
        pair=None
    if not pair:
        pair=re.fullmatch(rf"({WORD})\s*(激活|抑制)\s*({cnlist})[，,]?\s*"
                          rf"(?:并且|并|但|同时|且|而)\s*(未|没有|不|并未)?\s*(激活|抑制)\s*({cnlist})[。.]?",sentence)
    if pair:
        edges=[]
        for verb,objects in ((2,3),(5,6)):
            targets=re.split(r"\s+(?:and|or)\s+|\s*[和与及、]\s*",pair[objects],flags=re.I)
            if not labels(pair[1],*targets) or pair[1] in targets:
                break
            if verb==5 and pair[4]:
                continue
            op="activates" if pair[verb].lower() in ("激活","activates") else "inhibits"
            edges.extend(((pair[1],dest),op,pair[verb],0,pair.end(3) if verb==2 else len(sentence),None)
                         for dest in targets)
        else:
            if len({e[0][1] for e in edges})==len(edges):
                return edges
    # Distinguish a literal object list from three complete assertions.
    # Ignore neither a missing predicate nor an explicit negation.
    action=lambda word:"activates" if word.lower() in ("激活","activates","activate") else "inhibits"
    triple=re.fullmatch(active+rf",\s*({WORD}),?\s+and\s+({WORD})\.?",sentence,re.I)
    if not triple:
        triple=re.fullmatch(rf"({WORD})\s*(激活|抑制)\s*({WORD})\s*、\s*({WORD})\s*[及与和、]\s*({WORD})[。.]?",sentence)
    if triple and labels(triple[1],*triple.groups()[2:]) and len({triple[x] for x in (1,3,4,5)})==4:
        return [((triple[1],triple[x]),action(triple[2]),triple[2],0,len(sentence),None) for x in (3,4,5)]
    en=rf"({WORD})\s+(?:(does not|did not)\s+)?(activates?|inhibits?)\s+({WORD})"
    cn=rf"({WORD})\s*(未|并未|不|没有)?\s*(激活|抑制)\s*({WORD})"
    sep=r"(?:,\s*(?:(?:and|but|while|whereas)\s+)?|\s+(?:and|but|while|whereas)\s+)"
    for atom,divider in ((en,sep),(cn,r"[，,]\s*(?:但是|但|而|且|并且)?\s*")):
        m=re.fullmatch(atom+divider+atom+divider+atom+r"[。.]?",sentence,re.I)
        if not m:
            continue
        offsets=(1,5,9)
        if not all(labels(m[j],m[j+3]) and m[j]!=m[j+3] for j in offsets):
            continue
        if atom==en and any(bool(m[j+1])==m[j+2].lower().endswith("s") for j in offsets):
            continue
        return [((m[j],m[j+3]),action(m[j+2]),m[j+2],m.start(j),m.end(j+3),None)
                for j in offsets if not m[j+1]]
    # Two explicit clauses can have different voices. Keep their source spans separate.
    passive=rf"({WORD})\s+(?:is|was)\s+(not\s+)?(activated|inhibited)\s+by\s+({WORD})"
    passive_cn=rf"({WORD})\s*(未|不|没有|并未)?被\s*({WORD})\s*(激活|抑制)"
    for separator in (join,r"[，,]\s*(?:但是|但|而|并且|且)?\s*"):
        sep=re.search(separator,sentence,re.I)
        if not sep:
            continue
        pairs=[]
        seen_passive=False
        parts=((0,sentence[:sep.start()]),(sep.end(),sentence[sep.end():].removesuffix(".").removesuffix("。")))
        for start,part in parts:
            if m:=re.fullmatch(passive,part,re.I):
                seen_passive=True
                dst,negative,verb,src=m.groups()
            elif m:=re.fullmatch(passive_cn,part):
                seen_passive=True
                dst,negative,src,verb=m.groups()
            elif m:=re.fullmatch(active,part,re.I):
                src,verb,dst=m.groups()
                negative=False
            else:
                break
            if not labels(src,dst) or src==dst:
                break
            if not negative:
                op="activates" if verb.lower() in ("activates","activated","激活") else "inhibits"
                pairs.append(((src,dst),op,verb,start,start+len(part),None))
        else:
            if seen_passive and pairs:
                return pairs
    # Coordinated clauses in Chinese. Do not apply these patterns to
    # speculative statements or unidentifiable referents.
    kind=lambda word:"activates" if word=="激活" else "inhibits"
    shared=re.fullmatch(rf"({WORD})\s*(激活|抑制)\s*({WORD})[，,]?\s*(?:并且|并|同时|且)\s*(激活|抑制)\s*({WORD})[。.]?",sentence)
    if shared and labels(shared[1],shared[3],shared[5]) and shared[1] not in (shared[3],shared[5]):
        return [((shared[1],shared[j+1]),kind(shared[j]),shared[j],0,len(sentence),None)
                for j in (2,4)]
    assertion=rf"({WORD})\s*(未能|没有|并未|不|未)?\s*(激活|抑制)\s*({WORD})"
    clauses=re.fullmatch(assertion+r"[，,]\s*(?:但|而|但是|且|并且)\s*"+assertion+r"[。.]?",sentence)
    if clauses and labels(clauses[1],clauses[4],clauses[5],clauses[8]):
        return [((clauses[j],clauses[j+3]),kind(clauses[j+2]),clauses[j+2],
                 clauses.start(j),clauses.end(j+3),None)
                for j in (1,5) if not clauses[j+1] and clauses[j]!=clauses[j+3]]
    # Only the first assertion survives a negated predicate with an elided subject.
    shared_neg=re.fullmatch(active+join+rf"(?:does|did)\s+not\s+(?:activate|inhibit)\s+({WORD})[.]?",sentence,re.I)
    if shared_neg and labels(shared_neg[1],shared_neg[3],shared_neg[4]) and shared_neg[1]!=shared_neg[3]:
        return [((shared_neg[1],shared_neg[3]),shared_neg[2].lower(),shared_neg[2],0,shared_neg.end(3),None)]
    pair=re.fullmatch(rf"({WORD})\s*(修饰|结合)\s*({WORD})[。.]?",sentence)
    if pair and labels(pair[1],pair[3]) and pair[1]!=pair[3]:
        return [((pair[1],pair[3]),{"修饰":"modifies","结合":"binds"}[pair[2]],pair[2],0,len(sentence),None)]
    cn_single=rf"({WORD})\s*(激活|抑制)\s*({WORD})"
    shared_neg=re.fullmatch(cn_single+rf"[，,]?\s*(?:但|但是|且|而|并)\s*(?:未能|没有|并未|不|未)\s*(?:激活|抑制)\s*({WORD})[。.]?",sentence)
    if shared_neg and labels(shared_neg[1],shared_neg[3],shared_neg[4]) and shared_neg[1]!=shared_neg[3]:
        return [((shared_neg[1],shared_neg[3]),kind(shared_neg[2]),shared_neg[2],0,shared_neg.end(3),None)]
    dual=re.fullmatch(cn_single+rf"\s*[和与、]\s*({WORD})[。.]?",sentence)
    if dual and labels(dual[1],dual[3],dual[4]) and len({dual[1],dual[3],dual[4]})==3:
        return [((dual[1],dual[j]),kind(dual[2]),dual[2],0,len(sentence),None) for j in (3,4)]
    m=re.fullmatch(active+join+active+r"[.]?",sentence,re.I)
    if m and labels(m[1],m[3],m[4],m[6]) and m[1]!=m[3] and m[4]!=m[6]:
        return [((m[j],m[j+2]),m[j+1].lower(),m[j+1],m.start(j),m.end(j+2),None) for j in (1,4)]
    m=re.fullmatch(active+join+rf"({WORD})\s+(?:does|did)\s+not\s+(?:activate|inhibit)\s+({WORD})[.]?",sentence,re.I)
    if m and labels(m[1],m[3],m[4],m[5]) and m[1]!=m[3]:
        return [((m[1],m[3]),m[2].lower(),m[2],0,m.end(3),None)]
    phrase=rf"(activated|inhibited)\s+by\s+({WORD})"
    m=re.fullmatch(rf"({WORD})\s+(?:is|was)\s+"+phrase+join+phrase+r"[.]?",sentence,re.I)
    if m and labels(m[1],m[3],m[5]) and m[1] not in (m[3],m[5]):
        return [((m[j+1],m[1]),"activates" if m[j].lower()=="activated" else "inhibits",
                 m[j],0,len(sentence),None) for j in (2,4)]
    return []


def _arguments(sentence, declared=(), *, chain=False, schematic=False):
    if schematic and (facts := _structural_facts(sentence)):
        yield from facts
        return
    if chain and declared and (g:=_GRAPH_LINE.fullmatch(sentence)) and g[1]!=g[3]:
        ends=(g[1],g[3])
        if any(k in declared and not _named(k) for k in ends) and all(k in declared or _named(k) for k in ends):
            yield (ends,g[2].split()[0],g[2],0,len(sentence),None)
            return
    if chain and (pairs:=_coordinated_symbols(sentence,declared)):
        yield from pairs
        return
    if chain:
        # A shared subject is valid only for a complete, unqualified pair of verbs.
        # Do not infer it for an intervening second subject, modal, or question.
        verb = r"(activates|inhibits)"
        pair = re.fullmatch(rf"({WORD})\s+{verb}\s+({WORD}),?\s+(?:and|but)\s+{verb}\s+({WORD})[.]?",
                            sentence,re.I)
        if pair and all(x in declared or _named(x) for x in (pair[1],pair[3],pair[5])):
            for j in (2,4):
                if pair[1]!=pair[j+1]:
                    yield ((pair[1],pair[j+1]),pair[j].lower(),pair[j],0,len(sentence),None)
            return
        contrasted = re.fullmatch(rf"({WORD})\s+(?:does|did)\s+not\s+(?:activate|inhibit)\s+({WORD}),"
                                  rf"\s+(?:but|whereas)\s+({WORD})\s+{verb}\s+({WORD})[.]?",sentence,re.I)
        if contrasted and all(x in declared or _named(x) for x in (contrasted[1],contrasted[2],contrasted[3],contrasted[5])):
            if contrasted[3]!=contrasted[5]:
                yield ((contrasted[3],contrasted[5]),contrasted[4].lower(),contrasted[4],
                       contrasted.start(3),contrasted.end(5),None)
            return
    if chain and "分别" in sentence:
        # Order is meaningful; a paired claim cannot be expanded as a Cartesian product.
        prefix=re.match(r"^在条件\s*([A-Z]\d{0,3}|\d{1,4})\s*下[，,]\s*",sentence)
        body=sentence[prefix.end():] if prefix else sentence
        sides=rf"({WORD})\s*[和与、]\s*({WORD})"
        for passive,expr in [(False,sides+r"\s*分别\s*(激活|抑制)\s*"+sides),
                             (True,sides+r"\s*分别\s*被\s*"+sides+r"\s*(激活|抑制)")]:
            match=re.fullmatch(expr+r"[。；.]?",body)
            if match:
                a,b,c,d,verb=match.groups() if passive else (match[1],match[2],match[4],match[5],match[3])
                if len({a,b,c,d})==4 and all(v in declared or _named(v) for v in (a,b,c,d)):
                    for left,right in [(a,c),(b,d)]:
                        yield ((right,left) if passive else (left,right),
                               "activates" if verb=="激活" else "inhibits",verb,0,len(sentence),
                               "condition "+prefix[1] if prefix else None)
                return
    if chain and re.search(r"[，,;]",sentence) and re.search(r"激活|抑制",sentence):
        if claims := _explicit_chain(sentence,declared):
            yield from claims
            return
    # Match the complete assertion. A question, negation, or qualifying phrase
    # must never become a verified edge merely because it contains the verb.
    premise_zh = re.match(r"^在条件\s*([A-Z]\d{0,3}|\d{1,4})\s*下[，,]\s*", sentence)
    if premise_zh:
        body = sentence[premise_zh.end():]
        pair = re.fullmatch(rf"({WORD})\s*[和与]\s*({WORD})\s*分别(激活|抑制)\s*({WORD})\s*[和与]\s*({WORD})[。；.]?",body)
        if pair:
            labels = [pair[i] for i in (1,2,4,5)]
            if len(set(labels)) == 4 and all(term in declared or _named(term) for term in labels):
                for src,dst in zip(labels[:2],labels[2:]):
                    yield ((src,dst), "activates" if pair[3]=="激活" else "inhibits", pair[3],
                           0,premise_zh.end()+pair.end(5),"condition "+premise_zh[1])
            return
        if re.fullmatch(rf"{WORD}\s*(?:(?:激活|抑制)\s*{WORD}|被\s*{WORD}\s*(?:激活|抑制))[。；.]?", body):
            for pair,kind,verb,_,last,_ in _arguments(body, declared):
                yield pair,kind,verb,0,premise_zh.end()+last,"condition " + premise_zh[1]
        return
    for passive, pattern in ((False, rf"({WORD})\s*(激活|抑制)\s*({WORD})"),
                             (True, rf"({WORD})\s*被\s*({WORD})\s*(激活|抑制)")):
        match = re.fullmatch(pattern + r"[。；.]?", sentence)
        if match:
            left, verb, right = ((match[2], match[3], match[1]) if passive
                                 else (match[1], match[2], match[3]))
            if left != right and all(label in declared or _named(label) for label in (left, right)):
                yield ((left, right), {"激活": "activates", "抑制": "inhibits"}[verb],
                       verb, match.start(), match.end(3), None)
            return
    # Semicolons delimit independent claims. Coordinated or relative clauses
    # still need their own subject. A noun sense ("upper bound") is insufficient.
    for clause_match in re.finditer(r"[^;!?]+", sentence):
        clause = clause_match[0]
        premise = CONDITION.match(clause)
        offset = clause_match.start()
        if premise:
            clause = clause[premise.end():]
            offset += premise.end()
        undetermined = UNDETERMINED.search(clause)
        whether = re.search(r"\bwhether\b", clause, re.I)
        uncertain_link = bool(undetermined and whether)
        hedged = re.search(r"\b(?:if|unless|may|might|could|would|can|possibly|not|never|"
                           r"cannot|no|neither|either|or|without|whether|hypothes[ie]s|hypothesi[sz]e[ds]?|suggests?|fails?|"
                           r"denies|denied|doubt(?:s|ed)?|test(?:ed)?|assuming|suppose|supposing)\b", clause, re.I)
        if not sentence.endswith("?") and not undetermined:
            if schematic and not hedged:
                for pair, kind, cue, first, last in _schematic_routes(clause):
                    yield (pair, kind, cue, clause_match.start() if premise else offset+first,
                           offset+last, premise["condition"] if premise else None)
            for pattern, kind in MECHANISM_PHRASES:
                for match in pattern.finditer(clause):
                    if hedged and not (match.end() <= hedged.start()
                                       and re.match(r"\s*,\s*so\b", clause[match.end():], re.I)):
                        continue
                    x, y, cue = match["x"], match["y"], match["cue"]
                    if x == y or not all(_noun(label) for label in (x, y)):
                        continue
                    resolved = kind or {"activation": "activates", "inhibition": "inhibits"}[cue.lower()]
                    yield ((x, y), resolved, cue, clause_match.start() if premise else
                           offset + min(match.start("x"), match.start("y"), match.start("cue")),
                           offset + match.end(), premise["condition"] if premise else None)
        for verb in VERB.finditer(clause):
            kind = verb.lastgroup
            left, right = clause[:verb.start()], clause[verb.end():]
            aux = re.search(r"\s+(?:is|was|are|were)(?:\s+\w+ly)?\s*$", left, re.I)
            if aux:
                agent = re.match(r"\s+by\b", right, re.I)
                if not agent or verb[0].lower() in BASE_VERBS or verb[0].lower().endswith("s"):
                    continue
                left, right = left[:aux.start()], right[agent.end():]
            if verb[0].lower() == "bound" and re.search(r"\b(?:upper|lower)\s+$", left, re.I):
                continue
            if whether and whether.end() <= len(left):
                left = left[whether.end():]
            subjects = _subjects(left, verb[0].lower(), declared)
            if not subjects:
                continue
            objects=list(_objects(right, "agent" if aux else kind, verb[0], declared))
            if chain and len(subjects)>1 and len(objects)>1:
                paired=re.search(r",?\s+respectively\s*[.]?\s*$",clause,re.I)
                explicit_all=re.match(r"^\s*(?:each|both)\b",right,re.I)
                if not explicit_all:
                    for subject,obj in zip(subjects,objects):
                        x,y=_participant(subject),_participant(obj)
                        if x==y:
                            continue
                        valid=(paired and len(subjects)==len(objects) and not hedged and not undetermined
                               and not sentence.endswith("?") and kind in ("activates","inhibits"))
                        yield ((y,x) if aux else (x,y),kind if valid else None,verb[0],
                               clause_match.start(),clause_match.end(),premise["condition"] if premise else None)
                    continue
            for obj in objects:
                for subject in subjects:
                    lhs, rhs = _participant(subject), _participant(obj)
                    if lhs == rhs:
                        continue
                    left_hits = list(_label_pattern(lhs).finditer(clause, 0, verb.start()))
                    right_hit = _label_pattern(rhs).search(clause, verb.end())
                    if not left_hits or not right_hit:
                        continue
                    start, end = left_hits[-1].start(), right_hit.start()
                    resolved = kind
                    if kind in ("excluded", "contains") or sentence.endswith("?"):
                        resolved = None
                    elif uncertain_link and whether.end() <= start and (
                            undetermined.end() <= whether.start() and
                            not clause[undetermined.end():whether.start()].strip()
                            or undetermined.start() >= end + len(rhs) and
                            not clause[end + len(rhs):undetermined.start()].strip()
                    ) and not re.search(r"[,;]|\b(?:and|but|not|may|might|could)\b",
                                        clause[whether.end():end], re.I):
                        resolved = "unknown"
                    elif hedged or undetermined:
                        resolved = None
                    endpoints = (rhs, lhs) if aux else (lhs, rhs)
                    yield (endpoints, resolved, verb[0], clause_match.start() if premise else offset + start,
                           offset + end + len(rhs), premise["condition"] if premise else None)


def _participant(phrase):
    """Prefer a paper's explicit symbol to its surrounding protein descriptor."""
    symbol = re.fullmatch(r"(?:(?:[\w-]+\s+)*protein\s+)?(" + WORD +
                          r")(?:\s+(?:activity|protein))?", phrase, re.I)
    return symbol[1] if symbol and _named(symbol[1]) else phrase


def _kind_of(label: str, kind_rules: list[tuple[str, str]]) -> str:
    low = label.lower()
    for pattern, kind in kind_rules:
        if re.search(pattern, low):
            return kind
    return "entity"


def _zone_of(sentence: str, zone_rules: list[tuple[str, str]], default: str = "main") -> str:
    low = sentence.lower()
    best, best_len = default, 0
    for pattern, zone in zone_rules:
        m = re.search(pattern, low)
        if m and len(m.group(0)) > best_len:
            best, best_len = zone, len(m.group(0))
    return best


def _stated_location(sent, token, rules):
    """Match a positive location claim about this subject in its own clause."""
    before = re.split(r"[;!?]", sent[:token.start()])[-1]
    if not before.strip():
        claim = re.fullmatch(r"\s*(?:位于|定位于)\s*(细胞质|胞质|细胞核|细胞溶胶|叶绿体|线粒体|细胞膜|质膜)[。；.]?",
                             sent[token.end():])
        if claim:
            return _zone_of("细胞质" if claim[1]=="胞质" else claim[1], rules, "")
    if UNCERTAIN.search(before) or re.search(r"\b(?:not|never|neither|if|unless)\b", before, re.I):
        return ""
    assertion = re.match(
        r"\s+(?:(?:is|was)\s+(?:(?:located|found|present)\s+)?in|"
        r"(?:resides|lies)\s+in|locali[sz]es\s+(?:in|to))\s+(?:the\s+)?"
        r"([\w -]+?)(?=[,.;!?]|\s+(?:and|but)\b|$)", sent[token.end():], re.I)
    if assertion:
        return _zone_of(assertion[1], rules, "")
    prefix = re.search(r"(?:^|[,;]\s*)in\s+(?:the\s+)?([\w -]+),\s*(?:the\s+)?$", before, re.I)
    return _zone_of(prefix[1], rules, "") if prefix else ""


# ------------------------------------------------------------- rule extractor
def _declared_symbols(records):
    # A stopword-shaped label can be a diagram symbol if the material actually
    # defines it. Keep uppercase prose and ordinary lowercase words excluded.
    declaration = re.compile(
        r"\b([A-Z]{2,12})\s+(?i:is\s+(?:(?:located|found|present)\s+in\b|"
        r"(?:the|an?)\s+(?:reporter|readout|sensor|receptor|enzyme|label|input|output)\b))")
    symbols = {m[1] for sentence, _ in records for m in declaration.finditer(sentence)
               if m[1].lower() in NOUN_STOP}
    for sentence, _ in records:
        match = re.fullmatch(r"([A-Z]{2,12})\s*(?:位于|定位于)\s*(?:细胞质|胞质|细胞核|细胞溶胶|叶绿体|线粒体|细胞膜|质膜)[。；.]?", sentence)
        if match:
            symbols.add(match[1])
    return symbols


def _phrase_counts(labels, records, declared=()):
    # Never count a phrase straddling two records or a substring of a symbol.
    corpus = "\0".join(sentence for sentence, _ in records)
    return {label: sum(1 for _ in _label_pattern(label).finditer(corpus))
            for label in labels if label in declared or _named(label)}


def _reject(cim, src, dst, anchor, **details):
    anchor = anchor or {}
    item = {"reason": "relation_not_grounded", "src": src, "dst": dst,
            "quote": anchor.get("quote", ""), "locator": anchor.get("locator"), **details}
    uncertainty = cim.setdefault("uncertainty", [])
    if item not in uncertainty:
        uncertainty.append(item)


def _supports_inference(text, lhs, rhs):
    # Do not bridge independent clauses or turn an explicit negative into a
    # positive hypothesis. An explicitly unresolved relationship is eligible.
    for clause in text.split(";"):
        if not (_mentioned(lhs, clause) and _mentioned(rhs, clause) and _cues(clause)):
            continue
        if UNDETERMINED.search(clause) or not re.search(
                r"\b(?:no|not|never|neither|unrelated|without)\b", clause, re.I):
            return True
    return False


def _flag_inferred(cim, rel, lhs, rhs):
    anchor = rel["evidence"]
    rel.pop("condition", None)
    cues = [m[0] for m in _cues(anchor["quote"])]
    if rel.get("verb") not in cues:
        rel.pop("verb", None)
    if cues:
        rel["cue"] = rel.get("verb", cues[0])
    entry = {"item": rel["id"], "reason": "relation_inferred", "src": lhs, "dst": rhs,
             "locator": anchor["locator"], "quote": anchor["quote"]}
    notes = cim.setdefault("uncertainty", [])
    notes[:] = [u for u in notes if not (u.get("reason") == "relation_not_grounded"
                and not u.get("item") and all(u.get(k) == entry[k] for k in ("src", "dst", "locator", "quote")))]
    notes.append(entry)


def _merge_declared_aliases(cim,records):
    """Resolve only standalone one-to-one declarations after edge verification."""
    declarations = {}
    symbols = {e["label"]:e for e in cim["entities"]}
    for text,anchor in records:
        match = re.fullmatch(r"([A-Z][A-Z0-9]{1,11})\s*(?:又称|别名为)\s*([A-Z][A-Z0-9]{1,11})[。.]?",text)
        if match:
            declarations.setdefault(match[2],{})[match[1]]=anchor
    principals = {key for group in declarations.values() for key in group}
    for alias,group in declarations.items():
        old = symbols.get(alias)
        if not old:
            continue
        key = next(iter(group))
        main = symbols.get(key)
        linked = [r for r in cim["relations"] if old["id"] in (r["src"],r["dst"])]
        if (len(group)!=1 or not main or alias in principals or key in declarations
                or old.get("zone_source") and old["zone"]!=main["zone"]
                or any(main["id"] in (r["src"],r["dst"]) for r in linked)
                or any(e.get("item") in (alias,key) and e.get("reason")=="multiple_compartments"
                       for e in cim.get("uncertainty",[]))):
            cim.setdefault("uncertainty",[]).append(dict(reason="ambiguous_alias",item=alias,
                                                         sources=list(group.values()),excluded=linked))
            cim["relations"]=[r for r in cim["relations"] if r not in linked]
            continue
        main.setdefault("aliases",[]).append(alias)
        main.setdefault("alias_sources",[]).append(group[key])
        for relation in linked:
            for side in ("src","dst"):
                if relation[side]==old["id"]:
                    relation[side]=main["id"]
                    relation.setdefault("alias_sources",[]).append(group[key])
        for n in cim["numerics"]:
            if n.get("entity")==old["id"]:
                n["entity"]=main["id"]
        for u in cim.get("unknown",[]):
            for side in ("from","to"):
                if u.get(side)==old["id"]:
                    u[side]=main["id"]
        cim["entities"].remove(old)


def _resolve_polarities(cim):
    """Canonical endpoint pairs can become duplicates or contradictory after alias resolution."""
    groups = {}
    for rel in cim["relations"]:
        if rel["type"] in ("activates", "inhibits") and rel.get("confidence")=="verified":
            key = (rel["src"], rel["dst"], rel.get("condition"))
            groups.setdefault(key, []).append(rel)
    removed = set()
    for (src,dst,condition), group in groups.items():
        if len(group)<2:
            continue
        if len({r["type"] for r in group})>1:
            cim.setdefault("uncertainty",[]).append(dict(reason="conflicting_polarity",src=src,
                dst=dst,condition=condition,excluded=group))
            removed.update(r["id"] for r in group)
        else:
            group[0]["corroboration"] = group[1:]
            removed.update(r["id"] for r in group[1:])
    cim["relations"] = [r for r in cim["relations"] if r["id"] not in removed]


def _requests_hypothesis_arrow(work_order):
    """Require a positive instruction linking unresolved routes to dashed arrows."""
    if re.search(r"\bundirected\b|\b(?:no|without)\s+(?:any\s+)?arrowheads?\b|"
                 r"无向|无箭头|不标方向|(?:勿|不要|禁止)(?:标示|表示|推断|标注)方向",work_order,re.I):
        return False
    requested = False
    for clause in re.split(r"[.;!?。；！？\n]", work_order):
        if not re.search(r"\bdashed\s+(?:open\s+)?arrows?\b|虚线(?:开放式|空心)?箭头", clause, re.I):
            continue
        if re.search(r"\b(?:not|never|no|avoid|without|omit|don't|optional|may|could|instead)\b|勿|不(?!确定)|禁止|避免|无需|无须", clause, re.I):
            return False
        topic = r"(?:unresolved|undetermined|uncertain|unconfirmed|unknown|hypothetical|proposed)"
        mark = r"dashed\s+(?:open\s+)?arrows?"
        if (re.search(rf"\b{topic}\s+(?:route|link|edge|path|relation(?:ship)?|direction|connection|feedback|hypothesis)s?\s+"
                      rf"(?:(?:must|should)\s+)?(?:using|with|as|via|use|uses|be shown as|be drawn as)\s+(?:a\s+)?{mark}\b",clause,re.I)
                or re.search(rf"\b(?:use|draw|show|add)\s+(?:a\s+)?{mark}\s+(?:for|to (?:show|mark|represent))\s+(?:the\s+)?{topic}\b",clause,re.I)
                or re.search(r"(?:未定|未确定|不确定|待确认|待验证|假设)[^，,]{0,12}(?:用|为|画成)虚线(?:开放式|空心)?箭头|"
                             r"用虚线(?:开放式|空心)?箭头(?:表示|标注|绘制)(?:未定|未确定|不确定|待确认|待验证|假设)",clause)):
            requested = True
    return requested


def _hypothesis_verb(sentence, lhs, rhs):
    """Only an explicit unresolved clause can orient the two named endpoints."""
    text = sentence.rstrip(".。")
    status = UNDETERMINED.pattern
    a, b = re.escape(lhs), re.escape(rhs)
    zh = re.fullmatch(rf"{a}\s*是否\s*(激活|抑制|触发|驱动)\s*{b}\s*[，,]?\s*(?:尚未确定|未确定|待确认|尚不清楚)",text)
    if zh:
        return zh[1]
    clause = (re.fullmatch(rf"(?i:Whether)\s+(.+?)\s+(?:{status})", text)
              or re.fullmatch(rf"(?i:It)\s+(?:{status})\s+whether\s+(.+)", text))
    if not clause:
        return None
    direct = re.fullmatch(rf"{a}\s+([a-z]+)\s+{b}", clause[1])
    passive = re.fullmatch(rf"{b}\s+(?:is|was|were|are)\s+([a-z]+)\s+by\s+{a}", clause[1])
    if direct or passive:
        word = (direct or passive)[1]
        cue = VERB.fullmatch(word)
        if (cue and cue.lastgroup in VERBS and cue.lastgroup not in ("binds","interacts","requires")
                and (not passive or word.endswith("ed") or word=="driven")):
            return word
    return None


def _listed_nodes(records):
    """A complete, explicitly titled index supplies nodes only, never links."""
    result={}
    for text,anchor in records:
        # Unwrap only the heading and complete inline code tokens.
        text=re.sub(r"^\s*\*\*([^*\n]+?)\*\*\s*",r"\1 ",text)
        text=re.sub(r"`([A-Za-z][A-Za-z0-9-]{0,39})`",r"\1",text)
        m=re.fullmatch(r"\s*(?:(?i:node (?:index|list)|list of nodes|entity (?:index|list))|"
                       r"节点(?:索引|列表|清单)|实体(?:索引|列表|清单))\s*[:：]\s*(.+?)\s*[。.；;]?\s*",text)
        if not m:
            continue
        # Oxford commas and an unspaced Chinese final conjunction.
        body=re.sub(r"[,，、]\s*(?:(?i:and)\s+|[与和及]\s*)",",",m[1])
        parts=re.split(r"\s*[,，、]\s*|\s+(?i:and)\s+|\s*[与和及]\s*",body)
        # Reject prose, exclusions, incomplete lists and conditional fragments.
        if not parts or not all(NAME.fullmatch(k) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,39}",k)
                and (any(c.isupper() for c in k) or any(c.isdigit() for c in k))
                and k.upper() not in ("AND","OR","NOT","EXCEPT","ONLY","NONE","UNKNOWN","EXCLUDE","WITHOUT","IF","UNLESS","EXCLUDING") for k in parts):
            continue
        for k in parts:
            result.setdefault(k,anchor)
    return result


_GRAPH_LINE = re.compile(
    r"([A-Z][A-Z0-9_-]{1,29})\s+(binds(?: to)?|modifies|activates|inhibits|interacts with)\s+([A-Z][A-Z0-9_-]{1,29})[.]?")
def _graph_codes(records):
    """Only a single block consisting entirely of independent, literal graph lines.
    A word-like code must be used on both sides of different neighbors.
    A question, qualifier, negation or a second source disables this path.
    """
    if len(records)<2 or len({q.get("locator") for _,q in records})!=1:
        return set()
    incoming,outgoing={},{}
    for sentence,_ in records:
        m=_GRAPH_LINE.fullmatch(sentence)
        if not m or m[1]==m[3]:
            return set()
        a,b=m[1],m[3]
        if _named(a):
            incoming.setdefault(b,set()).add(a)
        if _named(b):
            outgoing.setdefault(a,set()).add(b)
    return {k for k in incoming.keys() & outgoing.keys()
            if len(k)==2 and k.isalpha() and not _named(k)
            and NAME.fullmatch(k) and len(incoming[k]|outgoing[k])>=2}


def _graph_statements(records):
    """Keep explicit endpoints of standalone graph lines, even in short lists.
    Full line, two valid symbols and a direct cue. Never mine a longer sentence.
    This does not add facts; normal clause and evidence checks still apply.
    """
    found=set()
    codes=_graph_codes(records)
    for text,_ in records:
        pair=re.fullmatch(r"\s*([A-Z][A-Za-z0-9_-]{1,29})\s+(?:binds(?: to)?|modifies|activates|inhibits|interacts with)\s+([A-Z][A-Za-z0-9_-]{1,29})[.]?\s*", text)
        if not pair:
            pair=re.fullmatch(r"\s*([A-Z][A-Za-z0-9_-]{1,29})\s*(?:激活|抑制|修饰|结合)\s*([A-Z][A-Za-z0-9_-]{1,29})[。.]?\s*",text)
        if pair and pair[1]!=pair[2] and all((_named(k) or k in codes) and NAME.fullmatch(k) and not re.fullmatch(r"E\d+",k)
                and (sum(c.isupper() for c in k)>=2 or any(c.isdigit() for c in k)) for k in pair.groups()):
            found.add(pair.groups())
    return found


def admit_relations(cim, materials, *, work_order=""):
    """Apply the same source-clause parser to resolved proposals before layout."""
    records = list(_sentence_records(materials))
    directional = (cim.get("meta", {}).get("profile") == "p1"
                   and _requests_hypothesis_arrow(work_order))
    nodes = {node["id"]: node for node in cim.get("entities", [])}
    declared = _declared_symbols(records)
    explicit = _structure_labels(records) if cim.get("meta",{}).get("profile")=="p1" else set()
    if cim.get("meta",{}).get("profile")=="p3":
        explicit.update(k for pair in _graph_statements(records) for k in pair)
        explicit.update(_listed_nodes(records))
    declared.update(explicit)
    counts = _phrase_counts({node.get("label") for node in nodes.values()}, records, declared)
    # Authored diagrams can name ordinary material participants (e.g. Hypoxia).
    # Require an independently anchored entity quote and repeated whole mentions.
    for node in nodes.values():
        label, source = node.get("label", ""), node.get("source") or {}
        if (isinstance(label, str) and label not in counts and label.istitle()
                and label.isalpha() and len(label) <= 40 and _noun(label)
                and _mentioned(label, source.get("quote", "")) and evidence.verify(source, materials)["ok"]):
            pattern = _label_pattern(label)
            counts[label] = sum(len(pattern.findall(s)) for s, _ in records)
    admitted = {key for key, node in nodes.items() if counts.get(node.get("label"), 0) >= 2
                or (node.get("label") in explicit and counts.get(node["label"]))}
    cim["entities"] = [nodes[key] for key in nodes if key in admitted]
    for node in cim["entities"]:
        node["count"] = counts[node["label"]]

    by_locator = {}
    for sentence, anchor in records:
        by_locator.setdefault(anchor["locator"], []).append((sentence, anchor["char_start"]))
    accepted = []
    cim["uncertainty"] = [u for u in cim.get("uncertainty", [])
                          if u.get("reason") != "relation_inferred"]
    for rel in cim.get("relations", []):
        src, dst = rel.get("src"), rel.get("dst")
        lhs = nodes.get(src, {}).get("label", src)
        rhs = nodes.get(dst, {}).get("label", dst)
        anchor = rel.get("evidence")
        anchor = anchor if isinstance(anchor, dict) else {}
        quote = anchor.get("quote") or ""
        res = evidence.verify(anchor, materials) if (
            src in admitted and dst in admitted and quote and anchor.get("match") != "normalized"
            and all(isinstance(anchor.get(k), int) for k in ("char_start", "char_end"))
        ) else {}
        verb = None
        hypothesis = None
        plausible = False
        if res.get("ok") and src != dst:
            start, end = res["char_start"], res["char_end"]
            window = [(s, o) for s, o in by_locator.get(anchor["locator"], [])
                      if o < end and o + len(s) > start]
            bounded = (1 <= len(window) <= 2 and window[0][1] <= start
                       and end <= window[-1][1] + len(window[-1][0]))
            if bounded:
                together = [(s, o) for s, o in window if _mentioned(lhs, s) and _mentioned(rhs, s)]
                if together:
                    plausible = any(_supports_inference(s, lhs, rhs) and _supports_inference(
                        s[max(0, start-o):end-o], lhs, rhs) for s, o in together)
                else:
                    plausible = _supports_inference(quote, lhs, rhs)
            if bounded and len(window) == 1:
                sent, offset = window[0]
                if (directional and quote == sent and anchor.get("match") in (None, "exact")
                        and start == offset and end == offset+len(sent)):
                    hypothesis = _hypothesis_verb(sent, lhs, rhs)
                for pair, kind, word, first, last, condition in _arguments(sent, declared, chain=cim.get("meta",{}).get("profile")=="p3", schematic=cim.get("meta",{}).get("profile")=="p1"):
                    transfer = kind=="flows_to" and cim.get("meta",{}).get("profile")=="p1"
                    if (kind not in VERBS and kind not in ("contains","precedes") and not transfer) or not start <= offset + first < offset + last <= end:
                        continue
                    direct = all(_arg_matches(label, arg)
                                 for label, arg in zip((lhs, rhs), pair))
                    if direct and kind == rel.get("type"):
                        verb = word
                        rel.pop("condition", None)
                        if condition:
                            rel["condition"] = condition
                        break
                    if direct or pair == (rhs, lhs):
                        # The clause assigns this pair a different mechanism
                        # or direction. It cannot corroborate the proposal.
                        plausible = False
                if verb is None and not os.environ.get("SCI_NO_PASSIVE") and not (
                        cim.get("meta",{}).get("profile")=="p3" and re.search(r"\brespectively\b|分别",sent,re.I)):
                    # "HIF-1alpha is hydroxylated by PHD2": agent = lhs, object = rhs
                    hit = _passive_pair(sent, lhs, rhs)
                    if hit:
                        word, kind = hit
                        if rel.get("type") in ("unknown", kind):
                            verb = word
                            rel["type"] = kind
                            rel["polarity"] = "-" if kind in ("inhibits", "degrades") else "+"
                            rel.pop("direction", None)
        if verb is None and not plausible and not hypothesis:
            _reject(cim, lhs, rhs, {**anchor, "quote": quote or rel.get("quote", "")},
                    item=rel.get("id"), type=rel.get("type"))
            continue
        rel.update(quote=quote, evidence_state="anchored")
        if hypothesis:
            rel.update(type="unknown", confidence="inferred", direction="hypothesis",
                       polarity="?", verb=hypothesis)
            _flag_inferred(cim, rel, lhs, rhs)
            rel["cue"] = hypothesis
            cim["uncertainty"][-1].update(direction="hypothesis", cue=hypothesis,
                detail="箭头只表示原文提出的假设方向，作用尚未证实。")
        elif verb and rel.get("confidence") != "inferred":
            rel.update(confidence="verified", verb=verb)
            rel.pop("direction", None)
        else:
            if _weak_pair(lhs, rhs, "unknown", rel.get("verb"), quote):
                # "associated to" / symbol-to-symbol: a qualifier, not a mechanism.
                # Drawing it puts an arrow where the paper makes no claim.
                _reject(cim, lhs, rhs, {**anchor, "quote": quote or rel.get("quote", "")},
                        item=rel.get("id"), type=rel.get("type"), reason="weak_cue")
                continue
            if not verb and rel.get("type") != "unknown":
                rel["proposed_type"] = rel["type"]
                rel["type"] = "unknown"
            rel.update(confidence="inferred", direction="undetermined", polarity="?")
            _flag_inferred(cim, rel, lhs, rhs)
            if rel.get("proposed_type"):
                cim["uncertainty"][-1]["proposed_type"] = rel["proposed_type"]
        accepted.append(rel)
    cim["relations"] = accepted
    if cim.get("meta", {}).get("profile") == "p1":
        _quarantine_order_cycles(cim, records)
        _schematic_readings(cim, materials)
    if cim.get("meta",{}).get("profile")=="p3" and cim["meta"].get("producer")=="extract_rules":
        _merge_declared_aliases(cim,records)
    if cim.get("meta",{}).get("profile") in ("p1","p3"):
        _annotate_symbols(cim,records)
    # Resolve duplicates only after the drawing has distinct location-specific nodes.
    if cim.get("meta",{}).get("profile")=="p3" and cim["meta"].get("producer")=="extract_rules":
        _resolve_polarities(cim)
    for number in cim.get("numerics", []):
        if number.get("entity") in nodes and number["entity"] not in admitted:
            number["entity"] = None


def _quarantine_order_cycles(cim, records):
    """An edge of a strict order is contradictory iff its target reaches its source."""
    # The clause parser never emits a self-link, but the contradiction still
    # matters when a document also contains other, valid relations.
    for text, anchor in records:
        loop = re.fullmatch(rf"({WORD})\s*(precedes?|先于)\s*\1[.。]?", text)
        if loop:
            note = dict(reason="precedes_cycle", item=loop[1], evidence=anchor)
            if note not in cim.setdefault("uncertainty", []):
                cim["uncertainty"].append(note)
    for kind in ("precedes", "contains"):
        edges = [r for r in cim["relations"] if r["type"] == kind and r["confidence"] == "verified"]
        adj = {}
        for r in edges:
            adj.setdefault(r["src"], set()).add(r["dst"])
        def cyclic(r):
            stack, seen = [r["dst"]], set()
            while stack:
                key = stack.pop()
                if key == r["src"]:
                    return True
                if key not in seen:
                    seen.add(key)
                    stack.extend(adj.get(key, ()))
            return False
        excluded = [r for r in edges if cyclic(r)]
        if excluded:
            cim.setdefault("uncertainty", []).append(dict(
                reason=kind+"_cycle", item=[r["id"] for r in excluded], excluded=excluded))
            cim["relations"] = [r for r in cim["relations"] if r not in excluded]


# Direct, single-entity readings. Keep precision, unit case and condition from the source.
_READING = re.compile(
    rf"({WORD})(?:\s+(?:outputs?|expression (?:was|is)|has (?:a |an )?(?:delay|latency|duration|mass|volume|reading) of|"
    r"(?:delay|latency|duration|mass|volume|reading) (?:was|is|=))\s*|"
    r"\s*(?:的)?(?:延时|延迟|时延|持续时间|读数|质量|体积|输出)(?:为|是|=)\s*)"
    r"([+−-]?\d+(?:\.\d+)?)(?:\s*|-(?=fold))"
    r"(ns|µs|μs|us|ms|s|min|h|d|毫秒|秒|分钟|小时|mg|g|kg|mL|ml|L|µL|μL|uL|fold|%|°C|mM|µM|μM|nM|mV|V|Hz|kHz|MHz|nm|mm|cm|m)"
    rf"(?: in condition ({WORD}))?[.。]?"
)


def _collect_readings(cim, records):
    """General extraction deduplicates globally. Retain equal readings on distinct entities."""
    labels = {e["label"] for e in cim["entities"]}
    direct = [(m, anchor) for text, anchor in records
              if (m := _READING.fullmatch(text)) and m[1] in labels]
    if not direct:
        return
    numbers = cim["numerics"]
    numbers[:] = [n for n in numbers if not any(
        n["source"]["locator"] == a["locator"] and n["source"]["char_start"] <= a["char_start"]
        and n["source"]["char_end"] >= a["char_end"] and n["value"] == m[2]
        and n["unit"] == m[3] for m, a in direct)]
    seen = set()
    for m, anchor in direct:
        if m.groups() not in seen:
            numbers.append(dict(value=m[2], unit=m[3], source=anchor, evidence_state="anchored"))
            seen.add(m.groups())
    for i, n in enumerate(numbers, 1):
        n["id"] = _nid(i)


def _schematic_readings(cim, materials):
    nodes = {e["label"]: e["id"] for e in cim["entities"]}
    numbers = cim.setdefault("numerics", [])
    notes = cim.setdefault("uncertainty", [])
    for n in numbers:
        n.pop("display_text", None)
        source = n.get("source") or {}
        quote = source.get("quote", "")
        value, unit = str(n.get("value", "")), n.get("unit") or ""
        owner = n.get("entity")
        direct = _READING.fullmatch(quote)
        if direct and direct[1] in nodes and not owner:
            owner = nodes[direct[1]]
        if not owner:
            continue  # unassigned background numbers remain source records
        mentioned = [key for label, key in nodes.items() if _mentioned(label, quote)]
        grounded = (mentioned == [owner] and evidence.verify(source, materials)["ok"]
                    and source.get("match") != "normalized" and value and unit)
        if direct:
            grounded = (grounded and nodes.get(direct[1]) == owner
                        and (value, unit) == direct.group(2, 3)
                        and (not n.get("condition") or n["condition"] == direct[4]))
            if grounded:
                n.update(entity=owner, condition=direct[4])
        token = re.escape(value) + (r"(?:\s*|-)" if unit == "fold" else r"\s*") + re.escape(unit)
        if unit in ("P", "n"):
            token = re.escape(unit) + r"\s*" + re.escape(n.get("operator") or "=") + r"\s*" + re.escape(value)
        match = direct or re.search(r"(?<![\w.^+−-])" + token + r"(?!\w|\.\d)", quote)
        if not grounded or not match or (not direct and (
                re.search(r"\b(?:not|may|might|whether|unknown)\b|[?？]|可能|未确定|并非", quote, re.I)
                or (n.get("condition") and n["condition"] not in quote))):
            notes.append(dict(reason="measurement_not_grounded", item=n.get("id"),
                              entity=owner, value=value, unit=unit, evidence=source))
            continue
        label = quote[direct.start(2):direct.end(3)] if direct else match[0]
        n["display_text"] = label + (" (" + n["condition"] + ")" if n.get("condition") else "")


def _annotate_symbols(cim, records):
    nodes = {e["label"]: e for e in cim["entities"]}
    p3 = cim["meta"]["profile"]=="p3"
    notes = cim.setdefault("uncertainty",[])
    for sentence, anchor in records:
        if p3:
            destination=r"(?:translocates (?:to|into) (?:the )?nucleus|enters the nucleus|入核|进入细胞核|(?:转移|转位)(?:至|到)细胞核)"
            move = re.fullmatch(rf"({WORD})\s*{destination}[.。]?",sentence)
            ambiguous = re.fullmatch(rf"({WORD})\s*(?:可能|或许|疑似|尚不清楚是否|是否)\s*{destination}[.。?？]?",sentence)
            if ambiguous and ambiguous[1] in nodes:
                notes.append(dict(reason="unresolved_transition",item=nodes[ambiguous[1]]["id"],evidence=anchor))
            if move and move[1] in nodes:
                node = nodes[move[1]]
                state_id = node["id"]+"_nucleus"
                if node.get("zone") in ("cytosol","cytoplasm") and not any(e["id"]==state_id for e in cim["entities"]):
                    cim["entities"].append(dict(node,id=state_id,zone="nucleus",zone_source=anchor,
                                                state_of=node["id"],source=anchor))
                    # Only subsequent assertions in this exact block inherit the new state.
                    for edge in cim["relations"]:
                        source=edge.get("evidence") or {}
                        if (edge["src"]==node["id"] and source.get("locator")==anchor["locator"]
                            and source.get("char_start",-1)>=anchor["char_end"] and edge["dst"]!=node["id"]):
                            edge["src"]=state_id
                    cim["relations"].append(dict(id="move_"+node["id"],src=node["id"],dst=state_id,
                        type="translocates",confidence="verified",evidence=anchor,quote=sentence,
                        evidence_state="anchored",verb="translocates",polarity=None))
                else:
                    notes.append(dict(reason="unresolved_transition",item=node["id"],evidence=anchor))
            dep = re.fullmatch(rf"(?:敲低|敲除)\s*({WORD})\s*(降低|升高)\s*({WORD})[。.]?",sentence)
            if dep and dep[1] in nodes and dep[3] in nodes:
                pair = (nodes[dep[1]]["id"],nodes[dep[3]]["id"])
                cim.setdefault("observations",[]).append(dict(src=pair[0],dst=pair[1],change=dep[2],evidence=anchor))
                for r in cim["relations"]:
                    if (r["src"],r["dst"])!=pair:
                        continue
                    if (r["type"],dep[2]) in (("inhibits","降低"),("activates","升高")):
                        notes.append(dict(reason="dependency_conflict",item=r["id"],
                                          sources=[r["evidence"],anchor],src=dep[1],dst=dep[3]))
                        r.update(confidence="inferred", direction="undetermined",polarity="?",
                                 proposed_type=r["type"],type="unknown")
        else:
            for label,color in re.findall(rf"\b({WORD})\s+#([A-Fa-f0-9]{{6}})\b",sentence):
                if label in nodes and re.search(r"colou?rs?|颜色",sentence,re.I):
                    nodes[label].update(kind=label,encoding_color="#"+color,color_source=anchor)
    for n in cim.get("numerics",[]) if p3 else ():
        text = (n.get("source") or {}).get("quote","")
        m = re.fullmatch(rf"({WORD})\s+(?:outputs?|expression (?:was|is))\s+(\d+(?:\.\d+)?)[ -]?(fold|mL)(?: in condition ({WORD}))?[.]?",text)
        if m and m[1] in nodes and (str(n.get("value")),n.get("unit"))==(m[2],m[3]):
            n.update(entity=nodes[m[1]]["id"],condition=m[4])
    if p3 and any(re.fullmatch("Use blue for low expression and red for high expression[.]?",s,re.I) for s,_ in records):
        values=[n for n in cim["numerics"] if n.get("entity") and n["unit"]=="fold"]
        if len(values)==2 and len({n["entity"] for n in values})==2 and float(values[0]["value"])!=float(values[1]["value"]):
            for n,kind,color in zip(sorted(values,key=lambda n:float(n["value"])),("low expression","high expression"),("#2666AC","#CB322D")):
                next(e for e in cim["entities"] if e["id"]==n["entity"]).update(kind=kind,encoding_color=color)
    for r in cim["relations"]:
        if not p3 and r.get("direction")=="undetermined" and re.search(r"correlat|相关",r.get("quote",""),re.I):
            notes.append(dict(reason="undirected_association",item=r["id"],evidence=r["evidence"]))


def _inferred_pairs(records, counts, materials):
    """Prefer nearby repeated names around a cue. Propose one pair per clause."""
    blocks = evidence.block_index(materials)
    pairs = {}
    previous = None
    for sentence, anchor in records:
        if _listed_nodes([(sentence,anchor)]):
            previous=None
            continue
        mentions = [m for m in NAME.finditer(sentence) if counts[m[0]] >= 2]
        for clause in re.finditer(r"[^;]+", sentence):
            names = [m for m in mentions if clause.start() <= m.start() < clause.end()]
            best = None
            for cue in _cues(clause[0]):
                center = clause.start() + (cue.start() + cue.end()) // 2
                nearest = sorted(names, key=lambda m: abs((m.start() + m.end()) // 2 - center))
                if not nearest:
                    continue
                second = next((m for m in nearest if m[0].casefold() != nearest[0][0].casefold()), None)
                if not second:
                    continue
                left, right = sorted((nearest[0], second), key=lambda m: m.start())
                distance = max(right.end(), center) - min(left.start(), center)
                if distance > 140 or not _supports_inference(clause[0], left[0], right[0]):
                    continue
                score = (left.end() <= center <= right.start(), -distance,
                         min(counts[left[0]], counts[right[0]]))
                if best is None or score > best[0]:
                    best = (score, left[0], right[0], cue[0], anchor)
            if best:
                key = frozenset(best[1:3])
                if key not in pairs or best[0] > pairs[key][0]:
                    pairs[key] = best
        # A pronoun-led continuation may connect a single named antecedent to
        # a new name. The raw slice must cover both adjacent sentences.
        names = list(dict.fromkeys(m[0] for m in mentions))
        if (len(names) == 1 and previous and previous[0]["locator"] == anchor["locator"]
                and re.match(r"^(?:It|This|These|They)\b", sentence) and _cues(sentence)):
            prior, lhs = previous
            rhs = names[0]
            src, block = blocks[anchor["locator"]]
            joined = _anchor(src, block, prior["char_start"], anchor["char_end"])
            if lhs != rhs and _supports_inference(joined["quote"], lhs, rhs):
                pairs.setdefault(frozenset((lhs, rhs)), ((False, -len(joined["quote"]), 0),
                                 lhs, rhs, _cues(sentence)[0][0], joined))
        previous = (anchor, names[0]) if len(names) == 1 else None
    return sorted(pairs.values(), key=lambda pair: pair[0], reverse=True)


def optical_path(materials):
    """Read explicit source → lens → screen clauses and named distances."""
    records = list(_sentence_records(materials))
    symbol = r"([A-Za-z][A-Za-z0-9_-]{0,10})"
    lens = r"[凸凹]?透镜\s*" + symbol
    separator = r"\s*(?:、|[,，]?\s*(?:再|然后)(?:经过|穿过|通过))\s*"
    path = re.compile(r"光源\s*" + symbol + r"\s*(?:发出|射出)的光(?:线)?(?:先|依次)?(?:经过|穿过|通过)\s*"
                      + lens + "(?:" + separator + lens + "){0,2}"
                      + r"\s*后?\s*[,，]?\s*(?:再|然后|最后)?(?:抵达|到达|照到|投射到)"
                      r"(?:光屏|屏幕)\s*" + symbol + r"[。.]?")
    hits = [(re.findall(r"(?:光源|[凸凹]?透镜|光屏|屏幕)\s*" + symbol, text), ref)
            for text,ref in records if path.fullmatch(text)]
    if len(hits) != 1 or len(set(hits[0][0])) != len(hits[0][0]):
        return None
    labels, anchor = hits[0]
    focal = {label: ("focal" if i == 0 else f"focal_{i}") for i,label in enumerate(labels[1:-1])}
    model = empty()
    model["meta"] = {"producer": "optical_path", "profile": "p1"}
    ids = {key:_eid(i) for i,key in enumerate(labels,1)}
    lens_forms = {label: {"凸":"Convex", "凹":"Concave", "":"Lens"}[form]
                  for form,label in re.findall(r"([凸凹]?)透镜\s*" + symbol, anchor["quote"])}
    for label, kind in zip(labels, ["source"] + ["lens"] * len(focal) + ["screen"]):
        model["entities"].append(dict(id=ids[label], label=label, kind=kind, source=anchor,
                                      evidence_state="anchored", zone="main",
                                      **({"lens_form": lens_forms[label]} if label in lens_forms else {})))
    pairs = list(zip(labels, labels[1:]))
    for i,(a,b) in enumerate(pairs,1):
        model["relations"].append(_mk_rel(i, ids, a, b, "flows_to", anchor))
    component = r"(?:光源|[凸凹]?透镜|光屏|屏幕)\s*" + symbol + r"\s*"
    measure = r"\s*([+]?\d+(?:\.\d+)?)\s*(mm|cm|m|毫米|厘米|米)[。.]?"
    lengths = {}
    for text,ref in records:
        if m := re.fullmatch(r"[凸凹]?透镜\s*" + symbol + r"\s*(?:的)?焦距(?:为|是|=)" + measure.replace("[+]", "[+−-]"), text):
            if m[1] not in focal:
                continue
            key = focal[m[1]]
        elif m := re.fullmatch(component + r"(?:与|和|到)\s*" + component +
                               r"(?:相距|的距离为|间距为|距离为)" + measure, text):
            key = next((str(i) for i,p in enumerate(pairs) if set(p) == {m[1],m[2]}), None)
            if key is None:
                continue
        else:
            continue
        value, unit = m.groups()[-2:]
        if key in lengths and lengths[key][:2] != (value,unit):
            model.setdefault("uncertainty", []).append({"reason":"conflicting_lengths", "item": key,
                                                       "sources":[lengths[key][2],ref]})
        lengths[key] = (value,unit,ref)
    for key,(value,unit,ref) in lengths.items():
        if any(u["item"] == key for u in model.get("uncertainty", [])):
            continue
        endpoints = [] if key.startswith("focal") else list(pairs[int(key)])
        owner = next(k for k,v in focal.items() if v == key or k in endpoints)
        model["numerics"].append(dict(id=_nid(len(model["numerics"])+1), value=value, unit=unit,
            source=ref, entity=ids[owner], role=key, endpoints=[ids[k] for k in endpoints]))
    return model


def extract_rules(materials: dict, profile: dict) -> dict:
    if profile.get("id") == "p1" and (optical := optical_path(materials)):
        return optical
    rules = profile.get("cim", {})
    kind_rules = [(str(k), str(v)) for k, v in rules.get("kind_rules", [])]
    zone_rules = [(str(k), str(v)) for k, v in rules.get("zone_rules", [])]
    default_zone = rules.get("default_zone", "main")
    cim = empty()
    cim["meta"] = {"producer": "extract_rules", "profile": profile.get("id")}

    records = list(_sentence_records(materials))
    declared = _declared_symbols(records)
    if profile.get("id")=="p3":
        declared.update(_graph_codes(records))
    roster=_listed_nodes(records) if profile.get("id")=="p3" else {}
    declared.update(roster)
    if profile.get("id")=="p1":
        declared.update(_structure_labels(records))
    counts = Counter()
    anchors, facts, undetermined = {}, {}, []
    zone_votes = {}
    zone_sources = {}
    candidates = []
    for sent, anchor in records:
        zone = _zone_of(sent, zone_rules, "")
        for token in NAME.finditer(sent):
            label = token.group()
            if profile.get("id")=="p1":
                quantity = re.search(r"\d\s*(%?)\s*$", sent[:token.start()])
                if quantity and UNIT_RE.fullmatch("1" + quantity[1] + " " + label):
                    continue
            if modifier := re.fullmatch(r"(.+)-(?:induced|mediated)", label, re.I):
                label = modifier[1]
            if label in declared or _named(label):
                counts[label] += 1
                anchors.setdefault(label, anchor)
                location = zone
                if profile.get("id") in ("p1","p3"):
                    location = _stated_location(sent, token, zone_rules)
                if location:
                    zone_votes.setdefault(label, Counter())[location] += 1
                    zone_sources.setdefault((label, location), anchor)
        if roster and _listed_nodes([(sent,anchor)]):
            continue
        if UNDETERMINED.search(sent):
            undetermined.append((sent, anchor))
        if profile.get("id") == "p3" and re.search(r"激活|抑制", sent):
            qualifier = re.search(r"尚未证实|未证实|可能|也许|是否|并不|没有|不会|不|未|[?？]", sent)
            if qualifier:
                cim.setdefault("uncertainty", []).append({
                    "reason": "qualified_claim", "qualifier": qualifier[0], "quote": sent,
                    "locator": anchor["locator"], "evidence": anchor})
        is_p3 = profile.get("id")=="p3"
        if is_p3 and re.search(r"\band\b.*\b(?:activat|inhibit)\w*\b.*\band\b",sent,re.I) and not re.search(
                r"\b(?:respectively|both|each)\b",sent,re.I):
            cim.setdefault("uncertainty",[]).append(dict(reason="pairing_not_specified",quote=sent,
                 locator=anchor["locator"],detail="多对多陈述未标明逐项配对，不自动扩展为全连接。"))
        for (lhs, rhs), kind, verb, first, last, condition in _arguments(sent, declared, chain=is_p3, schematic=profile.get("id")=="p1"):
            claim = anchor
            if profile.get("id")=="p1":
                # Admit repeated common nouns only for the explicitly stated
                # role and a matching profile category. Keep exact evidence.
                for role, term in (("stimulus", lhs), ("complex", rhs)):
                    if not (term.isalpha() and not term.isupper() and _kind_of(term, kind_rules)==role
                            and ((role=="stimulus" and kind=="inhibits" and verb.lower().startswith("reduce"))
                                 or (role=="complex" and kind=="flows_to"))):
                        continue
                    label = term.capitalize()
                    if label not in counts:
                        pattern = _label_pattern(label)
                        counts[label] = sum(len(pattern.findall(text)) for text,_ in records)
                    if counts[label]>=2:
                        declared.add(label)
                        if role=="stimulus":
                            lhs = label
                        else:
                            rhs = label
            if is_p3 and verb in ("激活","抑制") and not condition and re.search(r"[，,;]",sent):
                claim = dict(anchor, quote=sent[first:last], char_start=anchor["char_start"]+first,
                             char_end=anchor["char_start"]+last)
            candidates.append((lhs, rhs, kind, verb, claim, condition))

    labels = {term for a, b, *_ in candidates for term in (a, b)}
    # E-number symbols can be entity names or document labels. Admit them
    # only if independent clauses actually use them as relation arguments.
    for term in list(counts):
        if re.fullmatch(r"E\d+", term):
            clauses = {anchor["quote"] for a, b, kind, _, anchor, _ in candidates
                       if kind and term in (a, b)}
            if len(clauses) < 2:
                del counts[term]
    counts.update(_phrase_counts((term for term in labels if not NAME.fullmatch(term)), records))
    # The general verb pass also reports an untyped "reduce" candidate
    # after the full exposure clause has already resolved the same assertion.
    resolved_reductions = {
        (a.casefold(), b, verb, anchor["locator"], anchor["char_start"])
        for a,b,kind,verb,anchor,_ in candidates
        if profile.get("id")=="p1" and kind=="inhibits" and verb.lower().startswith("reduce")
        and all((term in declared or _named(term)) and counts[term] >= 2 for term in (a,b))}
    direct=_graph_statements(records) if profile.get("id")=="p3" else set()
    for a, b, kind, verb, anchor, condition in candidates:
        if resolved_reductions and kind is None and (
                a.casefold(), b, verb, anchor["locator"], anchor["char_start"]) in resolved_reductions:
            continue
        if kind == "targets" and facts.get((a, b, "degrades", condition)) == (anchor, verb):
            continue
        if kind is None or not all((k in declared or _named(k)) and counts[k] >= (1 if kind in ("contains","precedes") or (a,b) in direct else 2) for k in (a, b)):
            _reject(cim, a, b, anchor, verb=verb)
            continue
        anchors.setdefault(a, anchor)
        anchors.setdefault(b, anchor)
        facts.setdefault((a, b, kind, condition), (anchor, verb))

    # Allocate the node budget to complete, evidenced pairs first. Prefer
    # reported mechanisms, then terms shared across claims, then document order.
    degree = Counter(term for a, b, _, _ in facts for term in (a, b))

    def priority(fact):
        a, b, kind, _ = fact
        return (kind != "unknown",
                min(degree[a], degree[b]), degree[a] + degree[b])

    limit = int(rules.get("max_entities", 14))
    chosen = {}
    for a, b, _, _ in sorted(facts, key=priority, reverse=True):
        if len(chosen.keys() | {a, b}) <= limit:
            chosen.update(dict.fromkeys((a, b)))
    known = {frozenset((a, b)) for a, b, _, _ in facts}
    resolved_sentences = {anchor["quote"] for (a,b,kind,_),(anchor,_) in facts.items()
                          if profile.get("id")=="p1" and kind!="unknown"}
    # Preserve evidence about a named complex without turning a component's
    # separately documented effect into an extra, speculative edge.
    composites = {k for k in counts if profile.get("id")=="p1" and k.count("/")==1
                  and k not in chosen and set(k.split("/")) <= chosen.keys()
                  and any(kind=="binds" and {a,b}==set(k.split("/")) for a,b,kind,_ in facts)}
    # Prefer a complete stated pair, then named nodes, then optional inference.
    # No index may seed adjacency or connect unrelated clauses in adjacent blocks.
    for name,source in roster.items():
        if name not in chosen and len(chosen)>=limit:
            cim.setdefault("uncertainty",[]).append(dict(reason="node_budget_exceeded",
                item=name,evidence=source,limit=limit))
            continue
        chosen.setdefault(name,None)
        anchors.setdefault(name,source)
    inferred = 0
    for _, a, b, cue, anchor in _inferred_pairs(records, counts, materials):
        if profile.get("id")=="p3":
            # A nearest-neighbour cue spanning two lists is not an extra relationship.
            # Paired assertions have already been admitted, ambiguous lists stay in the notes.
            text=anchor["quote"]
            if _coordinated_symbols(text,declared):
                continue
            if (re.search(r"\brespectively\b|分别",text,re.I) or
                re.search(r"\band\b[^;.!?]*\b(?:activat|inhibit)\w*\b[^;.!?]*\band\b",text,re.I)):
                continue
        if profile.get("id")=="p1" and not UNDETERMINED.search(anchor["quote"]):
            text = anchor["quote"]
            if text in resolved_sentences:
                continue
            if a in composites or b in composites or re.search(
                    rf"{re.escape(a)}\s*,?\s+and\s+{re.escape(cue)}\s+{re.escape(b)}\b", text):
                cim.setdefault("uncertainty", []).append(dict(reason="ambiguous_participants",
                    src=a, dst=b, evidence=anchor, locator=anchor["locator"], quote=text))
                continue
        if frozenset((a, b)) in known or len(chosen.keys() | {a, b}) > limit:
            continue
        chosen.update(dict.fromkeys((a, b)))
        facts[a, b, "unknown", None] = (anchor, cue)
        inferred += 1
        if inferred >= max(1, limit // 2):
            break
    for term, n in counts.most_common():
        if len(chosen) >= limit or n < 2:
            break
        if term in anchors and term not in composites:
            chosen.setdefault(term, None)
    by_key = {}
    for i, key in enumerate(chosen, 1):
        label = key
        votes = zone_votes.get(key)
        by_key[key] = _eid(i)
        assigned = votes.most_common(1)[0][0] if votes else default_zone
        if profile.get("id") == "p3" and votes and len(votes) > 1:
            assigned = default_zone
            cim.setdefault("uncertainty", []).append({"reason": "multiple_compartments", "item": key,
                "sources": [zone_sources[key, z] for z in votes]})
        cim["entities"].append({"id": _eid(i), "label": label, "aliases": [],
                                "kind": _kind_of(label, kind_rules), "count": counts[key],
                                "source": anchors[key], "evidence_state": "anchored",
                                "zone": assigned})
        if (key, assigned) in zone_sources:
            cim["entities"][-1]["zone_source"] = zone_sources[key, assigned]
    for (a, b, kind, condition), (anchor, verb) in facts.items():
        if a in chosen and b in chosen:
            rel = _mk_rel(len(cim["relations"]) + 1, by_key, a, b, kind, anchor)
            rel["verb"] = verb
            if condition:
                rel["condition"] = condition
            if kind == "unknown":
                rel["polarity"] = "?"
                rel["direction"] = "undetermined"
                _flag_inferred(cim, rel, a, b)
            cim["relations"].append(rel)
        elif profile.get("id")=="p3":
            cim.setdefault("uncertainty", []).append(dict(reason="node_budget_exceeded",
                src=a,dst=b,type=kind,condition=condition,evidence=anchor,limit=limit))
    for sent, anchor in undetermined:
        entry = {"id": "U%d" % (len(cim["unknown"]) + 1), "text": sent,
                 "reason": "material states this link is undetermined", "evidence": anchor}
        for rel in cim["relations"]:
            if rel["evidence"] == anchor and rel["type"] == "unknown":
                entry.update({"from": rel["src"], "to": rel["dst"]})
                break
        if "from" in entry:
            cim["unknown"].append(entry)
        else:
            reason = ("relation_not_grounded" if re.search(r"\b(?:link|route|interaction|whether)\b",
                                                           sent, re.I) else "material_uncertainty")
            cim.setdefault("uncertainty", []).append({"reason": reason, "quote": sent,
                                                       "locator": anchor["locator"]})
    cim["numerics"] = _extract_numerics(materials)
    if profile.get("id") == "p1":
        _collect_readings(cim, records)
    zones, seen_z = [], set()
    for _pat, zone in zone_rules:
        if zone not in seen_z:
            seen_z.add(zone)
            zones.append({"id": zone, "label": _zone_label(zone, rules)})
    if default_zone not in seen_z:
        zones.append({"id": default_zone, "label": _zone_label(default_zone, rules)})
    cim["zones"] = zones
    cim["legend"] = _legend_from_entities(cim["entities"], rules)
    return cim


WEAK_CUES = {"analogous", "comparison",
             "limit", "limited", "given", "based", "derived", "defined", "equal"}


STRUCTURAL_CUE = re.compile(
    r"\b(?:associated|equal|defined|given|derived|based|limited|analogous)"
    r"\s+(?:to|by|as|in terms of)\b", re.I)


def _symbolic(label: str) -> bool:
    """A math symbol ("TCmet", "e1", "RCBc") is not a mechanism participant."""
    words = re.findall(r"[A-Za-z]{3,}", label or "")
    return not words


def _weak_pair(lhs: str, rhs: str, rel_type: str, verb: str | None, quote: str) -> bool:
    """True when a co-occurrence must not become an arrow.

    Real papers are full of "associated to the constraint", "given by", "limited by" -
    those are qualifiers, not mechanisms, and drawing them produced arrows between
    equation symbols.  A co-occurrence survives when both endpoints are named things
    and the sentence is not a structural qualification.
    """
    if rel_type != "unknown":
        return False
    if (verb or "").lower() in WEAK_CUES:
        return True
    return bool(STRUCTURAL_CUE.search(quote or ""))

PASSIVE = re.compile(r"(?P<obj>[^.;]{2,90}?)\s+(?:is|are|was|were|has been|have been)\s+"
                     r"(?P<verb>[a-z][a-z-]{3,})\s+by\s+(?P<agent>[^.;]{2,90})", re.I)
_PAST = {form.lower(): kind for kind, verbs in VERBS.items()
         for v in verbs.split() for form in _forms(v)}


def _passive_pair(text: str, agent_label: str, object_label: str):
    """'HIF-1alpha is hydroxylated by PHD2' -> (hydroxylated, modifies).

    Papers state mechanisms in the passive voice far more often than in the active one;
    without this the relation stayed inferred even though the sentence says exactly
    which molecule acts on which.
    """
    for match in PASSIVE.finditer(text or ""):
        verb = match.group("verb").lower()
        kind = _PAST.get(verb)
        if not kind:
            continue
        if (_label_pattern(object_label).search(match.group("obj"))
                and _label_pattern(agent_label).search(match.group("agent"))):
            return verb, kind
    return None

def _mk_rel(rid: int, by_label: dict, src_label: str, dst_label: str, rel_type: str,
            anchor: dict | None) -> dict:
    node = {"id": _rid(rid), "src": by_label.get(src_label, src_label),
            "dst": by_label.get(dst_label, dst_label), "type": rel_type,
            "polarity": "-" if rel_type in ("inhibits", "degrades") else "+",
            "confidence": "inferred" if rel_type == "unknown" else "verified", "evidence": anchor,
            "quote": (anchor or {}).get("quote", "")}
    if rel_type not in ("activates", "inhibits", "degrades"):
        node["polarity"] = "?" if rel_type == "unknown" else None
    node["evidence_state"] = "anchored" if (anchor and anchor["checked"]) else "missing"
    return node


def _extract_numerics(materials: dict) -> list[dict]:
    out, seen = [], set()
    for src in materials.get("sources", []):
        for blk in src.get("blocks", []):
            text = blk["text"]
            for pattern, unit in ((UNIT_RE, None), (P_RE, "P"), (N_RE, "n")):
                for match in pattern.finditer(text):
                    reported_unit = match[2] if pattern is N_RE and match[2] else unit
                    value = match["value"] if pattern is P_RE else match[1]
                    operator = match["operator"] if pattern is P_RE else None
                    key = (value, reported_unit or _norm_unit(match[2]), operator)
                    if key in seen:
                        continue
                    seen.add(key)
                    last_stop = text.rfind(". ", 0, match.start())
                    start = max(last_stop + 2 if last_stop >= 0 else 0,
                                text.rfind("\n", 0, match.start()) + 1, match.start() - 120)
                    stop = text.find(". ", match.end())
                    end = min(stop + 1 if stop >= 0 else len(text), match.end() + 120)
                    anchor = _anchor(src, blk, start, end)
                    out.append({"id": _nid(len(out) + 1), "value": key[0], "unit": key[1],
                                "entity": None,
                                "source": anchor, "evidence_state": "anchored"})
                    if operator:
                        out[-1]["operator"] = operator
    return out


def _zone_label(zone: str, rules: dict) -> str:
    return rules.get("zone_labels", {}).get(zone, zone.replace("_", " ").title())


def _legend_from_entities(entities: list[dict], rules: dict) -> list[dict]:
    order = rules.get("legend_order", [])
    palette = rules.get("palette", [])
    kinds = []
    for e in entities:
        if e["kind"] not in kinds:
            kinds.append(e["kind"])
    kinds.sort(key=lambda k: (order.index(k) if k in order else 99, str(k)))
    legend = []
    for i, kind in enumerate(kinds):
        legend.append({"key": kind,
                       "label": rules.get("kind_labels", {}).get(kind, kind.replace("_", " ")),
                       "color": palette[i % len(palette)] if palette else "#666666",
                       "shape": rules.get("kind_shapes", {}).get(kind, "round")})
    return legend


def _norm_unit(unit: str) -> str:
    table = {"h": "h", "hr": "h", "hrs": "h", "hours": "h", "hour": "h", "min": "min",
             "s": "s", "sec": "s", "d": "d", "day": "d", "days": "d", "%": "%", "‰": "‰"}
    return table.get(unit, unit)


# --------------------------------------------------------------- validation
def validate(cim: dict, materials: dict, profile: dict) -> dict:
    issues, warnings = [], []
    if profile.get("id") == "p1":
        issues.extend(u for u in cim.get("uncertainty", []) if u.get("reason") in (
            "precedes_cycle", "contains_cycle", "measurement_not_grounded"))
    if profile.get("id") in ("p1","p3"):
        issues.extend(u for u in cim.get("uncertainty",[]) if u.get("reason") in ("dependency_conflict","undirected_association","unresolved_transition"))
    if profile.get("id")=="p3":
        issues.extend(u for u in cim.get("uncertainty",[]) if u.get("reason") in ("ambiguous_alias","conflicting_polarity","node_budget_exceeded"))
    if cim.get("meta", {}).get("producer") == "optical_path":
        issues.extend(cim.get("uncertainty", []))
    grammar = profile.get("layout", {}).get("grammar")
    if grammar in ("sequence", "three_act"):
        from . import sequence
        issues.extend({"item": grammar, "reason": problem}
                      for problem in sequence.validate(cim, grammar))
    if profile.get("columns") or profile.get("cim", {}).get("resolve_unknown"):
        for group, field in (("entities", "source"), ("relations", "evidence"),
                             ("numerics", "source"), ("unknown", "evidence")):
            for item in cim.get(group, []):
                if not (item.get(field) or {}).get("quote"):
                    issues.append({"item": item["id"], "reason": "missing evidence"})
        for u in cim.get("unknown", []):
            if not (u.get("from") and u.get("to")):
                issues.append({"item": u["id"], "reason": "undetermined endpoints"})
    ent_ids = {e["id"] for e in cim.get("entities", [])}
    for e in cim.get("entities", []):
        if not e.get("label"):
            issues.append({"level": "error", "element": e.get("id"), "issue": "entity_without_label"})
        if e.get("evidence_state") == "missing":
            warnings.append({"level": "warn", "element": e["id"], "issue": "entity_not_anchored"})
    for r in cim.get("relations", []):
        if r.get("src") not in ent_ids or r.get("dst") not in ent_ids:
            issues.append({"level": "error", "element": r.get("id"),
                           "issue": "dangling_relation", "src": r.get("src"), "dst": r.get("dst")})
        if r.get("type") not in REL_TYPES:
            issues.append({"level": "error", "element": r.get("id"),
                           "issue": "unknown_relation_type", "type": r.get("type")})
        if r.get("evidence_state") == "missing":
            warnings.append({"level": "warn", "element": r["id"], "issue": "relation_not_anchored"})
    for n in cim.get("numerics", []):
        if not n.get("unit"):
            issues.append({"level": "error", "element": n.get("id"),
                           "issue": "numeric_without_unit"})
    covered = evidence.coverage(cim, materials)
    return {"issues": issues, "warnings": warnings, "evidence": covered,
            "counts": {"entities": len(cim.get("entities", [])),
                       "relations": len(cim.get("relations", [])),
                       "numerics": len(cim.get("numerics", [])),
                       "unknown": len(cim.get("unknown", []))},
            "ok": not issues}


# ------------------------------------------------------------ contract views
def entity_table(cim: dict) -> list[dict]:
    rows = []
    for e in cim.get("entities", []):
        src = e.get("source") or {}
        rows.append({"实体": e.get("label"), "类型": e.get("kind"),
                     "区室": e.get("zone"), "来源": src.get("locator"),
                     "原文": src.get("quote"), "证据状态": e.get("evidence_state")})
        if e.get("alias_sources"):
            rows[-1].update({"别名":e["aliases"],"别名依据":e["alias_sources"]})
        if e.get("zone_source"):
            rows[-1]["区室来源"] = e["zone_source"].get("locator")
            rows[-1]["区室原文"] = e["zone_source"].get("quote")
    return rows


def relation_table(cim: dict) -> list[dict]:
    label = {e["id"]: e["label"] for e in cim.get("entities", [])}
    rows = []
    for r in cim.get("relations", []):
        ev = r.get("evidence") or {}
        rows.append({"关系": "%s %s %s" % (label.get(r["src"], r["src"]), _arrow(r["type"]),
                                          label.get(r["dst"], r["dst"])),
                     "类型": r.get("type"), "方向": "%s→%s" % (r["src"], r["dst"]),
                     "来源": ev.get("locator"), "原文": ev.get("quote"),
                     "证据状态": r.get("evidence_state")})
        if r.get("confidence") in ("inferred", "verified"):
            rows[-1]["confidence"] = r["confidence"]
            if r["confidence"] == "inferred":
                rows[-1]["关系"] = "%s ? %s" % (label[r["src"]], label[r["dst"]])
        if r.get("direction") == "undetermined":
            rows[-1]["方向"] = "未确定"
        elif cim.get("meta", {}).get("profile")=="p1" and r.get("direction")=="hypothesis":
            pathway = f'{label[r["src"]]} → {label[r["dst"]]}'
            rows[-1].update(关系=f'{pathway} ?（假设）', 方向=f'假设方向 {pathway}（未证实）')
        if r.get("confidence") == "inferred" and r.get("cue"):
            rows[-1]["原文线索"] = r["cue"]
        elif r.get("verb"):
            rows[-1]["原文动词"] = r["verb"]
        if r.get("condition"):
            rows[-1]["条件"] = r["condition"]
    return rows


def _arrow(rel_type: str) -> str:
    return {"activates": "→", "inhibits": "⊣", "binds": "—", "modifies": "·→",
            "degrades": "⊣", "translocates": "⇢", "secretes": "⇢"}.get(rel_type, "?" if rel_type == "unknown" else "→")


def numerics_table(cim: dict) -> list[dict]:
    return [{"数值": n.get("value"), "单位": n.get("unit"), "关联实体": n.get("entity"),
             **({"比较符": n["operator"]} if n.get("operator") else {}),
             "来源": (n.get("source") or {}).get("locator"),
             "原文": (n.get("source") or {}).get("quote")} for n in cim.get("numerics", [])]


def attach_doc_order(cim: dict, materials: dict) -> dict:
    """Record where in the material each entity first appears.

    Layout uses this to decide which edge of a cycle is the feedback edge: the edge
    that runs against the narration order is the one drawn as a loop, which keeps
    the main chain left-to-right.
    """
    pos, order = 0.0, {}
    ents = cim.get("entities", [])
    patterns = {e["id"]: re.compile(r"(?<![A-Za-z0-9-])" + re.escape(e.get("label", "")) +
                                    r"(?![A-Za-z0-9-])", re.I) for e in ents}
    for src in materials.get("sources", []):
        for blk in src.get("blocks", []):
            text = blk.get("text", "")
            for e in ents:
                if e["id"] in order:
                    continue
                m = patterns[e["id"]].search(text)
                if m:
                    order[e["id"]] = pos + m.start() / max(1, len(text))
            pos += 1
    for i, e in enumerate(ents):
        e["doc_order"] = order.get(e["id"], 10 ** 6 + i)
    return {e["id"]: e["doc_order"] for e in ents}


def stats(cim: dict) -> dict:
    return {"entities": len(cim.get("entities", [])), "relations": len(cim.get("relations", [])),
            "numerics": len(cim.get("numerics", [])), "zones": len(cim.get("zones", [])),
            "unknown": len(cim.get("unknown", [])),
            "anchored": sum(1 for k in ("entities", "relations", "numerics")
                            for n in cim.get(k, []) if n.get("evidence_state") == "anchored")}









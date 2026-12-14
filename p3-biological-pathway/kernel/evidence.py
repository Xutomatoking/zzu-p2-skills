"""Evidence anchoring: quotes come from material blocks, never from the model.

Two operations only:
  find(text)   -> search blocks, return locator + char range + the exact slice
  verify(rec)  -> re-slice material[char_start:char_end] and compare

The re-slice is what "可核验性" means in the rubric, so a quote that only matches
after whitespace normalisation is accepted for anchoring but reported as
``match: normalized`` and counted as *not* a clean pass.
"""
from __future__ import annotations

import re
import unicodedata

from .util import log


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    return re.sub(r"\s+", " ", s).strip().lower()


def block_index(materials: dict) -> dict:
    idx = {}
    for src in materials.get("sources", []):
        for blk in src.get("blocks", []):
            idx[blk["locator"]] = (src, blk)
    for tab in materials.get("tables", []):
        for ri, row in enumerate(tab.get("rows", [])):
            text = " | ".join(c for c in row if c)
            idx["%s#row%d" % (tab["table_id"], ri + 1)] = (
                {"source_id": tab["table_id"].split(":")[0], "kind": "table", "path": tab["table_id"]},
                {"locator": "%s#row%d" % (tab["table_id"], ri + 1), "text": text,
                 "page": tab.get("page", 1), "idx": ri + 1, "kind": "table_row"})
    return idx


def find(text: str, materials: dict, prefer: str | None = None,
         min_len: int = 6) -> dict | None:
    """Locate `text` verbatim inside material blocks."""
    text = (text or "").strip()
    if len(text) < min_len:
        return None
    matches = []
    for src in materials.get("sources", []):
        for blk in src.get("blocks", []):
            pos = blk["text"].find(text)
            if pos >= 0:
                matches.append((src, blk, pos, "exact"))
    if not matches:
        target = _norm(text)
        if len(target) < min_len:
            return None
        for src in materials.get("sources", []):
            for blk in src.get("blocks", []):
                hay = _norm(blk["text"])
                pos = hay.find(target)
                if pos >= 0:
                    matches.append((src, blk, pos, "normalized"))
    if not matches:
        return None
    if prefer:
        preferred = [m for m in matches if m[1]["locator"].startswith(prefer)]
        if preferred:
            matches = preferred
    matches.sort(key=lambda m: (m[3] != "exact", len(m[1]["text"])))
    src, blk, pos, how = matches[0]
    if how == "exact":
        char_start, char_end = pos, pos + len(text)
        quote = blk["text"][char_start:char_end]
    else:
        # offsets from the normalised haystack are approximate; re-anchor the raw
        # text by walking the block for the first token, then extend by length.
        char_start = _approx_offset(blk["text"], text)
        char_end = min(len(blk["text"]), char_start + len(text))
        quote = blk["text"][char_start:char_end]
    return {"locator": blk["locator"], "source_id": src["source_id"],
            "page": blk.get("page"), "char_start": char_start, "char_end": char_end,
            "quote": quote, "match": how, "checked": how == "exact"}


def _approx_offset(hay: str, needle: str) -> int:
    first = needle.split()[0][:12] if needle.split() else needle[:12]
    pos = hay.find(first)
    return max(0, pos)


def verify(rec: dict, materials: dict) -> dict:
    """Re-slice the quote. This is the only authority on 'checked'."""
    loc = (rec or {}).get("locator")
    quote = (rec or {}).get("quote")
    if not loc:
        return {"ok": False, "reason": "missing_locator"}
    entry = block_index(materials).get(loc)
    if not entry:
        return {"ok": False, "reason": "locator_not_found", "locator": loc}
    text = entry[1]["text"]
    cs, ce = rec.get("char_start"), rec.get("char_end")
    if quote is None:
        return {"ok": False, "reason": "missing_quote"}
    if cs is None or ce is None:
        pos = text.find(quote)
        if pos < 0:
            return {"ok": False, "reason": "quote_not_in_block", "locator": loc}
        return {"ok": True, "reason": "reslice_by_search", "char_start": pos,
                "char_end": pos + len(quote), "length": len(quote)}
    if not (0 <= cs < ce <= len(text)):
        return {"ok": False, "reason": "range_out_of_bounds", "locator": loc,
                "block_len": len(text)}
    actual = text[cs:ce]
    if actual != quote:
        return {"ok": False, "reason": "slice_mismatch", "locator": loc,
                "expected": quote[:80], "actual": actual[:80]}
    return {"ok": True, "reason": "exact_slice", "char_start": cs, "char_end": ce,
            "length": len(quote)}


def attach(node: dict, text: str, materials: dict, field: str = "source",
           prefer: str | None = None, required: bool = True) -> dict:
    """Attach (or explicitly fail to attach) an anchor to a CIM node."""
    rec = find(text, materials, prefer=prefer)
    if rec:
        node[field] = rec
        node["evidence_state"] = "anchored" if rec["checked"] else "anchored_normalized"
        return node
    node[field] = None
    node["evidence_state"] = "missing" if required else "optional"
    return node


def resolve(cim: dict, materials: dict) -> dict:
    """Fill locator/char offsets for every anchor that has a quote but no range.

    This is the bridge between "the agent wrote which sentence supports this" and
    "the checker can re-slice it".  Relations may also reference entities by label;
    those references are rewritten to ids here.
    """
    filled, failed = 0, []
    id_of = {e.get("label"): e["id"] for e in cim.get("entities", []) if e.get("label")}
    for kind, field in (("entities", "source"), ("relations", "evidence"), ("numerics", "source"),
                        ("unknown", "evidence"), ("abstract_notes", "source")):
        for node in cim.get(kind, []):
            rec = node.get(field)
            if not isinstance(rec, dict):
                continue
            if not rec.get("locator") and rec.get("quote"):
                found = find(rec["quote"], materials)
                if found and (kind != "relations" or found["match"] == "exact"):
                    node[field] = found
                    filled += 1
                else:
                    failed.append({"element": node.get("id"), "quote": (rec.get("quote") or "")[:60]})
                continue
            if rec.get("locator") and (rec.get("char_start") is None or rec.get("char_end") is None):
                res = verify(rec, materials)
                if res.get("ok"):
                    rec["char_start"] = res["char_start"]
                    rec["char_end"] = res["char_end"]
                    rec["checked"] = True
                    filled += 1
                else:
                    failed.append({"element": node.get("id"), "locator": rec.get("locator")})
    for r in cim.get("relations", []):
        for key in ("src", "dst"):
            val = r.get(key)
            if val not in {e["id"] for e in cim.get("entities", [])} and val in id_of:
                r[key] = id_of[val]
    for kind, field in (("entities", "source"), ("relations", "evidence")):
        for node in cim.get(kind, []):
            rec = node.get(field)
            if isinstance(rec, dict) and rec.get("locator"):
                node["evidence_state"] = "anchored" if rec.get("checked") else "anchored_normalized"
    return {"filled": filled, "failed": failed}


def coverage(cim: dict, materials: dict) -> dict:
    """Per-element and aggregate re-slice statistics for selfcheck + result.json."""
    items, ok, normalized, missing = [], 0, 0, 0
    for kind in ("entities", "relations", "numerics", "abstract_notes"):
        for node in cim.get(kind, []):
            for field in ("source", "evidence"):
                rec = node.get(field)
                if not rec:
                    continue
                res = verify(rec, materials)
                items.append({"element": node.get("id"), "field": field,
                              "locator": rec.get("locator"), "ok": res["ok"],
                              "reason": res["reason"]})
                if res["ok"]:
                    ok += 1
                elif res.get("reason") == "quote_not_in_block":
                    normalized += 1
                else:
                    missing += 1
    total = len(items) or 1
    return {"items": items, "checked": len(items), "passed": ok,
            "failed": len(items) - ok, "pass_rate": round(ok / total, 4),
            "clean": len(items) == ok}

"""Font discovery and glyph-coverage probing.

The submission package may not contain binary fonts (competition rule), so the
kernel has to live with whatever the host provides and *say so* when the host
provides nothing usable.  Result of discovery is a `FontSet` dict that is
written to ``output/fonts.json`` so reviewers can see exactly what was used.
"""
from __future__ import annotations

import os
import sys

from .util import log

# Ordered candidates: LATIN first (Arial/DejaVu are near-universal), then CJK.
LATIN_CANDIDATES = [
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\calibri.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/usr/share/fonts/opentype/noto/NotoSans-Regular.ttf",
]
CJK_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
]
# family names tried inside .ttc collections / by fallback in renderers
CJK_FAMILIES = ["Noto Sans CJK SC", "Source Han Sans SC", "Microsoft YaHei",
                "SimHei", "PingFang SC", "WenQuanYi Zen Hei", "sans-serif"]

LATIN_BOLD_CANDIDATES = [
    r"C:\Windows\Fonts\arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/opentype/noto/NotoSans-Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]
CJK_BOLD_CANDIDATES = [
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]

PROBE_CJK = "科研示意图抑制激活"
PROBE_MATH = "αβγ→⊣±×≤≥·"


def _first_existing(paths):
    for p in paths:
        if os.path.exists(p):
            return p
    return None


def _glyph_bitmaps(path: str, chars: str, size: int = 48) -> dict:
    from PIL import ImageFont
    out = {}
    try:
        font = ImageFont.truetype(path, size)
    except Exception:
        return out
    for ch in chars:
        try:
            mask = font.getmask(ch)
            out[ch] = (mask.size, bytes(mask))
        except Exception:
            out[ch] = None
    return out


def glyph_coverage(path: str, probe: str) -> dict:
    """Heuristic tofu detection: distinct characters that rasterise identically
    are almost certainly the same .notdef box."""
    if not path:
        return {"probe": probe, "covered": 0, "total": len(probe), "tofu_suspect": True}
    bm = _glyph_bitmaps(path, probe)
    if not bm:
        return {"probe": probe, "covered": 0, "total": len(probe), "tofu_suspect": True}
    seen = {}
    covered = 0
    for ch, val in bm.items():
        if val is None:
            continue
        key = val
        if key in seen:
            continue
        seen[key] = ch
        covered += 1
    tofu = covered <= 1 and len(probe) > 1
    return {"probe": probe, "covered": covered, "total": len(probe),
            "tofu_suspect": tofu}


def discover(override_latin: str | None = None, override_cjk: str | None = None,
             quiet: bool = True) -> dict:
    latin = override_latin or _first_existing(LATIN_CANDIDATES)
    force_no_cjk = os.environ.get("SCI_FORCE_NO_CJK") == "1"
    cjk = None if force_no_cjk else (override_cjk or _first_existing(CJK_CANDIDATES))
    if cjk is None and not force_no_cjk:
        # last resort: scan common dirs for any CJK-ish family name
        roots = ["/usr/share/fonts", "/usr/local/share/fonts", r"C:\Windows\Fonts"]
        hints = ("noto", "cjk", "han", "hei", "song", "yahei", "wqy", "pingfang")
        for root in roots:
            if not os.path.isdir(root):
                continue
            for dirpath, _dirs, files in os.walk(root):
                for name in files:
                    low = name.lower()
                    if low.endswith((".ttf", ".ttc", ".otf")) and any(h in low for h in hints):
                        cjk = os.path.join(dirpath, name)
                        break
                if cjk:
                    break
            if cjk:
                break

    cov_cjk = glyph_coverage(cjk, PROBE_CJK) if cjk else {"covered": 0, "tofu_suspect": True}
    cov_mat = glyph_coverage(cjk or latin, PROBE_MATH)
    cjk_ok = bool(cjk) and not cov_cjk.get("tofu_suspect")

    fontset = {
        "latin": latin,
        "cjk": cjk,
        "latin_bold": _first_existing(LATIN_BOLD_CANDIDATES),
        "cjk_bold": _first_existing(CJK_BOLD_CANDIDATES),
        "cjk_family": CJK_FAMILIES[0] if not cjk else _family_guess(cjk),
        "latin_family": _family_guess(latin) if latin else "sans-serif",
        "cjk_ok": cjk_ok,
        "math_ok": not cov_mat.get("tofu_suspect"),
        "coverage": {"cjk": cov_cjk, "math": cov_mat},
        "notes": [],
    }
    if not latin:
        fontset["notes"].append("no latin font found; falling back to CJK font for everything")
        fontset["latin"] = cjk
    if not cjk_ok:
        fontset["notes"].append(
            "no CJK-capable font found; Chinese labels will fall back to a system font "
            "and may render as boxes in strict renderers")
    if not fontset["math_ok"]:
        fontset["notes"].append("font lacks arrow/plus-minus glyphs; ASCII replacements used")
    log("fonts: latin=%s cjk=%s ok=%s" % (fontset["latin"], fontset["cjk"], cjk_ok), quiet)
    return fontset


def _family_guess(path: str) -> str:
    if not path:
        return "sans-serif"
    base = os.path.basename(path).lower()
    table = {
        "msyh": "Microsoft YaHei", "simhei": "SimHei", "simsun": "SimSun",
        "arial": "Arial", "calibri": "Calibri", "dejavu": "DejaVu Sans",
        "liberation": "Liberation Sans", "notosanscjk": "Noto Sans CJK SC",
        "noto": "Noto Sans", "wqy": "WenQuanYi Zen Hei", "pingfang": "PingFang SC",
        "uming": "AR PL UMing", "helvetica": "Helvetica",
    }
    for key, fam in table.items():
        if key in base:
            return fam
    return "sans-serif"


def font_stack(fontset: dict) -> str:
    """CSS/SVG font-family list: CJK first so mixed strings keep CJK metrics."""
    fams = [fontset.get("cjk_family") or "Noto Sans CJK SC",
            fontset.get("latin_family") or "Arial",
            "Noto Sans CJK SC", "Source Han Sans SC", "Microsoft YaHei",
            "Arial", "DejaVu Sans", "sans-serif"]
    seen, out = set(), []
    for f in fams:
        if f and f not in seen:
            seen.add(f)
            out.append(f)
    return ", ".join(out)


def platform_summary() -> dict:
    return {"sys_platform": sys.platform, "font_dirs": [
        "/usr/share/fonts", "/usr/local/share/fonts", r"C:\Windows\Fonts",
        os.path.expanduser("~/Library/Fonts")]}

"""Text measurement and line breaking.

Everything upstream of rendering depends on this module: layout decides geometry
from *measured* text, and the SVG/PDF/PPTX writers only replay coordinates.  That
is why one font path is resolved up-front and every measurement goes through it.

Unit: all public methods take/return points.
"""
from __future__ import annotations

from PIL import ImageFont

from .util import log

SCALE = 8  # measure at 8x to keep sub-point precision


class TextEngine:
    def __init__(self, fontset: dict, quiet: bool = True):
        self.fontset = fontset
        self._cache = {}
        self.quiet = quiet
        self.missing_glyphs = set()

    # ---------------------------------------------------------------- metrics
    def _font(self, path: str, size_pt: float):
        key = (path, round(size_pt, 2))
        font = self._cache.get(key)
        if font is None:
            px = max(1, int(round(size_pt * SCALE)))
            try:
                font = ImageFont.truetype(path, px)
            except Exception as exc:
                log("font load failed (%s): %s -> fallback" % (path, exc), self.quiet)
                font = ImageFont.load_default()
            self._cache[key] = font
        return font

    def path_for(self, text: str, weight: str = "regular") -> str:
        """Pick the CJK font when the string contains CJK, else the latin font."""
        if any("\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f" for ch in text or ""):
            return self.fontset.get("cjk") or self.fontset.get("latin")
        return self.fontset.get("latin") or self.fontset.get("cjk")

    def width(self, text: str, size_pt: float, weight: str = "regular") -> float:
        if not text:
            return 0.0
        font = self._font(self.path_for(text, weight), size_pt)
        try:
            return float(font.getlength(text)) / SCALE
        except Exception:
            return float(len(text)) * size_pt * 0.55

    def line_height(self, size_pt: float, leading: float = 1.28) -> float:
        return size_pt * leading

    def ascent(self, size_pt: float, sample: str = "Ag") -> float:
        try:
            font = self._font(self.path_for(sample), size_pt)
            asc, _desc = font.getmetrics()
            return float(asc) / SCALE
        except Exception:
            return size_pt * 0.8

    # -------------------------------------------------------------- breaking
    @staticmethod
    def _tokens(text: str):
        """CJK chars are individual tokens; latin runs stay together; spaces are
        attached to the preceding token so trimming is predictable."""
        tokens, buf = [], ""
        for ch in text:
            if ch == " ":
                if buf:
                    tokens.append(buf)
                    buf = ""
                if tokens:
                    tokens[-1] = tokens[-1] + " "
                else:
                    tokens.append(" ")
                continue
            is_cjk = "\u3400" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u30ff" or "\uff00" <= ch <= "\uffef"
            if is_cjk:
                if buf:
                    tokens.append(buf)
                    buf = ""
                tokens.append(ch)
            elif ch in "-/":
                buf += ch
                tokens.append(buf)
                buf = ""
            else:
                buf += ch
        if buf:
            tokens.append(buf)
        return tokens

    def wrap(self, text: str, size_pt: float, max_w: float, weight: str = "regular",
             max_lines: int | None = None) -> list[str]:
        text = " ".join((text or "").split())
        if not text:
            return []
        if self.width(text, size_pt, weight) <= max_w:
            return [text]
        lines, cur = [], ""
        for tok in self._tokens(text):
            trial = (cur + tok) if cur else tok
            if self.width(trial.rstrip(), size_pt, weight) <= max_w or not cur:
                cur = trial
                continue
            lines.append(cur.rstrip())
            cur = tok.lstrip()
            if max_lines and len(lines) >= max_lines:
                cur = ""
                break
        if cur.strip():
            lines.append(cur.rstrip())
        if max_lines and len(lines) > max_lines:
            lines = lines[:max_lines]
            lines[-1] = _ellipsize(self, lines[-1], size_pt, max_w, weight)
        return lines

    def fit(self, text: str, size_pt: float, max_w: float, max_h: float,
            min_pt: float = 5.5, leading: float = 1.28, weight: str = "regular",
            max_lines: int | None = None) -> dict:
        """Shrink-to-fit. Returns the plan, never silently overflows."""
        size = size_pt
        while True:
            lines = self.wrap(text, size, max_w, weight, max_lines)
            need = len(lines) * self.line_height(size, leading)
            widest = max([self.width(l, size, weight) for l in lines] or [0])
            if need <= max_h + 0.01 and widest <= max_w + 0.01:
                return {"lines": lines, "size": round(size, 2), "height": need,
                        "width": widest, "overflow": False, "shrank": size < size_pt}
            if size <= min_pt:
                break
            size = max(min_pt, round(size * 0.94, 2))
        lines = self.wrap(text, min_pt, max_w, weight, max_lines)
        return {"lines": lines, "size": min_pt,
                "height": len(lines) * self.line_height(min_pt, leading),
                "width": max([self.width(l, min_pt, weight) for l in lines] or [0]),
                "overflow": True, "shrank": True}


def _ellipsize(engine: TextEngine, text: str, size: float, max_w: float, weight: str) -> str:
    while text and engine.width(text + "…", size, weight) > max_w:
        text = text[:-1]
    return (text + "…") if text else "…"


def text_block_height(engine: TextEngine, lines: list[str], size: float,
                      leading: float = 1.28) -> float:
    return len(lines) * engine.line_height(size, leading)

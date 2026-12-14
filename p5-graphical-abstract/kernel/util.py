"""Shared helpers: json io, hashing, ids, paths.

Kernel convention: all geometry is in PostScript points (1/72 inch), y grows
downwards.  Every module that emits geometry documents the unit it expects.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from .reliability import InputIssue

MM_PER_PT = 25.4 / 72.0
PT_PER_MM = 72.0 / 25.4


def mm2pt(v: float) -> float:
    return float(v) * PT_PER_MM


def pt2mm(v: float) -> float:
    return float(v) * MM_PER_PT


def ensure_dir(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


def read_json(path: str, default=None):
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except (UnicodeError, ValueError) as exc:
        if default is not None:
            return default
        raise InputIssue("parse_error:json", f"无法解析 JSON 文件 {os.path.basename(path)}。") from exc


def write_json(path: str, data) -> str:
    ensure_dir(os.path.dirname(os.path.abspath(path)) or ".")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2, sort_keys=False)
        fh.write("\n")
    os.replace(tmp, path)
    return path


def write_text(path: str, text: str) -> str:
    ensure_dir(os.path.dirname(os.path.abspath(path)) or ".")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, path)
    return path


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def slug(text: str, limit: int = 40) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = re.sub(r"[^\w\u4e00-\u9fff\-]+", "-", text).strip("-")
    return (text[:limit] or "item").strip("-")


def ascii_only(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if ord(c) < 128)


def env_fingerprint() -> dict:
    from . import __version__ as kernel_version
    return {
        "kernel": kernel_version,
        "python": sys.version.split()[0],
        "platform": sys.platform,
    }


def log(msg: str, quiet: bool = False) -> None:
    if not quiet:
        sys.stderr.write("[sci-core] %s\n" % msg)

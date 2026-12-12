"""Read a profile's named columns and retain the exact source record."""
from itertools import groupby

from . import evidence
from .reliability import InputIssue


def records(materials, columns, required="table", optional=None):
    matched = False
    for source in materials["sources"]:
        if source.get("kind") not in ("csv", "xlsx"):
            continue
        for _, sheet in groupby(source["blocks"], key=lambda block: block["page"]):
            blocks = list(sheet)
            header = blocks[0].get("cells", [])
            if not set(columns.values()).issubset(header):
                continue
            matched = True
            named = [name for name in header if name] if source["kind"] == "xlsx" else header
            if len(named) != len(set(named)):
                raise InputIssue("parse_error:" + source["ext"][1:], "输入表格含有重名列。")
            for block in blocks[1:]:
                if len(block["cells"]) != len(header):
                    raise InputIssue("parse_error:" + source["ext"][1:], "表格数据行与表头的列数不一致。")
                cells = dict(zip(header, block["cells"]))
                row = {key: cells[name] for key, name in columns.items()}
                row.update({key: cells[name] for key, name in (optional or {}).items() if name in cells})
                anchor = evidence.find(block["text"], materials, prefer=block["locator"], min_len=1)
                yield row, anchor
    if not matched:
        raise InputIssue("missing_input:" + required, "需要含有 " + ", ".join(columns.values()) + " 列的表格。")

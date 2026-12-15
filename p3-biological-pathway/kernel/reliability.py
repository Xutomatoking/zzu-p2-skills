"""Input failures and their public result.json representation."""
import json
import os


class InputIssue(Exception):
    def __init__(self, code, message, **context):
        super().__init__(message)
        self.code = code
        self.context = context


def load_case(input_dir):
    if not os.path.isdir(input_dir):
        raise InputIssue("no_readable_material", "输入目录中没有可读材料。")
    try:
        with open(os.path.join(input_dir, "case.json"), encoding="utf-8-sig") as fh:
            case = json.load(fh)
    except FileNotFoundError:
        return {}
    except (ValueError, UnicodeError) as exc:
        raise InputIssue("parse_error:json", "无法读取任务描述 JSON。") from exc
    if not isinstance(case, dict) or not isinstance(case.get("constraints", {}), dict):
        raise InputIssue("parse_error:json", "任务描述和约束必须是 JSON 对象。")
    contract=case.get("output_contract")
    if isinstance(contract,dict) and "fields" in contract and set(contract)<= {"fields","required","description","version","type","title"} and contract.get("type","object")=="object":
        fields=contract["fields"]
        required=contract.get("required",[])
        if not isinstance(required,(list,bool)):
            raise InputIssue("parse_error:json", "required 必须是字段列表或布尔值。")
        if isinstance(fields,list) and isinstance(required,list):
            fields=fields+[k for k in required if k not in fields]
        case["output_contract"]=fields
    for field in ("output_contract", "materials"):
        values = case.get(field, [])
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise InputIssue("parse_error:json", f"任务描述中的 {field} 必须是字符串列表。")
    constraints = case.get("constraints", {})
    for field in ("source_deck", "template"):
        if constraints.get(field) is not None and not isinstance(constraints[field], str):
            raise InputIssue("constraint_conflict", f"约束 {field} 需要文件路径。")
    return case


def check_declared_files(case,folder,result):
    from pathlib import Path
    base=Path(folder).resolve()
    missing=[]
    for name in case.get("materials",[]):
        path=Path(name.replace("\\","/"))
        file=(base/path).resolve()
        if path.is_absolute() or ".." in path.parts or not file.is_relative_to(base) or not file.is_file():
            missing.append(name)
    if missing:
        result.setdefault("uncertainty",[]).append(dict(reason="declared_material_missing",files=missing))
        if result.get("status")=="success":
            result.update(status="partial",reason_code="missing_input:material",
                          reason="工单列出的部分材料缺失，请核对文件清单和相对路径。")


def material_issue(materials):
    for w in materials["warnings"]:
        if w["issue"]=="unsupported_material":
            return InputIssue("incomplete_source",f"材料 {w['file']} 暂无可用的读取器，请提供可读取的副本。")
        if w["issue"]=="declared_material_missing":
            return InputIssue("missing_input:material",f"未找到工单列出的材料 {w['file']}，请核对相对路径。")
        if w["issue"]=="truncated_pages":
            return InputIssue("incomplete_source",f"未读取全部页面，请按需要调整 SCI_MAX_PAGES 后重跑。{w['detail']}")
        if w["issue"] == "parse_failed":
            fmt = os.path.splitext(w["file"])[1][1:].lower()
            return InputIssue("parse_error:" + fmt, f"无法解析材料文件 {w['file']}。")
    return None


def require_material(materials):
    if any(b["text"].strip() for s in materials["sources"] for b in s["blocks"]):
        return
    raise material_issue(materials) or InputIssue("no_readable_material", "输入中没有可引用的正文。")


MESSAGES = {
    "semantic_incomplete": "图元齐了但关系不足：这是语义未完成，不是版面或导出问题。",
    "evidence_incomplete": "部分元素没有可重切的引文，已在 uncertainty 列出。",
    "geometry_unresolved": "版面存在交叉、重叠、溢出或越界，未能在当前 profile 下消除。",
    "export_failed": "导出件未通过全部合规检查，详见 export_checks。",
    "contract_incomplete": "契约字段未能全部落到产物上。",
    "deliverable_check_failed": "交付物未通过全部检查，详见自检报告。",
}


def explain(result, issue=None, hint=None):
    if issue is None and result["status"] != "success":
        code = hint or "deliverable_check_failed"
        issue = InputIssue(code, MESSAGES.get(code, MESSAGES["deliverable_check_failed"]))
    result["reason_code"] = issue.code if issue else None
    result["reason"] = str(issue) if issue else "交付物已生成并通过必要检查。"
    if issue:
        result["uncertainty"].append({"item": "run", "reason": issue.code, "reason_code": issue.code,
                                      "detail": str(issue), **issue.context})


def resolve_dpi(constraints, default, upper=4800, lower=1):
    """An explicit print density must meet the minimum. A minimum alone is a floor."""
    import math
    minimum = constraints.get("min_dpi", lower)
    if (isinstance(minimum,bool) or not isinstance(minimum,(float,int))
            or not 0 < minimum <= upper):
        raise InputIssue("constraint_conflict", "min_dpi 必须是支持范围内的正数。")
    minimum = max(lower, math.ceil(minimum))
    dpi = constraints.get("dpi", max(minimum, default))
    if (isinstance(dpi,bool) or not isinstance(dpi,(int,float)) or
            not minimum <= dpi <= upper or int(dpi)!=dpi):
        raise InputIssue("constraint_conflict", f"请核对 dpi，下限为 {minimum}，上限为 {upper}，且须为整数。")
    return int(dpi)

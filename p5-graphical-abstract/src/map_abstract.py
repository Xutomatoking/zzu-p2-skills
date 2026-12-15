"""Turn an editor's evidence map and prepared material blocks into a buildable CIM."""
import argparse
import json
from pathlib import Path


def convert(plan, blocks):
    by_locator = {block["locator"]: block["text"] for block in blocks}

    def citation(record):
        locator = record["locator"]
        if locator not in by_locator:
            raise ValueError(f"未知定位符 {locator}")
        text = by_locator[locator]
        quote = record.get("quote", text)
        if not isinstance(quote, str) or not quote.strip() or quote not in text:
            raise ValueError(f"原文中找不到 {locator} 的引文")
        return {"locator": locator, "quote": quote}

    acts = ("question", "method", "result","conclusion")
    entities, relations, quantities = [], [], []
    labels = {}
    for entry in plan["nodes"]:
        role, label = entry["act"], entry["label"]
        if role not in acts or not label or label in labels:
            raise ValueError(f"无效阶段或重名标签 {role} / {label}")
        eid = labels[label] = f"E{len(entities) + 1}"
        entities.append({"id": eid, "kind": role, "label": label, "zone": "main",
                         "order": acts.index(role), "source": citation(entry)})
    for entry in plan["links"]:
        relations.append({"id": f"R{len(relations) + 1}", "src": labels[entry["from"]],
                          "dst": labels[entry["to"]], "type": "precedes", "evidence": citation(entry)})
    for entry in plan.get("quantities", []):
        quantities.append({"id": f"N{len(quantities) + 1}", "entity": labels[entry["label"]],
                           "value": str(entry["value"]), "unit": entry["unit"], "source": citation(entry)})
    notes = []
    for entry in plan.get("conditions", []):
        condition=dict(id=f"C{len(notes)+1}",kind="condition",label=entry["label"],source=citation(entry))
        if "subject" in entry:
            target=labels.get(entry["subject"])
            if not any(e["id"]==target and e["kind"]=="method" for e in entities):
                raise ValueError("条件所属分支必须对应已登记的方法标签")
            condition.update(kind="row_condition",entity=target)
        notes.append(condition)
    scope = plan.get("result_scope")
    if scope:
        results = [e["id"] for e in entities if e["kind"] == "result"]
        if len(results) != 1:
            raise ValueError("结论限定语需要一个结果节点")
        notes.append({"id": "Qscope", "kind": "scope", "entity": results[0],
                      "label": scope["label"], "source": citation(scope)})
    return {"entities": entities, "relations": relations, "numerics": quantities, "zones": [],
            "unknown": [], "abstract_notes": notes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="prepare 阶段的工作目录")
    parser.add_argument("--map", type=Path, required=True, help="编辑者按证据编写的 JSON 映射")
    parser.add_argument("--cim", type=Path, required=True, help="目标 CIM 文件")
    args = parser.parse_args()
    try:
        blocks = json.loads((args.work / "materials.json").read_text(encoding="utf-8-sig"))["blocks"]
        plan = json.loads(args.map.read_text(encoding="utf-8-sig"))
        model = convert(plan, blocks)
        args.cim.write_text(json.dumps(model, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (KeyError, ValueError, TypeError, OSError) as exc:
        parser.exit(2, f"正文映射失败：{exc}\n")


if __name__ == "__main__":
    main()

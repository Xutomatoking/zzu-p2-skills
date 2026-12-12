---
name: p5-graphical-abstract
description: 为图形摘要、graphical abstract 或研究亮点图绘制问题、方法、结果三幕图，用一条来源明确的结论汇合比较分支，输出 1200 × 675 像素主图。
---

# 三幕图形摘要

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

CSV、TSV 或 XLSX 使用 `act, label, predecessors` 三列。幕取 `question`、`method`、`result`。前驱用已出现的标签标识，多个前驱用 `|` 分隔。每个标签最多六个英文词，整图最多八个实体且只有一个结果。

1. 读取输入目录中的 `case.json`、`task.md` 及材料，核对输出契约。
2. 画布为 16∶9，问题、方法和结果从左至右排列，同一幕内可以并列比较。按材料中的前驱记录连接方法分支与结果。
3. 对照 `provenance.json` 及 `elements.md` 检查逐字引文。逐项核对材料中的实体、分支和结论。把 PNG 的实际宽高与案例指定的像素尺寸比对。
4. 查阅 `selfcheck.md` 六项检查和 `result.json` 中的状态。遇到缺列、缺证据或模型约束问题，按 `uncertainty` 定位并核对原材料。

需要校订时，在同一输入和工作目录运行 `--stage prepare`，编辑 `work/cim.json` 后运行 `--stage build --cim work/cim.json`。保留引文、定位符、实体标识和本题所需字段。

输入仅含可读正文时，运行 `--stage prepare` 并阅读 `work/materials.json`。按原文拟定三幕，从原句截取标签，保留决定结论的限定词。每条边选取能支持比较或研究流程且含两端标签的引文。核对每个方法都从问题连到结果。将输入材料的定位符写入 `examples/prose/evidence-map.json` 所示的映射格式，通过 `src/map_abstract.py` 生成独立 CIM 后执行 `--stage build --cim`。完整命令见 README。原文未交代比较或结果时应保留缺项。

数值填写 `quantities[].value`、`unit` 和对应 `label`。该数值和单位需在对应标签所在分句中逐字连续出现，允许数值与单位之间有空白。每个数值图元都关联其引用。检查 `qa.prose_evidence.issues` 并结合正文复核否定、样本条件和推论范围。段落共现本身不能证明因果关系。

将对两条分支共同生效的实验条件写为 `conditions[]`，用可重切的短语及段落定位符展示于主图。保留结果标签本身的限定条件，或另填 `result_scope`，从同一引文中标出结果和范围。两类文字都会进入图元溯源表。

比较句含多个分支时，为每个读数选取指明对应对象的分句，保留原始正负号和单位。仅与另一分支共现或归属有歧义的数值会记入自检并从主图隐藏。

导出文件包括可编辑 SVG、内嵌字体的 PDF、PNG 和 TIFF。示例操作见 [README](README.md)。

在 `qa.three_act` 中可核验每个问题、方法分支和结果的行引文。可选的 `minutes` 列保留各行原值；缺失时输出 `null` 并记入 `uncertainty`。

## 失败处理

| 状态与原因 | 处理 |
|---|---|
| `partial` · `missing_input:predecessors` | 补充原材料中的阶段及前驱记录。 |
| `failed` · `no_readable_material` | 输入目录缺少可引用的正文或数据行。检查文件内容及文字层。 |

XLSX 输入使用各工作表首个非空行作为表头。程序读取列名匹配的数据表，按工作表序号和实际行号定位每条引文。请在 case.json 的 materials 中列出工作簿。

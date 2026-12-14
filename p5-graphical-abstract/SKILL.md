---
name: p5-graphical-abstract
description: 为图形摘要、graphical abstract 或研究亮点图绘制问题、方法、结果三幕图，用一条来源明确的结论汇合比较分支，输出 1200 × 675 像素主图。
---

# 三幕图形摘要

**仓库目录** [`p5-graphical-abstract/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p5-graphical-abstract)

**入口文件** [`p5-graphical-abstract/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p5-graphical-abstract/SKILL.md)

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

## 两组读数与原图修订

表格可增加 reading 或 value、unit、condition、minutes。读数保留正负号、精度和单位，条件在对应卡片显示。两组方法的结论宜从完整分支名开始，如 “North plate stayed cooler”。脚本对 cooler、higher、lower、更低、更高等明确方向词，在同单位、同条件和同时间下检查数值顺序。发现矛盾或无法归属时，图上标出条件或时间错配、错组或读数矛盾，无法归类时提示 Comparison needs review，状态为 partial，qa.comparison_issues 保留分支行和原句。复杂统计推断、速率、不同量纲与其他比较措辞需要人工核对，不能由数字大小直接推断。

若工单要求修订已有 SVG，在 case.json 写入 "svg_revision": {"source":"original.svg","plan":"plan.json"}，使用同一入口。计划示例为 {"evidence":{"r":{"file":"note.txt","line":1,"quote":"Revised reading 17.5 cm"}},"edits":[{"id":"reading","field":"#text","before":"8.0 cm","after":"17.5 cm","evidence":"r"}]}。证据文件位于计划所在目录，按 UTF-8 读取。源图的命名图层与画布须保留。对照 edit_log.json、provenance.json 和 PDF 预览核验修改位置及证据。修订时保留 SVG 和 PDF 画布。在 constraints.canvas_px 填入像素宽高，例如 [1200,675]，对 PNG 和 TIFF 使用相同的指定尺寸，打印分辨率另填 constraints.dpi。指定像素而未给出 DPI 时默认 300。目标比例与原图不符时仅保留原比例预览，状态 partial，详见 export_checks。未给出像素时沿用原图尺寸和导出分辨率。

### 修订核验范围

新标签须逐字见于对应引文，未定问号使用 certainty 为 uncertain 的引文。核对数字的正负号、精度、单位和对应对象。verification 为 field_and_quote 的标记或颜色修改只核验字段和引文，方向及语义仍需看图确认。PDF 无法读回新文字时检查裁切和转曲。渲染优先使用 librsvg 或 CairoSVG，简单静态图可由 PyMuPDF 处理，包括绝对 M、L、H、V 直段的常用末端标记和单直线虚线。复杂 SVG 另需 Chromium 等完整渲染器。导出失败时保留 SVG 并标注 partial。

表格模式还支持 mm、cm、m 和毫米、厘米、米之间的长度换算。保留原读数，比较时按十进制换算。若结果行指定时间或条件，它必须与两组一致。可写 “Strip A longer than Strip B” 或“甲条比乙条更长”，显式对照名应与另一分支相同。错组记为 comparison_wrong_arm，条件不一致记为 comparison_context_mismatch。未记录共同条件时，数值顺序通过也需要另行确认可比性。

表格有四到六个方法分支时，同列共用 B Method 标题。复核导出图中的每个标签、每支箭头和分支汇合顺序。若额外条件或多行文本导致空间不足，应按用户允许的目标尺寸调整画布，保留所有原始分支。

直接修改 SVG 几何属性不予通过。数值或连接发生改变时，从原数据表和坐标尺度或连接模型重新生成，并核对关联标签。
在 method 之间用显式前驱表达先后顺序。独立结论可用 conclusion 连接在 result 后。多条不一致的原文读数保留在 comparison_issues 中供复核。

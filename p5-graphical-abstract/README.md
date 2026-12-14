# 三幕图形摘要

**仓库目录** [`p5-graphical-abstract/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p5-graphical-abstract)

**入口文件** [`p5-graphical-abstract/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p5-graphical-abstract/SKILL.md)

为图形摘要、graphical abstract 或研究亮点图绘制问题、方法、结果三幕图，用一条来源明确的结论汇合比较分支，输出 1200 × 675 像素主图。

## 运行示例

需要 Python 3.10 或更高版本，以及 PyMuPDF、Pillow 和 lxml。字体由宿主提供。

```bash
python src/reproduce.py --input examples --out output --work work
```

内置示例材料为 `examples/abstract.csv`。CSV 或 TSV 使用 `act, label, predecessors` 三列。幕取 `question`、`method`、`result`。前驱用已出现的标签标识，多个前驱用 `|` 分隔。每个标签最多六个英文词，整图最多八个实体且只有一个结果。

## 核查产物

核对四个实体、两条比较分支和一项结果。主图使用同一套坐标导出 SVG、PDF、PNG 和 TIFF。PNG 主图为 300 dpi、1200 × 675 像素，另有 150 dpi 预览。字体、证据和自检结果分别记录在 `output/fonts.json`、`output/provenance.json` 和 `output/selfcheck.md`。

## 用摘要正文画两条比较分支

纸梁教学示例的唯一声明材料是 `examples/prose/abstract.txt`。Agent 或编辑者先阅读原文，并在 `work-prose/materials.json` 找到段落定位符。随包的 `evidence-map.json` 演示如何分别选取问题、两种试样和本次观察结果。

```bash
python src/reproduce.py --stage prepare --input examples/prose --out output-prose --work work-prose
python src/map_abstract.py --work work-prose --map examples/prose/evidence-map.json --cim work-prose/abstract.cim.json
python src/reproduce.py --stage build --cim work-prose/abstract.cim.json --input examples/prose --out output-prose --work work-prose
```

节点 `label` 摘录原句短语，允许调整拉丁字母大小写。每条叙事箭头的 `locator` 指向同时提到两个端点的段落，可用 `quote` 缩短引文。方法分支都要连接问题与结果。`quantities` 把值和单位绑定到标签，引用含有该标签与唯一对应读数的原句。该例中两条试样的挠度分别为 6 mm 和 2 mm，图上数字可回查原句。

检查 `qa.prose_evidence`、`qa.three_act` 和 `uncertainty`。脚本校验引文重切、实体、端点、数值和单位。比较是否公平、否定词、条件、作用方向和结论范围由读者结合正文核对。映射文件放在材料清单之外。正文自动模式缺少映射时返回 `partial / missing_input:predecessors`。

原文明确给出两组共用的条件时，在 `conditions` 数组中逐项写入 `label`、`locator` 和可选的 `quote`。程序将通过重切的短语排在主图顶部。若结论另有限定语，可在 `result_scope` 中以相同格式摘录该短语，引文须同时包含结果标签。限定语显示在结果框内。若限定语已在结果标签内，可直接保留该标签。纸梁示例的三个条件为同纸、同跨度、同载荷，结论限于本次观察。

[内核方法](docs/method.md) · [示例 A/B 实测](docs/ab.md)

## 补充核查范围

三组及以上的表格可核对“Silk is longest”或“乙组最低”这类单一极值结论。按组核对条件、时间及单位，支持毫米、厘米和米之间换算。并列时提示复核。正文映射中也会核对每组唯一的带引文读数与明确的比较方向，保留原始读数并标注冲突。只支持有限的比较词，缺读数不能验证，仅引文匹配不能证明结论成立。

表格可在 method 行的 procedure 列逐字给出测量手段，在 result 行的 scope 列注明适用范围。每项限 80 字。例为 Measure with ruler 和 This trial only。方法、读数、时间、条件保留各自的证据标识。已支持的方向比较遇到两组 procedure 不一致时提示复核，不用 scope 替代实验条件。

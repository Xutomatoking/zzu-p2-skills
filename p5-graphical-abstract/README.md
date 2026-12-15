# 三幕图形摘要

**仓库目录** [`p5-graphical-abstract/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p5-graphical-abstract)

**入口文件** [`p5-graphical-abstract/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p5-graphical-abstract/SKILL.md)

为图形摘要、graphical abstract 或研究亮点图绘制问题、方法、结果三幕图，用一条来源明确的结论汇合比较分支，输出 1200 × 675 像素主图。

## 运行示例

### 核对三组或更多组的排序

把下面的表保存为 UTF-8 CSV 并列入工单材料。图中统一为 W，括号保留原始读数，直接以 W 记录的值只显示一次。

```csv
阶段,标签,前驱,读数,单位,分钟,条件,测量方法,适用范围
问题,哪组功耗最高？,,,,,,,
方法,甲组,哪组功耗最高？,0.0040,kW,15,额定电压,功率计,
方法,乙组,哪组功耗最高？,3600,mW,15,额定电压,功率计,
方法,丙组,哪组功耗最高？,3.00,W,15,额定电压,功率计,
结果,甲组 > 乙组 > 丙组,甲组|乙组|丙组,,,,,,稳态负载
```

先核对零基线条长比 1、0.9、0.75。将丙组改为 3.80 W 后再运行，第二处比较应提示复核，原文和两侧组名可从 `qa.comparison_issues` 中定位。保持原表，另写“丙组比乙组高”也应要求复核。没有完整可比读数时不绘制统一比例图。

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

## 先判断研究设计与比较范围

1. 新绘时先判定是并行比较、连续方法还是定性路线。已有 SVG 修订走下文的原图入口。若有分组读数，先用原表运行并保留首版。仅有论文正文时走下文的证据映射流程，不能将示例表替换成推测读数。
2. 表格也可用中文表头 `阶段,标签,前驱,读数,单位,分钟,条件,测量方法,适用范围`。阶段可填问题、方法、结果、结论。前驱用完整标签，以 `|` 分隔。适用范围只在结果行填写，测量方法只在方法行填写。保留限定词，原文没有独立结论时不增补推论。
3. 当各并行方法各有一个读数、至少一项明确共同条件或时间、记录的时间条件测法一致且版面足够时，两至四组在图顶集中列出共同条件，五至六组则在各组内保留测法、时间和条件。若版面不足，使用逐组卡片，优先保留测量记录。统一长度或功率单位，保留括号内原始精度与单位。非负可比读数使用零基线短条，温度或含负值的读数采用带左右端值的位置点。点间距表示差异，不用摄氏或华氏温标推断倍数。方法、条件、单位不一致或跨度过大时保留分组标签与原始读数，禁止自行补成同一尺度。
4. 在 `qa.reading_scale` 核对单位、上下限、各组原值和展示值、共同条件来源，以及从 SVG 实际读回的 `marks`。三组及以上无并列且版面足够时，结果框会将原句和由全组读数推得的排序分开列示。排序只表明记录值的次序，不证明统计显著性或因果关系。结果和独立结论分别核对。若有矛盾，查看 `qa.comparison_issues`，仅对被质疑的陈述提示复核。
5. 改变读数、条件或分组时，保留原件，在一份新输入副本中更新有依据的字段后重新运行。逐一核对原始值、轴端点、条长或点位、结果和范围。不得仅改 SVG 读数让标记保持旧比例。

在包根运行 `python -B examples/check_scale.py --out ../demo-scale`，使用尚未创建的输出路径。该教学例将同一设备的第二组读数从 750 mW 改到 1250 mW，实读 SVG 和 PDF 条长、原始数值及指定像素，并复测一条反向结论。

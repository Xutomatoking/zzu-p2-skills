# 科研数据图表

**仓库目录** [`p2-scientific-chart/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p2-scientific-chart)

**入口文件** [`p2-scientific-chart/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p2-scientific-chart/SKILL.md)

为科研数据图表、分组柱状图和统计标注生成可编辑图稿。从有表头的 CSV 或 TSV 提取组别、均值、标准差、样本量和 P 值，通过行定位符核对每根柱。

## 运行示例

需要 Python 3.10 或更高版本，以及 PyMuPDF、Pillow 和 lxml。XLSX 入口还需要 openpyxl。字体由宿主提供。可用 `python -m pip install PyMuPDF Pillow lxml openpyxl` 安装。区间图本地复核使用 Python 3.12、PyMuPDF 2.1、Pillow 12.3.0、lxml 6.1.3、openpyxl 3.1.5。

```bash
python src/reproduce.py --input examples --out output --work work
```

内置示例材料为 `examples/vegfa_ldha.csv`。每行对应一个组别与条件的组合。默认列为 `gene, condition, mean_fold_change, sd, n, p_value`，允许附带其他列。缺失的 P 值留空。不同列名可在 profile 的 `columns` 中映射。

均值和误差线示例可运行 `python src/reproduce.py --input examples/stations --out station-output --work station-work`。再执行 `python src/plot_case.py --plan station-output/chart_recipe.json --input examples/stations --out station-repeat --work station-work` 复核相同输入。示例中八组均值从 −2 至 5，SE 均为 1。真实工单只提供源表时，按 [列映射示例](SKILL.md#先选入口) 在工作目录编写绘图计划。原始任务和材料保持不变。

## 核查产物

核对四根柱的高度、四条 SD 误差线及两处 P 值。`result.json` 的 `数据映射表` 逐行列出图元、绘制值和原始 CSV 引文。 主图使用同一套坐标导出 SVG、PDF、PNG 和 TIFF。位图分辨率为 600 dpi。实际字体、证据和自检结果分别记录在 `output/fonts.json`、`output/provenance.json` 和 `output/selfcheck.md`。

[内核方法](docs/method.md) · [示例 A/B 实测](docs/ab.md)

## 柱状图勘误与原表复查

在 `case.json` 的 `materials` 中列出 SVG、勘误单和一份 UTF-8 CSV 或 TSV。宽表每行一个类别，列名与修订后的系列逐字对应，另设单位列。长表可以用 `group,series,value,unit`。单位要与修订后纵轴一致。程序先校验勘误证据，再对照柱高、读数、系列色、分组和源表。检查 `bar_readback.json` 的 `mapping[].source_cell` 可定位到文件摘要、行、列和原值。只提供原图时，报告会说明仅核对可见读数。更改类别必须提供校准表。缺值、重复、源表多余键或换算不明确时需复核。当前回读适用于带轴、图例和柱形分层的线性零基线 SVG，暂不推断复杂变换或未提供的误差和检验信息。

区间图 SVG 的 `layer_observation_1` 等组包含同一点的读数、均值、区间和样本量标记，独立图层保留坐标轴、系列图例和比较。导出后改字或移动图元需要重新核验原表与坐标，不得继续引用旧的通过记录。

## 从原表到导出件的复核示例

在包根目录运行下方命令。内置站点记录是自编数据，第一组来自 `sensor.csv` 第 2、3 行，数值为 −3 和 −1。均值为 −2，样本标准差为 √2，标准误为 1，误差线应到达 −3 和 −1。

```bash
python -B src/reproduce.py --input examples/stations --out ../station-figure --work ../station-work
python -B src/plot_case.py --verify ../station-figure --input examples/stations --work ../station-work
```

示例输出节选为 `{"ok":true,"changed_groups":[]}`。核对 `../station-figure/result.json` 中的状态。若某次绘制只完成了一部分，重跑得到相同结果时仍需处理原工单中的未决项。

将示例复制到独立工作目录，仅改副本第一条观测。以下命令供本地复核使用，输入和输出路径需与正式工单分开。

```bash
python -c "from pathlib import Path; import shutil; d=Path('../station-edit'); shutil.copytree('examples/stations',d); p=d/'sensor.csv'; p.write_text(p.read_text(encoding='utf8').replace('S1,-3','S1,-5'),encoding='utf8')"
python -B src/plot_case.py --verify ../station-figure --input ../station-edit --work ../station-work
```

第二次命令预期返回码为 1。检查 `changed_groups`，第一组均值应从 −2 变为 −3，SE 从 1 变为 2。其余组的数值应保持不变。几何比较针对已保存的 SVG 和原统计文件，`source_files` 比较当前源文件与原摘要，因此可区分原图被动过和源表更新。

## 读数、柱形与时间序列的区别

`interval_chart` 中指定 `chart_type` 为 `point`、`bar` 或 `line`。分组柱图与折线图共用逐组统计和已报告的比较。时间序列按真实数值放点，下方数字表只用于逐项查数。柱图支持正负值与零值，缺测不以零代替。画面尺寸、单位和字体限制见 [绘图计划](SKILL.md#原表制图)。

在 `result.json` 的 `export_checks.binding` 中，`source_to_groups` 可从 CSV 行、工作表行或 JSON 指针定位到统计组。`svg_to_groups` 能从均值点、误差端帽、连接线等反查有关组别。重新导出的 PDF 会检查文字位置、图例及矢量。复跑依赖相同的数据、图型、包版本和字体环境。它无法发现原始材料本身的错误，也不会自动选择统计方法。

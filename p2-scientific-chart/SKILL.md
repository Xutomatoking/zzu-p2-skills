---
name: p2-scientific-chart
description: 从科研 CSV、TSV、XLSX 或 JSON 观测与汇总表制作分组柱图、非等距折线图和均值区间图。校验样本量、误差、比较及单位，按源表局部修订已有 SVG，保留可编辑图层，核对 PDF、PNG、TIFF 并从原始数据复跑。
---

# 科研数据图表

**仓库目录** [`p2-scientific-chart/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p2-scientific-chart)

**入口文件** [`p2-scientific-chart/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p2-scientific-chart/SKILL.md)

普通 SVG 文字修订中，若数字和单位分在不同 tspan，请给出完整标签的修改前后文本，或精确指定数字片段。只在能唯一定位单处变更时修订。按 edit_log.json 的 label_before、label_after 与 label_readback 检查符号、数字及单位，并与 PDF 核对。多段同时改变时回到源数据或原稿重建。

先读实际工单、材料和输出要求。按下文选择入口，先生成再复核。示例目录仅用于本地测试。

若表名相同，先核对子目录和工作表，再核对列名、单位与行号。遇到组别与系列组合重复，先确认是独立观测还是已经汇总的两张表。没有依据时不要合并或删除记录。

## 先选入口

读取 `/input/case.json`、`task.md` 和实际源文件。逐项核对图型、材料版本、选表、行列、组序、独立观测单位、误差、比较对象、成品规格和 `output_contract`。保留输入原样。先交付有依据的结果，再处理不确定项。

| 实际任务 | 执行方法 |
|---|---|
| 已有 SVG，要求保留原稿 | 优先走“原图校订”。已有 `svg_revision` 时直接走标准入口 |
| 已指定 `interval_chart` | 走标准入口。已有列映射时从工单正文补齐明确的图型和轴名。未指定图型时沿用均值点图 |
| 只附表格与文字要求 | 在工作目录建立列映射，运行下方 `plot_case.py`。先按原表选 raw 或 summary |
| 分组倍数柱图，字段和 SD 含义与示例一致 | 走标准入口，核对每根柱上 n 和原文 P 值 |

标准入口

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --work /app/work --out /app/output
```

若材料实际要求其他图型、多面板或定制模板，按原稿和原始数据在工作目录写可复跑的绘制或修订脚本。保留原始值与可见图元 ID 的对应表，连同脚本、分层源稿、真实预览、输出检查及 `result.json` 一并交付。不能用默认图型代替指定任务，也不能把示例数据带入正式图。

## 已有列映射时直接出图

工单已有 `interval_chart` 时直接运行标准入口。若列映射在工作目录的 `plot.json` 中，直接用下方 `plot_case.py` 运行原计划。两条路径都读取 `task.md` 及 `case.json` 中的任务正文，按明确要求补全图型与轴名，保留源表、列映射、单位换算与统计口径。

- “按时间（分钟）画双系列折线图”会使用原表数值横坐标和分钟单位，不能用记录顺序充当时间。
- “请按站点分组制作柱状图，纵轴标签为‘温差 (K)’”会从零线绘正负柱。纵轴单位必须和计划中的 K 一致。
- 可用 `横轴：采样时刻 (min)` 或 `X-axis label: Elapsed time (min)` 指定标签。没有文字依据时仍以原分组列名作横轴名，不能根据数字大小猜测单位。若已有明确配置，先核对原配置。
- 从 `change_log[].fields` 核对每项识别到的字段、文件、行号或 JSON 指针与原句。发现图型冲突、备选图型、可识别的时间单位冲突或不支持的堆叠柱等要求时，按具体原因复核，不用普通图代替。自然语言识别范围有限，请对照原任务重新检查图型、坐标及所有单位。

## 原表制图

下面是自编计划示例。按真实文件、表头、单位和样本说明替换，存为 `/app/work/plot.json`。工单明确给出的字段和约束优先。已有 `interval_chart` 时原样复制，仅可增补尚未指定的 `chart_type`、`x_label` 和 `y_label`。

```json
{
  "interval_chart": {
    "source": "data.xlsx", "sheet": "Summary", "header_row": 1,
    "mode": "summary", "group": "hours", "series": "arm", "value": "mean",
    "chart_type": "line", "x_label": "Time (h)", "y_label": "Concentration",
    "unit": "μg/L", "title": "Concentration over time",
    "error_kind": "CI", "lower_column": "low", "upper_column": "high",
    "ci_label": "95% CI", "n_column": "N"
  },
  "constraints": {"canvas_mm": [180, 110], "min_font_pt": 7, "dpi": 300,
                  "formats": ["svg", "pdf", "png", "tiff"]}
}
```

```bash
python3 /skills/weekly-skill/src/plot_case.py --plan /app/work/plot.json --input /input --work /app/work --out /app/output
```

读取结果的 `status` 与 `uncertainty`，不要仅看进程返回码。查看 `figure.png` 及 PDF，核对指定的图型、标签、单位、比例、字号和误差含义。输出的 `chart_recipe.json` 可作为下一次绘制的计划，使用新的输出目录。

### 图型与坐标

- `point` 按源表首次出现顺序画均值和区间。明确排序用 `order`，多系列的完整键为 `类别 / 系列`。完整、相邻、系列顺序相同的多组 CI 点图自动采用分组底色和按系列排布的区间表。非相邻的重复类别保留原顺序。CI 直接按上下限画，非对称时在图上标明。核对 `asymmetric` 与 `contains_zero`，不得据此代算显著性。
- `bar` 从零基线绘制正负柱，同一类别各系列固定列位。类别和系列顺序默认按首次出现，`order` 也可仅列各类别名。图下的表逐组显示均值、误差或区间、n。误差跨零时检查上下端帽。零值有基线标记，缺测留空。
- `line` 把 `group` 列作为真实数值横坐标，从小到大按比例放点，如 0、1、3、10 h 的相邻横距应为 1∶2∶7。请写带单位的 `x_label`，核对 `x_value` 和 `segment_起点序号_终点序号`。同一系列仅连接相邻且均有值的观测点。某时点仅其他系列有记录时，在该系列留缺口。全表都没出现的计划时点无法自动识别。下方读数表等宽排列，只有上图为定量横轴。日期文本、对数横轴或需要插补的任务需按材料另行处理。
- 轴名 `y_label` 填变量名，单位单独填入 `unit`。保留科学实体拼写、量级、单位大小写和来源中的不确定表述。点图纵轴包含零。多于两系列时空心和实心符号会复用，缩印后仍应检查可辨识性。

### 统计与定位

| 条件 | 映射与核验 |
|---|---|
| 原始独立观测 | `"mode":"raw","error_kind":"SE"`。有效观测的算术均值，样本 SD 的分母为 n−1，SE 为 SD/√n。要求只画均值用 `NONE`。有效 n 不足 2 时不补零误差 |
| 技术重复 | `subject` 填独立样本 ID 列。先在同组、同系列、同一 ID 内平均有效技术重复，再按独立 ID 等权统计。查看 `independent_units` |
| 处理后减处理前 | `subject` 配合 `"paired_change":["before","after"]`，名称照原表填。分别平均两期技术重复，再逐样本相减。只统计完整配对。多系列分层内配对，查看 `pairs` 和 `omitted_pairs` |
| 质控 | raw 使用 `"where":["QC","pass"]`。传入未删行的源表，在 `excluded_records` 查排除位置和原因。不同变量的有效 n 需分别计算 |
| 加权 | raw 指定 `weight` 列。相对权重 `relative` 配 `NONE`，按 Σwx/Σw 算均值，n 统计正权有效行。仅明确整数重复次数时用 `frequency`，按展开后的 n 算样本 SD 或 SE。不得与 subject 混用 |
| 已有汇总 | `"mode":"summary","error_kind":"SE","error_column":"SEM","n_column":"N"`。直接采用原表，不重复除以 √n。SD 和 SE 不互换，列中 n 须为正整数。没给样本量列就省略，标为未报告 |
| 已报告区间 | `CI` 指定上下限列和材料中明确的 `ci_label`。上下限不是误差长度。交叉核对置信水平、方向和区间类型，不能把 SD、预测区间或后验区间标成置信区间。含义不清的“可信区间”或缩写需回原文 |
| 无误差 | `"error_kind":"NONE"`，不填误差和上下限列。明确需要误差而材料缺失时保留缺报和部分完成状态 |
| 单位换算 | 例如 `"source_unit":"mW","unit":"W","scale":0.001`。均值、误差和上下限乘同一正倍率。核对 `unit_check`。带平移项的温度转换和复杂复合量纲须另行核算。未提供单位时明确标缺，不能猜测 |

CSV 与 TSV 使用 UTF-8 表头。XLSX 用 `sheet` 指明工作表，`header_row` 从 1 起。表头、列字母、实际工作表行及汇总单元格记录在 `worksheet`、`rows`、`source_cells`。所选列出现公式或错误单元格时，先取得可信数值。JSON 默认读取记录数组，外层对象用 `records_key` 指向数组，raw 可将一个读数数组按独立观测展开。CSV 的行号和 JSON 指针均指向原文件。

### 已报告的比较

在配置中指定 `"comparisons":"tests.csv"`。以下自编示例以组别和系列共同定位两个端点。没有系列时省略两列 series。可任选 CSV 或 TSV，另可增加 `source_sha256` 核对源表版本。

```csv
left,left_series,right,right_series,test,p_value,adjustment
North,A,South,A,Two-sided permutation,0.031746,Bonferroni
```

保留原文 P 值或界限，如 `<0.001`。明确未经校正才填 `unadjusted`。不计算检验或校正，不从误差线推断 P 值。同一对端点不能重复，检验、校正或均值缺失时停下核实。不可与 `where` 或 `paired_change` 合用。对照 `comparisons` 的检验表行、观察行和括号端点。折线图同一时点的比较用短竖线定位，具体端点以完整文字为准。

## 原图校订

先在原 SVG 定位实际图层、轴、刻度、系列颜色和旧标注。若原工单给出 `svg_revision.source` 与 `svg_revision.plan`，直接运行标准入口。若只有 SVG 和文字勘误，在工作目录保存计划，以输入根目录为文件定位起点。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --work /app/work --out /app/output --source-svg original.svg --revision-plan /app/work/plan.json
```

文字校订可引用可搜索的 PDF。例如证据项 `{"file":"inspection.pdf","page":2,"quote":"Probe T2 read 24.8 °C."}` 表示第二页的唯一引文。页码从 1 开始，原句须落在一个文本块内，空白按单空格处理。用 `edit_log.json` 里的文件哈希、页码、块序号和字符范围核对原件。扫描页或重复引文需补证。父文字只有一条独立的 `tspan` 链时可按父 ID 修改，多个片段需精确指向目标。

修改分组柱形图读数时，校准表每条记录占一个物理行。引文应完整包含目标列的数值，优先引用整行。若提供 column、从 1 起算的 column_number、category 或 series，须与实际单元格及图例一致。查看 edit_log.json 的 source_cell.char_start 和 char_end，在原行按左闭右开范围截取。读数校订不能夹带单位、空白或其他字段。检查柱、标签和所在分组的显式绑定，原图另有绑定数值时先核对其同步方式。

计划的每个改动必须有明确来源，文本材料给出从 1 开始的行号和该行原文。优先用唯一 `id`，也可用 `data-el`、唯一 `text` 或属性集合 `match`。旧值和新值保留字符串精度，文字字段是 `#text`。以下为**数值校订示例**，假设校准表表头为 `station,First,Last,unit`，一行中 First 经勘误为 12.040。

```json
{
  "evidence": {"v2":{"file":"corrected.csv","line":2,"quote":"East,12.040,5,W"}},
  "edits": [{"id":"label-u","field":"#text","before":"10","after":"12.040","evidence":"v2"}]
}
```

- **纯读数校订**需要 `materials` 中唯一一份完整 CSV 或 TSV 校准表。宽表每行一类，每系列一列并含单位列。长表可用 `group,series,value,unit`。原图需分层为 `axes`、`bars`、`legend`，纵轴单位有 `id="unit"`，柱形是共享零基线、有独立填色和数字标签的正向矩形。计划只写要更改的柱标文字。程序按原纵轴线性比例重算柱高、柱顶和标签纵坐标，保留基线、柱宽与标注间距，并以完整原表检查其他柱。不得直接填几何坐标。原图已有附加误差线、非零基线、复杂变换或新值超出量程时，需按原图重新建立数据映射，不能只改数字。
- **文字与图例**使用同样的 `evidence` 和 `edits` 格式。新文字须有逐字依据。保留原图和每次计划。需同时改多处关联图元时逐项列出，不能凭单个旧值推断对象。数值与其他改动混在同一计划时不自动推定柱高。
- 核查 `edit_log.json`、`provenance.json`、`notes.md`、`bar_readback.json`（适用时）与最终 SVG。用 `serialized_index` 和旧字段逆向还原已交付的 SVG，逐节点确认未声明改动为零。保留原图页面比例，像素要求另行回读。导出有复杂样式、裁切或字体替代时，仔细比对 PDF 和 PNG 的可见内容。
- 找不到唯一原图、图元或充分依据时明确未完成的字段，保留原稿。不以重绘的另一张图冒充局部校订。

## 倍数柱图专用入口

默认列为 `gene,condition,mean_fold_change,sd,n,p_value`，每个基因和条件一行，均值为非负倍数，P 值缺报留空。使用其他列名时在工作目录复制并调整 `profiles/p2_chart.json` 的 `columns`，通过 `--profile` 指定副本。若实际单位、误差类型或比较结构不同，改用上方原表制图路径。

可执行 `--stage prepare` 生成工作目录的 `cim.json`，核对实体及引文后用 `--stage build --cim /app/work/cim.json` 出图。查 `qa.data_binding`、`provenance.json`、`elements.md` 和 `selfcheck.md`，核对每根柱、SD 端点、n、P 值与图例颜色。

## 交付前复核

1. 保留所有原始 `output_contract` 字段和 `case_id`，核对 `result.json` 的实际路径、状态、来源和修改记录。缺材料与解析失败分别报告。遇到缺测、无法确认的量纲或标注保留 `partial` 和具体定位。不要凭生成文件就升级为成功。
2. 在 `statistics.json` 的组记录里按源行独立复算一个均值及区间端点。在 `result.json` 的 `export_checks.binding` 中，从 `source_to_groups` 查源行，再从 `groups[].svg_ids` 找图元，或由 `svg_to_groups` 从图元回到组别。多个独立单位可能共同决定一个点，两点也可能共用一条线段。
3. 核对分层 SVG 的可编辑文字、PDF 真实矢量及嵌入字体、最小字号、PNG 分辨率与色彩。位图用 `constraints.canvas_px` 指定像素，`dpi` 指定分辨率，`min_dpi` 是下限。新图同时给出毫米和像素时每边应在半像素内相符。选择 TIFF 时与 PNG 逐像素核对。工具默认白底 RGB，CMYK、特定字体和透明背景需要独立导出并复查。
4. 对上述原表图，在同一环境执行以下命令，独立工作目录复跑，原始交付目录保持只读。

```bash
python3 /skills/weekly-skill/src/plot_case.py --input /input --verify /app/output --work /app/work
```

比较源文件摘要、统计、可见图元、PDF 文本和矢量、PNG 与 TIFF 像素。若复核失败，查看 `changed_groups` 中受影响的字段、源行和图元，或检查 `geometry_issues`。此命令核实同一环境内的可复现性。重跑一致的部分结果仍是部分完成。统计口径、材料版本选择与真实科学意义仍需人工核对。

安装、可复跑示例与方法边界见 [README](README.md)。

## 原图数值勘误的复核

勘误的引文应包括对象名、读数和单位。检查原图与修改记录中的元素路径、旧值和新值。对于数字开头的文本，原图已有 data-subject、data-series 或明确同行同列名称时，核对能识别的对象名与读数是否相符，成功绑定会在修改项留下 reading_owner。引文来自其他行列或读数被明确否定时应回到原始记录。没有绑定记录时请单独确认对象，尤其是合并单元格、多层变换、重复数值与有歧义的对照句。不要据此改动未指定元素。

## 交付前复查

完整生成后运行 `python3 /skills/weekly-skill/src/check_example.py --verify-delivery /app/output /input/case.json`，路径随实际目录调整。重点检查数据标记、数值字段和源行。对照原材料处理 issues，无法解决时保留限制。uncertainty 是待核记录数，逐项阅读 result.json。局部修订和分阶段任务若缺少标准报告，按实际工单核验，不能据此宣称全面通过。

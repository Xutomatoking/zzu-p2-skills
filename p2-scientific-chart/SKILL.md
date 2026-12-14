---
name: p2-scientific-chart
description: 从科研 CSV、XLSX 或 JSON 观测与汇总表制作可编辑图表，核对分组、系列图例、均值、SD、SE、CI 和样本量，导出 SVG、PDF、PNG，并支持已有 SVG 的局部修订。
---

# 科研数据图表

**仓库目录** [`p2-scientific-chart/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p2-scientific-chart)

**入口文件** [`p2-scientific-chart/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p2-scientific-chart/SKILL.md)

先读任务、原表及修订说明，确定原始观测还是已汇总数据、单位、图型、组序、分母和误差定义。按工单选择下面的路径。所有生成的临时配置、统计记录和修改脚本都放在工作目录。

### 先选入口

1. 原工单指定了 `interval_chart` 或 `svg_revision`，或要求默认的分组倍数柱状图时，运行下方的 `src/reproduce.py`。
2. 工单只附原表和绘制要求时，若适用均值点图，在 `/app/work/plot.json` 写入从真实材料核定的列名和参数。下面为自编配置示例，正式绘制时替换为实际路径、工作表和列。保留输入目录原样。

```json
{
  "interval_chart": {
    "source": "data.xlsx", "sheet": "Summary", "mode": "summary",
    "group": "visit", "series": "arm", "value": "mean",
    "error_column": "SEM", "error_kind": "SE", "n_column": "N",
    "unit": "μg/L", "title": "Concentration by visit"
  },
  "constraints": {"canvas_mm": [160, 94], "min_font_pt": 7, "dpi": 300}
}
```

```bash
python3 /skills/weekly-skill/src/plot_case.py --plan /app/work/plot.json --input /input --work /app/work --out /app/output
```

计划只补充原任务未给出的绘图参数。程序从原 `case.json` 读取案例编号、交付字段和约束。计划不得替换已给定的要求。运行后核对 `result.json`、`statistics.json` 和预览；复跑时将 `--plan` 指向原输出的 `chart_recipe.json`，另选空的输出目录。只调用 `interval_chart.py` 可快速制图，完整工单和导出检查使用上述两个入口。

### 数据与编辑路径

- **原始观测或汇总点图。** `src/interval_chart.py` 从真实 CSV、TSV、XLSX 或 JSON 读取指定列。在 raw 模式中，每组算术平均按有效观测计算，SD 使用 n−1，SE 为 SD/√n；summary 模式直接采用已报告的均值、误差和样本量。先确认独立观测、重复测量和权重的含义。支持按组别和系列拆分的均值点图。指定的排序、单位与误差类型均从工单取得。例如：

  ```bash
  python3 /skills/weekly-skill/src/interval_chart.py /input/observations.csv --mode raw --group station --value level --unit cm --error-kind SD --title "Mean level" --out /app/output
  ```

  若已提供汇总量，改为 `--mode summary --value <均值列> --error-column <误差列> --n-column <样本量列>`。已报告的置信区间用 `--error-kind CI --lower-column 下限列 --upper-column 上限列 --ci-label "95% CI"` 直接绘制；置信水平按原文填写。缺报保留在图和逐组记录中。JSON 对象的记录数组用 `--records-key 键名`，支持每组一个读数数组。需要乘法换算时，指定 `--source-unit W --scale 0.001 --unit kW` 等实际换算关系，均值和误差使用同一比例。单位有平移时先核算并保留换算记录。配对数据使用下文的受试者级方法。
- **加权点图。** 原始观测指定 `--weight 权重列 --weight-kind relative --error-kind NONE`，按 Σwx/Σw 计算。只有来源明确为重复次数时才用 `frequency`，按展开后的样本数计算 SD 或 SE。需要误差但权重含义未明时保留均值、注明误差缺失。零权重、缺权重和缺测按原行定位列出，负数和非整数频数拒绝。不得与受试者配对混用。工单在 `interval_chart` 中使用 `weight`、`weight_kind`、`error_kind`，`constraints.canvas_mm` 为宽高毫米数。
- **已有 SVG 局部修改。** 复制原图，在副本中定位工单涉及的元素。通过原刻度换算新位置，保留未指定的画布、图层、颜色、轴、其他数据和标注。数值和图例同时更新，记录旧值、新值和来源。用 XML 逐节点核对未指定部分。按下列方式由最终 SVG 产生预览，再打开预览检查字体、裁切、坐标与元素一致性。

  ```bash
  python3 /skills/weekly-skill/src/figure_exports.py /app/output/figure.svg --dpi 300
  ```

  标准入口也可在 case.json 指定 svg_revision 对象，source 和 plan 指向原图和 JSON 计划。计划含 evidence 与 edits，证据按键提供 file、line（从 1 开始）、quote，每个 edit 增加 evidence 键名，替换文字须在原文连续出现。调整数值应优先从原表重算，单独修订图元不保证统计一致。

  对可明确定位的原图，使用 `src/edit_svg.py 原图.svg /app/work/edits.json --out /app/output`。在 edits.json 写入勘误来源 `source_note` 和 `edits` 数组。每项包含定位、`field`、`before`、`after`。字段取 SVG 属性或 `#text`，数值属性用原图的字符串表示。定位可用 `id`、`data-el`、唯一的原 `text`，或 `"match":{"tag":"rect","x":"30","width":"12"}`。每一项须唯一命中并满足旧值。脚本逐项验证、记录变更、反向核对整棵 XML 树，再输出 SVG、PDF、PNG、notes.md 及 edit_log.json。修订数据时须同步修改实际图元、端点、图例或标签；从原刻度换算，不只改标签。

- **分组倍数柱状图。** 下方默认流程适用于对应列结构和 SD 语义。遇到多个版本或相互冲突的来源，先检查日期、勘误或预先给定的优先级；无从决定时标出冲突及原值。百分比、百分点、物理单位和倍数各自保留。

有质控标记的原始数据可传入 `--where 列名 合格值`。从未删行的原表读取，逐组保留真正用于计算的行号，并另记每条排除的源位置和理由。多个变量的缺报分布可能不同，应按各自有效观测分别计算 n、均值和误差。需要重新出图时，把解析、过滤、统计、排版、导出写入同一个可复跑入口，读取调用者给定的路径，并用改变后的输入验算一项可见数值和一项不受影响的数值。

最后逐图回读可见值、单位、误差线、组别和缺报提示。对冲突数据明确标出待核的组、变量和来源，在 notes.md 逐项列候选值。对于原稿的组合路径、裁切、滤镜和字体，打开 SVG 以及 PDF/PNG 检查外观；必要时换用环境提供的、支持原图特性的渲染器。按实际 `case.json` 的输出契约组织 `result.json`，包括案例 ID、状态、真实文件路径、数据来源和不确定性；另保留任务明确要求的说明文件。逐组数值和文件行号或 JSON 位置可从 `statistics.json` 取得。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

每行对应一个组别与条件的组合。默认列为 `gene, condition, mean_fold_change, sd, n, p_value`，允许附带其他列。缺失的 P 值留空。不同列名可在 profile 的 `columns` 中映射。

1. 读取输入目录中的 `case.json`、`task.md` 及材料，核对输出契约。
2. 横轴按基因分组，颜色对应数据中出现的系列，纵轴标明 fold。柱高表示均值，误差线覆盖均值加减一个标准差。每根柱旁显示该行的 n 和已报告的 P 值。
3. 对照 `provenance.json` 及 `elements.md` 检查逐字引文。按实际数据行数逐一核对柱高、SD 范围和已报告的 P 值。`result.json` 的 `数据映射表` 逐行列出图元、绘制值和输入行引文。
4. 查阅 `selfcheck.md` 六项检查和 `result.json` 中的状态。遇到缺列、缺证据或模型约束问题，按 `uncertainty` 定位并核对原材料。

需要校订时，在同一输入和工作目录运行 `--stage prepare`，编辑 `work/cim.json` 后运行 `--stage build --cim work/cim.json`。保留引文、定位符、实体标识和本题所需字段。

导出文件包括可编辑 SVG、内嵌字体的 PDF、PNG 和 TIFF。示例操作见 [README](README.md)。

`qa.data_binding` 按柱列出来源行、组别、系列和绘制值，`legend` 可核验数据类别与颜色。

## 失败处理

自动入口也可从 case.json 读取明确的 `interval_chart` 对象，例如 `{"source":"readings.csv","mode":"raw","group":"group","value":"reading","subject":"meter","unit":"mm","error_kind":"SE","title":"Mean by meter"}`。字段对应前述命令行选项，直接运行 `src/reproduce.py` 即可生成图表、统计和契约结果。该路径导出 SVG、PDF 和 PNG。

材料明确给出独立样品编号和每个样品的技术重复时，在 raw 命令中加 `--subject 样品编号列`。程序先算同组同样品的有效读数均值，再按样品等权统计组均值、SD 或 SE，n 为有有效读数的样品数。

工单要求“同一样品处理后减处理前”的平均变化时，加 `--paired-change before after`，组名取自原表。case.json 的 interval_chart 对应写法为 `"subject":"meter","paired_change":["before","after"]`。每个样品在各条件内先平均技术重复，随后逐样品相减。图中 n 只计两期均有有效值的样品；SD 或 SE 均对这些差值计算。statistics.json 中的 pairs 和 omitted_pairs 保留入选与不完整配对的原表位置。检验显著性或计算配对置信区间另依工单和统计假设处理。

| 状态与原因 | 处理 |
|---|---|
| `failed` · `missing_input:observations` | CSV 表头缺少必需列。核对 profile 的列映射。 |
| `failed` · `no_readable_material` | 输入目录缺少可引用的正文或数据行。检查文件内容及文字层。 |

分组倍数柱状图的 XLSX 入口使用各工作表首个非空行作为表头，读取列名匹配的数据表，按工作表序号和实际行号定位引文。请在 case.json 的 materials 中列出工作簿。

### 区间图交付复核

XLSX 区间图依赖 openpyxl。工作簿有多张表时用 `sheet` 或 `--sheet` 指定表名。默认首行作列名；若前几行是标题或注释，用 `header_row` 或 `--header-row` 指定从 1 开始的表头行号。输出的 `worksheet` 保留工作表名、表头行和列字母；汇总记录还提供 `source_cells` 的单元格地址。用于统计、分组和筛选的列遇到公式或错误单元格时，会报告具体位置。先在保留原表的前提下取得可信的计算结果。未选列中的公式不参与绘图。

汇总表指定 `error_kind` 时核对原文误差定义。明确的 SD、SE、SEM、标准差或标准误列名与要求冲突时拒绝直接套用；含义不明的自定义列名仍需人工确认。无误差汇总使用 `summary` 和 `NONE`，不画误差线。

指定 `series` 时，各系列按图示顺序分配颜色和标记。相邻同组点共用横轴组名；原顺序中不相邻的同组点保留各自位置。通过 `statistics.json` 中的 `series_key` 和各组的 `source_fields`、`rows` 追溯到工作表、列和实际源行。`export_checks.binding.groups` 列出相关 SVG 编号并校验点、端帽和图例颜色。`export_checks.series` 回读 PDF 的图例、组名、样本量文字位置和点色。多于两种系列时标记形态会重复，印刷前请看缩印预览，必要时按工单分面。

汇总表有样本量列时指定 `n_column` 或 `--n-column`。样本量按正整数原值标注，逐组核对 `export_checks.sample_counts` 的列名、源行、SVG 编号和 PDF 位置。指定列有缺报时保留图稿和缺报标注，标准入口返回 `partial`。非整数不能用四舍五入补正。若原表未提供样本量列，省略此参数，图中标注未报告。

从 result.json 的 export_checks.binding.groups 按组名、源行定位 SVG 点、均值标注、区间与上下端帽。编辑后可从 src 导入 interval_chart.audit_marks，用原 statistics.json 的 groups 再核对。它检查图元坐标，不独立证明原表统计口径。样本不足时缺失的误差不补零，工单返回 partial。指定 tif 或 tiff 需 Pillow，按 PNG 原尺寸与分辨率无损导出并回读像素。

用 examples/stations 作为输入目录，核对八组点从 −2 至 5、每组 SE 为 1、n 为 2，第四组均值为 1。constraints.min_font_pt 可设置 PDF 实测字号下限；原例为 6 pt。缩小画布后若低于该值应标为 partial。

区间图在六位有效数字无法区分不同统计值时，对冲突值显示可回读的浮点数。图内方括号列出完整 CI 的上下界，也用于标示很短的 SD 或 SE 区间。纵轴仍包含零，差异过小时请读数值。源数据解析使用双精度浮点数，超出该精度的差异无法保证保留。

在工单中设置 constraints.min_font_pt，或在单独调用 interval_chart.py 时使用 --min-font-pt。程序在列宽和行距允许的范围内放大文本，工单仍以 PDF 回读字号判定是否达标。

请单独保留原始 statistics.json。audit_marks(path, groups) 使用原始 groups 中的摘要复核坐标轴和各组 SVG 元素，另核算均值、位置和端帽坐标。更改样式或顺序同样会触发复核。旧统计文件缺少摘要时只做原有几何与数值核对。若统计文件和图同时被替换，无法凭此验证原始出处。

### 已报告的组间比较

在 interval_chart 中设 `"series":"arm","comparisons":"tests.csv"`。相当于命令行 `--series arm --comparisons tests.csv`。组别和系列共同标识每一个点，顺序默认取首次出现的顺序，手动指定 order 时填写如 `North / A` 的完整名称。比较表用 CSV 或 TSV，列名如下。

```csv
left,left_series,right,right_series,test,p_value,adjustment
North,A,South,A,Two-sided permutation,0.031746,Bonferroni
```

无系列列时省略 left_series 和 right_series。可额外提供 source_sha256，每行填写原始观测表的 SHA-256 以核对版本。P 值列填写该校正口径下原文报告的数值或界限，如 `<0.001`。明确未经校正时填写 unadjusted。不要根据误差线猜测检验或显著性。执行器不计算检验、不替代校正，也无法独立验证检验设计。请确认比较表与观测表使用相同的样本、权重、单位处理和统计口径。

组别不存在、缺失均值、同一端点、同一对重复出现、缺少检验或校正、非法 P 值均拒绝绘图。组间比较不能与 where 或 paired_change 合用。图上每条括号独占一行。按结果的 comparisons 核对比较表行、两组观测行及图元编号，按 export_checks.comparisons 复核 PDF 文字及其边界。如版面不足，请扩大画布或拆分比较。

直接修改 SVG 几何属性不予通过。数值或连接发生改变时，从原数据表和坐标尺度或连接模型重新生成，并核对关联标签。

### 分系列配对与柱图校订

对多组前后配对，在 raw 模式同时提供 `group`（时点）、`series`（分区）、`subject`（独立单位）和 `paired_change`（先后两期）。在每个分区内先将每个独立单位每期的有效重复读数取均值，再算后期减前期。不同分区的同名单位不相配。仅有一对时不补造样本误差。来源行、缺期名单及单位换算见 statistics.json 和 notes.md。

修订带刻度和数字的分组柱状图时，使用原有 SVG 修订入口。若需回读数据映射，原图须有 axes、bars、legend 图层和 unit 轴标识，柱高使用同一零基线，系列以不重复的填色区分。对照 bar_readback.json 检查横轴组别、颜色、图例、数值和实际柱高。原图缺少统计检验时不能推算 P 值。复杂坐标变换和不可唯一定位的图元需手动核对。


### 单位换算复核

原表以 mW 报值而图上使用 W 时，设置 `source_unit` 为 `mW`、`unit` 为 `W`、`scale` 为 0.001。负数和两端区间都乘同一个正倍率，例如 −120 [−210, −90] mW 应为 −0.12 [−0.21, −0.09] W。检查 `statistics.json` 的 `unit_check` 和 `export_checks.binding`。常用 SI 词头区分大小写，识别的列名括号单位与原单位冲突、倍率倒置、带偏移的温度转换都会中止。复合单位仅覆盖部分比率。无法核对的换算保留 `partial`，由材料提供者核实。程序不能从没有单位的纯数值列推断原单位。

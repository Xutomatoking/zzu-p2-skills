---
name: p2-scientific-chart
description: 从科研观测或汇总表制作可编辑图表，计算有依据的均值与误差，标注缺报，并在已有 SVG 上按工单局部修订。
---

# 科研数据图表

先读任务、原表及修订说明，确定原始观测还是已汇总数据、单位、图型、组序、分母和误差定义。按工单选择下面的路径。所有生成的临时配置、统计记录和修改脚本都放在工作目录。

- **原始观测或汇总点图。** `src/interval_chart.py` 从真实 CSV/TSV 读取指定列。在 raw 模式中，每组算术平均按有效观测计算，SD 使用 n−1，SE 为 SD/√n；summary 模式直接采用已报告的均值、误差和样本量。先确认独立观测、重复测量和权重的含义。适合单因子、互不连线的均值点图。指定的排序、单位与误差类型均从工单取得。例如：

  ```bash
  python3 /skills/weekly-skill/src/interval_chart.py /input/observations.csv --mode raw --group station --value level --unit cm --error-kind SD --title "Mean level" --out /app/output
  ```

  若已提供汇总量，改为 `--mode summary --value <均值列> --error-column <误差列> --n-column <样本量列>`。已报告的置信区间用 `--error-kind CI --lower-column 下限列 --upper-column 上限列 --ci-label "95% CI"` 直接绘制；置信水平按原文填写。缺报保留在图和逐组记录中。JSON 对象的记录数组用 `--records-key 键名`，支持每组一个读数数组。需要乘法换算时，指定 `--source-unit W --scale 0.001 --unit kW` 等实际换算关系，均值和误差使用同一比例。单位有平移、需要加权或涉及配对时，先从原材料独立计算，保留过程与原位置。
- **已有 SVG 局部修改。** 复制原图，在副本中定位工单涉及的元素。通过原刻度换算新位置，保留未指定的画布、图层、颜色、轴、其他数据和标注。数值和图例同时更新，记录旧值、新值和来源。用 XML 逐节点核对未指定部分。按下列方式由最终 SVG 产生预览，再打开预览检查字体、裁切、坐标与元素一致性。

  ```bash
  python3 /skills/weekly-skill/src/figure_exports.py /app/output/figure.svg --dpi 300
  ```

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

XLSX 输入使用各工作表首个非空行作为表头。程序读取列名匹配的数据表，按工作表序号和实际行号定位每条引文。请在 case.json 的 materials 中列出工作簿。

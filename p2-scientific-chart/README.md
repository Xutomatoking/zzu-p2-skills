# 科研数据图表

**仓库目录** [`p2-scientific-chart/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p2-scientific-chart)

**入口文件** [`p2-scientific-chart/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p2-scientific-chart/SKILL.md)

为科研数据图表、分组柱状图和统计标注生成可编辑图稿。从有表头的 CSV 或 TSV 提取组别、均值、标准差、样本量和 P 值，通过行定位符核对每根柱。

## 运行示例

需要 Python 3.10 或更高版本，以及 PyMuPDF、Pillow 和 lxml。字体由宿主提供。

```bash
python src/reproduce.py --input examples --out output --work work
```

内置示例材料为 `examples/vegfa_ldha.csv`。每行对应一个组别与条件的组合。默认列为 `gene, condition, mean_fold_change, sd, n, p_value`，允许附带其他列。缺失的 P 值留空。不同列名可在 profile 的 `columns` 中映射。

## 核查产物

核对四根柱的高度、四条 SD 误差线及两处 P 值。`result.json` 的 `数据映射表` 逐行列出图元、绘制值和原始 CSV 引文。 主图使用同一套坐标导出 SVG、PDF、PNG 和 TIFF。位图分辨率为 600 dpi。实际字体、证据和自检结果分别记录在 `output/fonts.json`、`output/provenance.json` 和 `output/selfcheck.md`。

[内核方法](docs/method.md) · [示例 A/B 实测](docs/ab.md)

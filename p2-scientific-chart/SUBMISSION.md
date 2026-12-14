# 科研数据图表

**仓库目录** [`p2-scientific-chart/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p2-scientific-chart)

**入口文件** [`p2-scientific-chart/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p2-scientific-chart/SKILL.md)

## 好任务

为科研数据图表、分组柱状图和统计标注生成可编辑图稿。从有表头的 CSV 或 TSV 提取组别、均值、标准差、样本量和 P 值，通过行定位符核对每根柱。 核对四根柱的高度、四条 SD 误差线及两处 P 值。`result.json` 的 `数据映射表` 逐行列出图元、绘制值和原始 CSV 引文。

## 好作品

横轴按基因分组，颜色对应数据中出现的氧条件，纵轴标明 fold。柱高表示均值，误差线覆盖均值加减一个标准差。每根柱旁显示该行的 n 和已报告的 P 值。 在包根目录运行 `python src/reproduce.py --input examples --out output --work work`，可重新生成图稿及证据表。

## 好效果

在同一自建示例上，关闭部分功能的本地对照组与默认规则组的图元引文溯源率分别为 0.000 和 1.000。数值与单位匹配率分别为 0.0 和 1.0。按规则计数的待复核项分别为 7 和 0。这些数字仅用于本地功能对照，未测人工工时或平台基础 Agent。[A/B 实测记录](docs/ab.md)

# 科研数据图表

**仓库目录** [`p2-scientific-chart/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p2-scientific-chart)

**入口文件** [`p2-scientific-chart/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p2-scientific-chart/SKILL.md)

## 好任务

把观测表或统计汇总表制成可返修的科研图。逐组核对数值、误差、独立样本、单位与已报告的比较。原图勘误时保留未涉及的图层和数据。

## 好作品

均值点图保留原始区间上下限，分组柱图从零线绘出正负值，折线图按照真实横坐标连接同一系列的相邻数据。通过源行与图元索引追溯每根误差棒和每条连接线。已有线性零基线柱图符合校订条件时，从校准表计算新柱高并验证原稿的未改区域。

运行 `python src/reproduce.py --input examples --out output --work work` 可检查倍数柱图。另见 [标注复核和源表改动示例](README.md#从原表到导出件的复核示例)。单纯校验图元坐标无法发现源表已更新，复跑会按当前原表重新计算并列明变动。

## 好效果

在同一自建示例上，关闭部分功能的本地对照组与默认规则组的图元引文溯源率分别为 0.000 和 1.000。数值与单位匹配率分别为 0.0 和 1.0。按规则计数的待复核项分别为 7 和 0。这些数字仅用于本地功能对照，未测人工工时或平台基础 Agent。[A/B 实测记录](docs/ab.md)

上述对照限于随包倍数柱图。其他图型需在真实任务中按给定输入、输出规格和原始材料独立核查。

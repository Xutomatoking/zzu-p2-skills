# 生物机制图

**仓库目录** [`p3-biological-pathway/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p3-biological-pathway)

**入口文件** [`p3-biological-pathway/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p3-biological-pathway/SKILL.md)

从论文图注或通路说明绘制生物机制图和信号通路图，用区室横带、激活箭头、抑制横杠和未定反馈边表达有原文依据的分子关系。

## 从图面回查一处连线

用浏览器打开本次输出的 review.html，在右侧点选记录，高亮绘制在本次 PNG 快照上，几何路径取自实际 SVG。切回“原图”可清除高亮。页尾按段落汇总，选择 ID 可在图中定位。绿色表示来源定位及端点通过检查，橙色表示待核。虚线带问号时不推定方向。高亮与标注不会写回原稿。截图与原文仅保存在本地，向他人转交前应检查引文的使用权限。

可以用随包示例验证。选择一条带横杠的连线，逐项核对两个标签、末端形状及来源段落，再选择问号记录，确认它没有实心箭头。若在外部软件修改 SVG，请重新导出，或根据页面底部的 SHA-256 判断快照是否仍与源图对应。批量核查可直接读取 result.json 中的 qa.edge_readback。该检查不能证明漏边为零。

## 运行示例

需要 Python 3.10 或更高版本，以及 PyMuPDF、Pillow 和 lxml。字体由宿主提供。

```bash
python src/reproduce.py --input examples --out output --work work
```

内置示例材料为 `examples/material.md`。材料需写明实体名称、区室和关系方向。英文规则识别重复出现的分子缩写、激活与抑制动词和未定表述。复杂句可在准备阶段生成的 CIM 中逐项校订。

## 核查产物

核对两条抑制边、一条激活边和一条未定反馈。`elements.md` 可从每条边回查支持它的句子。 主图使用同一套坐标导出 SVG、PDF、PNG 和 TIFF。位图分辨率为 600 dpi。实际字体、证据和自检结果分别记录在 `output/fonts.json`、`output/provenance.json` 和 `output/selfcheck.md`。

[内核方法](docs/method.md) · [示例 A/B 实测](docs/ab.md)

## 修订已有机制教学图

收到既有 SVG 与教学勘误时，沿每条待改关系核对源实体、靶实体、支持原句、区室和极性。明确激活用箭头，明确抑制用 T 形端点。两端明确而作用关系未建立时保留无方向虚线与问号，并把该条证据标为 uncertain。区室或靶向证据不足时，在记录中说明限制。

在 case.json 的 svg_revision 中写入原图 source 与修订计划 plan 的相对路径。计划为每次修改给出唯一图元、字段名、旧值、新值和证据键。证据包含同目录下 UTF-8 原材料、从 1 起算的行号与逐字引文。按原值断言再修改；多个字段可共用一个引文。反向还原这些字段后比对整份 XML，原图层、未改连线和区室随原稿保留。

运行下列自建细胞生物教学例，核对 ATP 的抑制横杠、AMP 的激活箭头、核内读出 N 跨区室虚线及问号。N 为本练习的虚构读出。

```bash
python src/reproduce.py --input examples/revision --out output-revision --work work-revision
```

provenance.json 给出逐字段证据，edit_log.json 保存正反向验证与源图摘要。已有图的矢量导出调用本机 librsvg、CairoSVG 或 Chromium，渲染器不可用时保留修订 SVG 并标记 partial。

## 补充核查范围

中文教学图可用“在条件A下，SUN激活MOON。”或“在条件D下，PEN和PAD分别激活INK和NIB。”描述显式条件和一一对应的两对关系。每个符号须另有独立提及。仅处理简短条件编号和完整肯定句，问句、猜测或未写明对应顺序的多实体句不据此生成确定边。请核对条件文字与各箭头的对应。

虚构教学符号可通过“ASH又称GOLD。”或“ASH别名为GOLD。”独立句声明别名。两端均须先通过核验。图面显示主名及括号别名，区室沿用主名。若同一别名指向多个主名，保留声明、排除该别名所连的边并提示复核。此处理仅覆盖明确的大写符号声明，不推断专业缩写、成员归属或文献中的省略指代。

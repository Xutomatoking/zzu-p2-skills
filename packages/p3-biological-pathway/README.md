# 生物机制图

从论文图注或通路说明绘制生物机制图和信号通路图，用区室横带、激活箭头、抑制横杠和未定反馈边表达有原文依据的分子关系。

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

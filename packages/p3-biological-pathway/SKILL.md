---
name: p3-biological-pathway
description: 从论文图注或通路说明绘制生物机制图和信号通路图，用区室横带、激活箭头、抑制横杠和未定反馈边表达有原文依据的分子关系。本 Skill 负责判定每条边的激活/抑制极性与区室归属；若任务重点是可编辑源文件与期刊导出合规，应改用示意图 Skill（scientific-schematic-editable）。
---

# 生物机制图

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

材料需写明实体名称、区室和关系方向。英文规则识别重复出现的分子缩写、激活与抑制动词和未定表述。中文材料中，规则支持完整陈述句“X激活Y”“X抑制Y”“Y被X激活/抑制”以及“X位于细胞核/细胞质/细胞溶胶/叶绿体/线粒体”。X、Y 使用材料中重复的拉丁字母实体名。逐句回读被动句的作用方向和区室引文；带“可能”“未证实”“不”以及问号的中文句需要判读。复杂句可在准备阶段生成的 CIM 中逐项校订。

1. 读取输入目录中的 `case.json`、`task.md` 及材料，核对输出契约。
2. 植物信号示例中，细胞质和细胞核各占一条横带。抑制用 T 形端点，激活用实心箭头。待确认的反馈用虚线和问号，并在结果的 uncertainty 中记录。
3. 对照 `provenance.json` 及 `elements.md` 检查逐字引文。核对两条抑制边、一条激活边和一条未定反馈。`elements.md` 可从每条边回查支持它的句子。
4. 查阅 `selfcheck.md` 六项检查和 `result.json` 中的状态。遇到缺列、缺证据或模型约束问题，按 `uncertainty` 定位并核对原材料。

需要校订时，在同一输入和工作目录运行 `--stage prepare`，编辑 `work/cim.json` 后运行 `--stage build --cim work/cim.json`。保留引文、定位符、实体标识和本题所需字段。

导出文件包括可编辑 SVG、内嵌字体的 PDF、PNG 和 TIFF。示例操作见 [README](README.md)。

实体须有名称特征且在材料中至少出现两次。按 `docs/method.md` §3 核对机制动词、方向和引文。证据不足的候选保留在 `uncertainty`。

按 `provenance.json` 中的位置重切引文，可核验每条边的主语、动词和宾语。

## 失败处理

| 状态与原因 | 处理 |
|---|---|
| `partial` · `semantic_incomplete` | 材料中没有可绘制的关系。补充能定位到两端实体的原句。 |
| `failed` · `no_readable_material` | 输入目录缺少可引用的正文或数据行。检查文件内容及文字层。 |


## 修订已有机制教学图

收到既有 SVG 与教学勘误时，沿每条待改关系核对源实体、靶实体、支持原句、区室和极性。明确激活用箭头，明确抑制用 T 形端点。两端明确而作用关系未建立时保留无方向虚线与问号，并把该条证据标为 uncertain。区室或靶向证据不足时，在记录中说明限制。

在 case.json 的 svg_revision 中写入原图 source 与修订计划 plan 的相对路径。计划为每次修改给出唯一图元、字段名、旧值、新值和证据键。证据包含同目录下 UTF-8 原材料、从 1 起算的行号与逐字引文。按原值断言再修改；多个字段可共用一个引文。反向还原这些字段后比对整份 XML，原图层、未改连线和区室随原稿保留。

运行下列自建细胞生物教学例，核对 ATP 的抑制横杠、AMP 的激活箭头、核内读出 N 跨区室虚线及问号。N 为本练习的虚构读出。

```bash
python src/reproduce.py --input examples/revision --out output-revision --work work-revision
```

provenance.json 给出逐字段证据，edit_log.json 保存正反向验证与源图摘要。已有图的矢量导出调用本机 librsvg、CairoSVG 或 Chromium，渲染器不可用时保留修订 SVG 并标记 partial。

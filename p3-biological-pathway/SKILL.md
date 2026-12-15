---
name: p3-biological-pathway
description: 按原文与图注生成或局部校订可编辑生物机制图和通路图，核对实体所在区室、跨区室转位、激活和抑制方向，保留未定关系、逐项引文与 SVG、PDF、PNG、TIFF 导出检查。一般结构示意图中的包含、先后关系由 P1 处理。
---

# 生物机制图

**仓库目录** [`p3-biological-pathway/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p3-biological-pathway)

**入口文件** [`p3-biological-pathway/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p3-biological-pathway/SKILL.md)

## 先核对实际任务

图例与自动生成的区室名默认跟随工单语言。可在 case.json 的 constraints 中以 language 指定 zh 或 en。源名称、条件、引文与用户标题照原文保留。单图不自动标 A，需要拼版时提供 panel_label。

先把原图的每条边逐条登记为起点、终点、区室、符号、条件和引文。以实际材料为准，不能套用下方示例中的边数。放大末端核对横杠与边框留白，无法确认的方向保留待核。一句话有多个主语或目标时，对照原句逐项核对每一条线，特别留意转折后的否定范围。

输入目录只读。原图修订优先于新建。若已有 `svg_revision`，按原工单运行。若只有 SVG 和文字勘误，把计划另存到工作目录，原图相对路径与引文文件均以输入根目录为准。使用实际文件名替换下例的 original.svg。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work --source-svg original.svg --revision-plan /app/work/plan.json
```

计划为 JSON 对象，`evidence` 按证据键记录 file、line（从 1 起）与完整原句 quote。每条 `edits` 用唯一 id 或 data-el 选择图元，给出 field、before、after 与 evidence 键。文字用 #text。仅修改有依据的字段。检查 edit_log.json、改后 SVG 及真实 PDF。找不到唯一原件或来源时保留未决项，不能交一张新图冒充已修订。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

材料需写明实体名称、区室和关系方向。英文规则识别重复出现的分子缩写、激活与抑制动词和未定表述。中文材料中，规则支持完整陈述句“X激活Y”“X抑制Y”“Y被X激活/抑制”以及“X位于细胞核/细胞质/细胞溶胶/叶绿体/线粒体”。X、Y 使用材料中重复的拉丁字母实体名。逐句回读被动句的作用方向和区室引文；带“可能”“未证实”“不”以及问号的中文句需要判读。复杂句可在准备阶段生成的 CIM 中逐项校订。

同一段落内，若原文明确给出胞质起点与入核陈述，图中为同一实体保留两个位置及转位边。对照原文确认后续关系属于哪个状态。跨段落、同名实体及带条件的叙述需逐项复核。可能发生的转位不画成确定事实。

1. 读取输入目录中的 `case.json`、`task.md` 及材料，核对输出契约。
2. 植物信号示例中，细胞质和细胞核各占一条横带。抑制用 T 形端点，激活用实心箭头。待确认的反馈用虚线和问号，并在结果的 uncertainty 中记录。
3. 对照 `provenance.json` 及 `elements.md` 检查逐字引文。下方教学样例才需要核对两条抑制边、一条激活边和一条未定反馈。`elements.md` 可从每条边回查支持它的句子。
4. 查阅 `selfcheck.md` 六项检查和 `result.json` 中的状态。遇到缺列、缺证据或模型约束问题，按 `uncertainty` 定位并核对原材料。

需要校订时，在同一输入和工作目录运行 `--stage prepare`，编辑 `work/cim.json` 后运行 `--stage build --cim work/cim.json`。保留引文、定位符、实体标识和本题所需字段。

导出文件包括可编辑 SVG、内嵌字体的 PDF、PNG 和 TIFF。示例操作见 [README](README.md)。

实体须有名称特征且在材料中至少出现两次。按 `docs/method.md` §3 核对机制动词、方向和引文。证据不足的候选保留在 `uncertainty`。

按 `provenance.json` 中的位置重切引文，可核验每条边的主语、动词和宾语。

## 一次定位需要校订的图元

新建图含可回读的有向连线时，打开输出目录的 `review.html`。用现代浏览器选择引文卡，图上高亮该折线及其终点。展开“按来源回查”核对一个句子对应的多条线。按卡片的图元 ID 在 SVG 定位，证据有误时修改工作副本中的模型并重新导出，再看新版快照，勿将旧快照当作修订后的证明。无需联网、脚本或安装插件。

逐条读完图仍须反向查漏。对照材料中每条明确断言，核实是否在清单里出现且方向唯一。反馈、未定连线、原图局部编辑另查 uncertainty 和编辑日志。若页面缺失或当前阅读器不支持高亮，请使用 elements.md 中的 ID 与 SVG 逐一比对。

## 按实图复核关系

逐句与 result.json 的 qa.edge_readback 对照。带 respectively 或“分别”的成对关系按出现顺序配对，被动句交换主客体。多源、多目标且未说明如何配对时记录歧义。不能对所有端点做全连接。两组名单相邻的名称也不构成额外虚线。回读所有实线和虚线，若存在原文没有提出的关系，即使标了问号也要移除。回读记录列出来源、目标、条件、定位符及导出 SVG 的连线与端头检查。图例样本不计作原文关系。检查表只核对已生成的关系，须另从原文反向检查漏边，特别核查限定语、否定词和旧图待改项。

## 失败处理

| 状态与原因 | 处理 |
|---|---|
| `partial` · `semantic_incomplete` | 材料中没有可绘制的关系。补充能定位到两端实体的原句。 |
| `failed` · `no_readable_material` | 输入目录缺少可引用的正文或数据行。检查文件内容及文字层。 |


## 修订已有机制教学图

收到既有 SVG 与教学勘误时，沿每条待改关系核对源实体、靶实体、支持原句、区室和极性。明确激活用箭头，明确抑制用 T 形端点。两端明确而作用关系未建立时保留无方向虚线与问号，并把该条证据标为 uncertain。区室或靶向证据不足时，在记录中说明限制。

若 case.json 已含 svg_revision，读取原图 source 与修订计划 plan 的相对路径。计划为每次修改给出唯一图元、字段名、旧值、新值和证据键。证据包含同目录下 UTF-8 原材料、从 1 起算的行号与逐字引文。按原值断言再修改；多个字段可共用一个引文。反向还原这些字段后比对整份 XML，原图层、未改连线和区室随原稿保留。

运行下列自建细胞生物教学例，核对 ATP 的抑制横杠、AMP 的激活箭头、核内读出 N 跨区室虚线及问号。N 为本练习的虚构读出。

```bash
python src/reproduce.py --input examples/revision --out output-revision --work work-revision
```

provenance.json 给出逐字段证据，edit_log.json 保存正反向验证与源图摘要。已有图的矢量导出调用本机 librsvg、CairoSVG 或 Chromium，渲染器不可用时保留修订 SVG 并标记 partial。

## 分支与反馈复核

检查 result.json 的 qa.panels 中各面板 geometry.overlaps。edge_through_node 表示连线穿过节点，crowded_ports 表示两个端点不足 7 pt，overlapping_routes 表示相邻线段几乎重叠。发生以上问题时调整画布或按证据拆分分支，保留原始节点编号与来源。普通直角交叉另计入 edge_crossings，交点本身不表示连接。检查 PDF 中各个箭头、横杠、区室和未定符号是否与原材料一致。

### 修订核验范围

新标签须逐字见于对应引文，未定问号使用 certainty 为 uncertain 的引文。核对数字的正负号、精度、单位和对应对象。verification 为 field_and_quote 的标记或颜色修改只核验字段和引文，方向及语义仍需看图确认。PDF 无法读回新文字时检查裁切和转曲。渲染优先使用 librsvg 或 CairoSVG，简单静态图可由 PyMuPDF 处理，包括绝对 M、L、H、V 直段的常用末端标记和单直线虚线。复杂 SVG 另需 Chromium 等完整渲染器。导出失败时保留 SVG 并标注 partial。

密集图优先为两侧预留绕行空间。如出现冲突，脚本按不同顺序试排，在节点位置固定的前提下逐边重新选端口。依次比较重叠数、交叉数和线长及折点代价。普通交叉仍可能存在，尤其是两组全连接的并行分支。逐条核对箭头和横杠的终点。

脚本检查相邻走线的端点与拐点。ambiguous_bends 表示不同连线的转弯位置过近，可能把不同来源、终点误读为直连。检查原文明确称为未定的关系时，虚线问号对应 Undetermined relationship，不能推断为已验证方向。

直接修改 SVG 几何属性不予通过。数值或连接发生改变时，从原数据表和坐标尺度或连接模型重新生成，并核对关联标签。

## 原图数值勘误的复核

勘误的引文应包括对象名、读数和单位。检查原图与修改记录中的元素路径、旧值和新值。对于数字开头的文本，原图已有 data-subject、data-series 或明确同行同列名称时，核对能识别的对象名与读数是否相符，成功绑定会在修改项留下 reading_owner。引文来自其他行列或读数被明确否定时应回到原始记录。没有绑定记录时请单独确认对象，尤其是合并单元格、多层变换、重复数值与有歧义的对照句。不要据此改动未指定元素。
原 SVG 保留页面比例。指定 constraints.canvas_px 时单独生成对应像素的 PNG 和 TIFF，比例冲突时查看状态和未满足的约束。

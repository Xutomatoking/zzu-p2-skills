---
name: scientific-schematic-editable
description: Turn a source paper or figure legend into an editable relationship schematic (SVG + vector PDF + 600 dpi PNG/TIFF) where every entity, relation direction and number is anchored to a quotable span of the source. Use for 科研示意图、机制图、流程图、通路图、实验流程、结构关系图、可编辑图稿、期刊导出检查, or when a case asks for a figure source file plus exports that a reviewer can verify. Does not decide activation-versus-inhibition polarity and does not own compartment semantics - use the pathway skill for that.
---

# 科研示意图：从材料到可编辑图稿，再到过检导出件

**仓库目录** [`p1-scientific-schematic/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p1-scientific-schematic)

**入口文件** [`p1-scientific-schematic/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p1-scientific-schematic/SKILL.md)

普通 SVG 文字修订中，若数字和单位分在不同 tspan，请给出完整标签的修改前后文本，或精确指定数字片段。只在能唯一定位单处变更时修订。按 edit_log.json 的 label_before、label_after 与 label_readback 检查符号、数字及单位，并与 PDF 核对。多段同时改变时回到源数据或原稿重建。

先读实际工单、材料和输出要求。按下文选择入口，先生成再复核。示例目录仅用于本地测试。

同名材料按输入目录下的相对路径核对。交付前对照来源表检查每个部件的名称和连接关系。修订已有 SVG 时，核对修改前后的图元 ID、位置和证据，保留其余部件。

## 读图、修订与复跑

1. 先查看实际工单与材料。区分已有 SVG 的勘误、新绘图和数值更新。若没有原图修订要求，先运行下文的单命令流程，在输出目录保留首版及检查结果。确认面板、实体名称和单位后再改模型。
2. 模块说明支持中文设备全名和明确写出的括号编号。例如“采集系统包含前置模块（PRE）、测量模块（MTR）。PRE 包含缓冲器、放大器。MTR 包含采样器、寄存器。缓冲器先于放大器。放大器先于采样器。采样器先于寄存器。采样器的采样频率为 25.00 kHz。”只有单独的先后陈述产生箭头。不能按逗号顺序推断流程。设备全名支持以系统、模块、单元、仪、器等结尾的明确名词。
3. 逐行说明可用“由…组成”或“由…构成”，成员名称要完整。写明“采集顺序：湿度计 → 转换器 → 编码器”或“信号依次经过湿度计、转换器和编码器”才产生对应顺序箭头。不同深度的子组能连续排放时，各有带名称的外框，独立电源等无顺序设备不加箭头。检查 `qa.hierarchy_readback.rows`，每个孩子的最小外框须与直接父节点一致，每个顺序箭头须从上游边界到达下游边界。多父节点、交错路径或空间不足时回到通用布局，逐组复核边界与细线。
4. 读数取明确的单实体句，保留精度、单位与来源。查看 `work/cim.json` 的 `source`、`evidence` 和 `display_text`，比对 `provenance.json`、PDF 可复制文字与 PNG 预览。遇到 `module_record_needs_review`，请回到引文，不补猜数量或从邻近编号推断同一设备。中文全名模式的 `producer` 为 `named_modules`，会从原材料重新核验。更新依据后应改用新输入副本直接重跑。旧模型与新材料不同时自动按原件重绘并标注待复核。
5. 若只要求改原件中的标签，用下述修订入口。提供 `constraints.canvas_px` 时，SVG 和 PDF 保留原画幅，PNG 与 TIFF 用指定的同宽高比像素，`dpi` 默认为 300。检查 `export_checks.raster_readback`。与原版比例或明确最低密度冲突时保留可核验产物，返回 partial。

在包根运行 `python -B examples/check_modules.py --out ../demo-modules`。输出目录须是新路径。该教学例会更改一处延时，分别打开两版 SVG、PDF、PNG、TIFF，验证父子框、三条顺序箭头、读数及版面稳定性。

## 修订原件与运行入口

先按原稿逐个标记包含、先后或无方向关联。外框要包住子组，线条穿框时核对起终点，未指明方向的关系不能添加箭头。

输入目录只读。原图修订优先于新建。若已有 `svg_revision`，按原工单运行。若只有 SVG 和文字勘误，把计划另存到工作目录，原图相对路径与引文文件均以输入根目录为准。使用实际文件名替换下例的 original.svg。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work --source-svg original.svg --revision-plan /app/work/plan.json
```

文字校订可引用可搜索的 PDF。例如证据项 `{"file":"inspection.pdf","page":2,"quote":"Probe T2 read 24.8 °C."}` 表示第二页的唯一引文。页码从 1 开始，原句须落在一个文本块内，空白按单空格处理。用 `edit_log.json` 里的文件哈希、页码、块序号和字符范围核对原件。扫描页或重复引文需补证。父文字只有一条独立的 `tspan` 链时可按父 ID 修改，多个片段需精确指向目标。

计划为 JSON 对象，`evidence` 引用文本时按证据键记录 file、line（从 1 起）与完整原句 quote。每条 `edits` 用唯一 id 或 data-el 选择图元，给出 field、before、after 与 evidence 键。文字用 #text。仅修改有依据的字段。检查 edit_log.json、改后 SVG 及真实 PDF。找不到唯一原件或来源时保留未决项，不能交一张新图冒充已修订。

**做什么**：`/input` 里的材料（PDF/DOCX/Markdown/CSV）→ 可编辑 SVG + 矢量 PDF + 600 dpi PNG/TIFF，
同时给出一份「每个图元 → 原文 locator + 逐字引文」的溯源表和一份机器自检报告。

**一条命令**：

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

**产出**：`result.json`（案例 `output_contract` 全字段 + `status` + `uncertainty` + `change_log`）、
`figure.svg`（真文字、每图元带 `data-el` / `data-cim`）、`figure.pdf`（字体嵌入）、`figure.png`
（600 dpi）、`figure.tiff`、`provenance.json`、`elements.md`、`selfcheck.json` / `selfcheck.md`。

**三条硬规则**：

1. 图上每个实体、每条关系、每个数值，都必须有一条能回原文**逐字重切**的引文；切不出来就降级，不许当事实。
2. 原句明确表示某项机制尚未确定时，用虚线和问号表示。其余缺少依据的候选及引文列入 `uncertainty`。
3. 输入坏了、字段缺了、字体没了，都要写清原因并给出 `partial` / `failed`，**永不异常退出**。

---

## When to use

用在「把文字/图注里的结构与关系画成图」的题目：科研示意图、机制图、通路图、实验装置与
技术路线图、图形摘要的可编辑版本。输入通常是一篇论文或一段图注，加上画布/期刊/导出约束。

**不适用**：纯统计图表的数值计算（那是数据图题）、海报版式设计、插画美化、论文正文写作。

## Inputs

| 输入 | 必需 | 说明 |
|---|---|---|
| `/input/case.json` | 是 | `case_id`、`output_contract`（字段名一字不差平铺）、`constraints`（画布 mm、dpi、格式、期刊） |
| `/input/task.md` | 是 | 人读的任务说明 |
| 材料文件 | 是 | PDF / DOCX / Markdown / CSV / JATS；PDF 每页切成段落块，每块有 locator |
| `--cim`（可选） | 否 | Agent 写好的内容模型；不给时用确定性规则抽取 |

## Outputs

| 文件 | 内容 | 为什么重要 |
|---|---|---|
| `result.json` | 契约字段 + `artifacts` + `export_checks` + `qa` + `sources` + `uncertainty` | 评测直接读这个 |
| `figure.svg` | 分层、可选文字、每元素 `data-el`（稳定 id）与 `data-cim`（内容模型指针） | 可编辑性 5 分 |
| `figure.pdf` | 矢量、字体嵌入并子集化、文字可提取 | 期刊导出要求 |
| `figure.png` / `.tiff` | 600 dpi、RGB、LZW（TIFF） | 投稿与预览 |
| `provenance.json` | 元素 → locator / quote / 是否重切通过 | 可核验性 5 分 |
| `elements.md` | 人读的元素—证据表 | 评委快速核对 |
| `selfcheck.json` / `.md` | 六块自检（契约/证据/模型/几何/导出） | 不许凭感觉交 |

## Pipeline（每步都有可复制的命令）

1. **看材料与契约**

   ```bash
   python3 /skills/weekly-skill/src/reproduce.py --stage prepare --input /input --out /app/output --work /app/work
   ```

   产出 `work/materials.json`（每段 locator、页码、字符数）、`work/cim_draft.md`（草稿实体/关系）、
   `output/prepare.json`（契约字段清单）。先确认 `output_contract` 的字段名，后面要一字不差地平铺。

2. **写内容模型（这一步由 Agent 完成，脚本不猜语义）**

   按 `docs/method.md` §3 的字段写 `work/cim.json`：实体（label/kind/zone）、关系
   （src/dst/type/evidence.quote）、数值（value/unit）、未确定连接（unknown）。
   只提交原句明确支持的主谓宾关系，按被动句的施事校正方向。常规实体须有名称特征且至少出现两次。完整模块清单可直接声明只出现一次的成员。
   允许的机制动词见 `docs/method.md` §3。证据不足的候选保留引文，写入 `uncertainty`。

3. **出图并自检**

   ```bash
   python3 /skills/weekly-skill/src/reproduce.py --stage build --cim /app/work/cim.json \
       --input /input --out /app/output --work /app/work
   ```

4. **读自检，不改图先改模型**

   ```bash
   cat /app/output/selfcheck.md
   ```

   `geometry` / `export` 失败优先改 `profile` 参数或模型（节点太多、标签太长），
   不要手改 SVG——下次重建会覆盖。

## 证据规则

- 引文只从材料**切片**，不改标点、不加省略号；`quote` 必须在某个 locator 的块文本里逐字出现。
- 关系方向以材料句子为准：`A 抑制 B` 不能画成 `B 抑制 A`；被动句（`X is bound by Y`）方向是 `Y → X`。
- 数值与单位一起引：`2.4-fold`、`P = 0.003`、`24 h`、`1% O2`；单位不许「顺手统一」。
- 仅当同一句同时指出两个端点、机制动词和未确定表述时，绘制未定连接。
- 未定关系默认不标方向。仅当工单明确指定虚线箭头、完整引文能重切且主客体和作用词清楚时，才画带问号的虚线开放箭头。例句为 “Whether AMP2 activates REC3 remains unknown.”，工单可写 “Use a dashed arrow for the unresolved route.”。此时箭头只说明被检验的假设方向，关系表仍为 unknown 和 inferred。因果不清的关联、共现、否定句或方向相反的引文不能据此画出假设箭头。检查 qa.hypothesis_arrows，确认导出 SVG 的两个端点、问号和箭头均已核对。复杂复句或含糊指令需人工复核。
- 没有页码就用段落 locator（`S1:p3#para07`），不许编页码。

## Status 判定

| status | 什么时候 |
|---|---|
| `success` | 契约全字段有值、证据 100% 重切通过、几何与导出全过 |
| `partial` | 主体完成，但有字段/证据/几何/导出缺口，已在 `uncertainty` 写清 |
| `failed` | 输入无法解析（空目录、损坏 PDF、无文字层），说明原因与人工接管点 |
| `refused` | 请求超出材料范围（要求补造数据/引用） |

## 失败处理

| 输入异常 | 行为 |
|---|---|
| 无文字层 / 扫描件 | 标 `no_text_layer`，输出 `failed` 或 `partial`，绝不臆造实体 |
| 缺少可读正文 | 保留 failed 和 no_readable_material，在契约字段中标注 unresolved，覆盖项数为零 |
| 字段名不认识 | 关键词表兜底 + 通用 handler，仍写满该字段并在 `_contract_report` 标 `fallback` |
| 实体太多 / 标签太长 | 先降字号到 `min_pt`，再减少 `max_entities`，仍放不下就报 `geometry` 失败 |
| 宿主无中文字体 | `fonts.json` 记录实际字体；中文标签有风险时写进 `uncertainty` |
| PDF 导出失败 | 保留 SVG/PNG，`export_checks` 标失败，`status=partial` |

## 自检

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /tmp/check --work /tmp/checkwork
cat /tmp/check/selfcheck.md     # 期望 6/6 PASS
```

自检不过不许交。六块里任何一块红，`status` 至少是 `partial`。

## 限制（如实写）

- 语义抽取的**上限由 Agent 决定**：脚本只做确定性规则与校验，不代替领域判断。
- 已验证：英文论文 PDF / Markdown、双面板机制图、≤14 实体、≤20 关系、180×120 mm 画布。
- 未验证：中文正文 PDF 的断行、跨页表格、手绘草图输入、>20 实体的稠密网络。
- 不联网、不装包；只写 `--out` 与 `--work` 下的路径。

## A/B 与复用

- `docs/ab.md` 是同一 fixture 上 BASE（关掉模型/证据/避让/矢量导出）与本 Skill 的逐项对照，
  指标由 `kernel/ab.py` 从产物里算，不看自述。
- `examples/` 是**自建同构示例**（不是官方案例）：`case.json` + `task.md` + `material.md` +
  `model.example.json`（Agent 写好的 CIM 样例）。


## 在已有工程图上修订

收到带图层的 SVG 和勘误时，先在原图定位需改的连线、读数或图注。按材料确认流向、单位和读数精度。每次修改选择一个唯一节点，记录一个字段的旧值、新值及它的证据键。一个字段有多个匹配项或原值不符时，核对原稿版本。

已有 case.json 时从 svg_revision 读取 source 与 plan 两个相对路径；计划中的 evidence 使用 UTF-8 材料文件、从 1 起算的行号、逐字引文。图元可按 id、data-el、单一文本或标签和属性定位。路径方向的修改还须在图面确认箭头位于正确端点。两种工单均从 src/reproduce.py 进入。

本包附带换热回路原图与两处勘误，可运行以下命令检查实物。新版沿用原图的图层、尺寸与单位，edit_log.json 保存原图与输出的 SHA-256 和字段逆改核验，provenance.json 按图元列出证据。输入 PNG、截图或 PDF 时仍需按材料重建并说明重建范围。

```bash
python src/reproduce.py --input examples/revision --out output-revision --work work-revision
```

已有图的矢量导出使用本机 librsvg、CairoSVG 或 Chromium。渲染器缺失或启动失败会保留修订 SVG 和引文，result.json 以 partial 记录缺失的导出件。

勘误要求互换两个标签时，两个选择器均使用原图上的文字；两处旧值在改写前一并定位。绘图或修订箭头时，最终 SVG 中每个本地箭头引用都须指向唯一的 SVG marker。通过这一检查后仍需在导出预览中核对箭头方向。

## 物理教学示意图

一条清楚的中文光路陈述可直接进入自动流程。例如“光源 A1 发出的光经过透镜 B2，再到达光屏 C3。透镜 B2 的焦距为 8 cm。光源 A1 与透镜 B2 相距 12 cm。光屏 C3 与透镜 B2 相距 24 cm。”名称使用独立的拉丁字母编号，每个尺寸单列一句。该分支从原文重建，修改后重跑，焦距和两侧距离各自保留单位与引文。两段都给出长度且短段至少占总长 22% 时按比例放置，其余情形标明示意间距。还支持一至三枚透镜串联，例如“光源 A1 发出的光依次经过凸透镜 L1、凹透镜 L2，最后到达光屏 Z1。”多镜时需逐段给出相邻距离且最短段至少占总长 18% 才使用等比例间距。凸凹以文字区分，焦距可带负号。尺寸冲突保留两条来源并省略冲突标注。折转、分光、成像推导、光线角度需逐项判读，不据透镜公式补造尺寸。

### 修订核验范围

新标签须逐字见于对应引文，未定问号使用 certainty 为 uncertain 的引文。核对数字的正负号、精度、单位和对应对象。verification 为 field_and_quote 的标记或颜色修改只核验字段和引文，方向及语义仍需看图确认。PDF 无法读回新文字时检查裁切和转曲。渲染优先使用 librsvg 或 CairoSVG，简单静态图可由 PyMuPDF 处理，包括绝对 M、L、H、V 直段的常用末端标记和单直线虚线。复杂 SVG 另需 Chromium 等完整渲染器。导出失败时保留 SVG 并标注 partial。

### 长标签回读失败时的处理

当 uncertainty 含 label_readback_failed 时，对照原 SVG 和勘误。如果任务只要求修改读数，原标注为 100 mm，证据为 Lens focal length 120 mm，可将 after 精确设为 120 mm，从原稿重跑并检查 PDF。不得简化用户要求逐字保留的标签，亦不得擅改字号或位置。需要完整长句且位置不可动时保留部分完成状态和待核标签。

### 分层图稿修订

若勘误禁止移动原标注，在 plan.json 顶层设 `"lock_positions": true`。默认对带平移、正向缩放或相应对角 matrix 的嵌套组，将文字、矩形框、线段、圆及简单水平垂直路径换到根坐标核对。仅当孤立的 Arial 或 Helvetica 单行 ASCII 标签右端越界且左移后仍有空位时，反算原图层的 x，保留原组、变换、字号和纵坐标。检查 result.json 的 qa.layer_geometry 中的面板范围和估计文字框，并在 PDF 中逐项复查。若旋转、样式、歧义面板或相邻图元妨碍判定，保留原坐标并报告 layer_geometry_unverified。此时需要人工核对排版。

除受限的原有水平箭头整体反转外，不直接修改 SVG 几何属性。数值或连接发生改变时，从原数据表和坐标尺度或连接模型重新生成，并核对关联标签。

## 并列成员与先后关系

对于符号化模块清单，可直接读取如 `FRAME 包含 SRC、AMP 和 OUT。` 或 `FRAME contains SRC, AMP, and OUT.` 的完整陈述。按原文逐个核对父节点和成员，顺序由独立的“先于”或 precedes 语句决定。逗号次序本身不代表先后。含选择、否定、推测或未标明身份的成员须人工核实。

严格先后关系或逐层包含关系形成闭环时，脚本将环上的边及其引文列入 uncertainty，分别标注 precedes_cycle 或 contains_cycle，并以 partial 返回仍有依据的图稿。单独检查这些边，不按文档顺序猜测哪条应当删除。机制反馈可形成回路。

## 实体读数与连线复查

在 numerics 中用 entity 填写实体 ID，value 用字符串保留符号和小数位，unit 保持原文大小写，source.quote 逐字引用同时写明实体和读数的句子。简单独立句如“AMP1 的延时为 4.50 ms。”可自动关联。读数和单位会显示在实体标签下方。多实体引文、条件歧义或与引文不符的读数需复查 measurement_not_grounded。没有实体归属的背景数值留在来源记录中。复杂条件、样本量或跨句引文须人工判断。

对照 export_checks 中的 svg.missing_readings 和 pdf.text_token_check.missing_readings 检查源图及 PDF。另在 qa.panels 的 geometry.overlaps 核查穿框、端点过近或重合的路径。密集图仍可能出现交叉，需放大预览逐条追踪箭头、抑制端和未定关系。勘误中，根层首个覆盖整个 viewBox 的背景矩形与独立面板重合时，优先按面板核对。多个候选面板仍须人工确认。

## 原图数值勘误的复核

勘误的引文应包括对象名、读数和单位。检查原图与修改记录中的元素路径、旧值和新值。对于数字开头的文本，原图已有 data-subject、data-series 或明确同行同列名称时，核对能识别的对象名与读数是否相符，成功绑定会在修改项留下 reading_owner。引文来自其他行列或读数被明确否定时应回到原始记录。没有绑定记录时请单独确认对象，尤其是合并单元格、多层变换、重复数值与有歧义的对照句。不要据此改动未指定元素。

## 交付前复查

完整生成后运行 `python3 /skills/weekly-skill/src/check_example.py --verify-delivery /app/output /input/case.json`，路径随实际目录调整。重点检查图元与引文、越界和交叉线。对照原材料处理 issues，无法解决时保留限制。uncertainty 是待核记录数，逐项阅读 result.json。局部修订和分阶段任务若缺少标准报告，按实际工单核验，不能据此宣称全面通过。

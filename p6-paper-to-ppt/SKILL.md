---
name: paper-to-academic-deck
description: Turn a research paper into a claim-per-slide academic deck (PPTX + PDF + per-slide PNG) where every slide carries a source anchor, speaker notes that add information instead of repeating the slide, and a slide-count/time budget that matches the brief. Use for 论文转学术 PPT、组会汇报、答辩 slides、学术汇报内容组织、按模板适配、讲稿备注, or when a case asks for an editable deck plus page-level evidence.
---

# 论文转学术 PPT：一页一主张，一页一证据

**仓库目录** [`p6-paper-to-ppt/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p6-paper-to-ppt)

**入口文件** [`p6-paper-to-ppt/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p6-paper-to-ppt/SKILL.md)

选择母版时，按输入目录解析带 ./ 或 .\ 前缀的路径。文件名含空格时用引号包住整个路径。先核对实际选中的相对路径，再从导出的 PPTX、PDF 各抽查一页，与指定文件比较页面尺寸和内容。

工单指定母版时，先核对 constraints.template 及母版上的机构标志。报告完成后，逐页对照导出的 PDF 和原始图表。 同名文件请给出相对路径。指定文件缺失或工单与配置冲突时，先补齐或更正，禁止用其他文件替代。

先读实际工单、材料和输出要求。按下文选择入口，先生成再复核。示例目录仅用于本地测试。

duration_min 表示包含问答的总分钟数，qa_minutes 表示从总时长中留给问答的分钟数。对照 outline.md、PPTX 讲者备注和 qa.deck.qa_window 检查时间分配。文字明确写“总计 7 分钟，含 1 分钟问答”或“主讲 6 分钟，另加 1 分钟问答”时，均应安排主讲 6 分钟、问答 1 分钟。若问答是否已计入总时长不明确，先查看部分交付的提示，保留待核标记。

先读工单中的总页数、总时长和问答安排。没有显式预算时，可从 task.md 或 case.task 读取无歧义的数字要求。核对 result.json 的 qa.deck.budget_sources 和导出页数。若文字与 constraints 冲突，按显式配置编排并检查差异提示。

## 最短执行路径

先读原始论文和目标母版。将模板文件名填入 `constraints.template`，已指定的版式用 `constraints.layouts` 按页列出。先做可编辑初稿，再核对逐页主张、原图、统计限定、讲稿与 PDF。如果原文禁止补图，或要求只使用指定原图，设置 `constraints.interval_chart=false`。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --work /app/work --out /app/output
```

先查 `result.json`、`selfcheck.json`，再逐页检查 `deck.pptx` 和 `deck.pdf`。若当前工单需要手写模型，将模型留在工作目录，按下文要求传入。不要将示例数据加入正式案件。

## 先核对实际任务

先在原论文定位研究问题、主要终点、效应及适用边界。逐页核对否定、方向、统计单位和区间。对照图号与图注查看裁图，避免结论页把不显著改成等效。若结论来自模拟、估算或预测，把来源类型保留在主句中，避免把它写成实测发现。

先检查原始 PPTX、论文和工单中的版式、总时间及页数约束。打开实际导出的 deck.pdf，对照 slide_evidence.json 和 result.json 的 qa.render_review 逐页检查。小字、疑似孤字、自动轴刻度属于人工复核提示。若模板要求保留原样，就在修改记录说明问题及页码，保留可编辑对象。

先核对页数、时长、模板与原文。生成前在工作区列出本研究的主结果、比较对象、数值单位、限制及出处。生成后逐项在实际 PPTX 和 PDF 中找回，任何核心读数缺失都应优先用来源明确的结果页替换重复背景。小样、参考文献和图注不得冒充本研究的主要证据。

## 主要结局只在正文、表格或图中时

1. 在 Results 或“结果”内定位主要结局的原句，区分主要终点、探索性亚组、既往文献和敏感性分析。记录比较组、分母、观测时点和单位。四页短报告先保留问题、比较方法、主要证据、适用边界。正文明确标记主要结局时，自动选句会一起比较摘要和正文。缺少明确措辞时，用 `--cim` 把核定的结果句放到对应页。
2. 硬性要求展示原图时，优先在 `constraints.required_figures` 中填写编号数组，例如 `["Figure 2", "Table 3"]`。也支持任务书中的“展示图2”“Show Table 3”等直接指令。含备选、排除条件或复杂组合时请手工核对。自动选页优先查找原句中的同号图表，显式页稿保持作者的页序。检查 `required_figures.json` 的展示页和缺项，缺图会保留部分交付。不要用 `citation_only` 代替指定图表。
3. 对照 `slide_evidence.json` 内的 `evidence.locator` 与 `figure.locator`。前者定位主张，后者定位图注。再用 `figure.page` 和 `figure.clip` 回到同一来源 PDF。声明图号与引句冲突、分图无对应标签或一页有多个不明确的编号时，拆页或更正引文后重新生成。
4. `pdf_figure_audit.json` 单独记录原 PDF 裁剪、PPTX 内嵌图的哈希与像素核对，以及导出 PDF 中图片的位置和渲染差异。Office 可能重新压缩图像，因此导出页用缩略图比较，不能代替核对图内坐标、单位或统计结论。对只有位图的结果，请放映原图并在图例上指出对应组，避免把估读值写成精确文字。
5. 对规则、有文字层的表格，`figure.table.rows` 记录单元格行列、文字及 PDF 边框。可用 PyMuPDF 的 `page.get_textbox(fitz.Rect(cell["bbox"]))` 逐格回读。单行表或指标名称有唯一最高词项匹配时，版面足够会把表头和候选行另放为可编辑文本框。检查 `selected_row`（含表头、从 1 开始）、`selected_by` 和 `editable_extract`，核对候选行确属主要结局。匹配有歧义、合并单元格、复杂多层表头或扫描图表均需人工确认。原始图表保留为图片。

## 指定图表、样本量与限制

英文汇报可在 constraints.notes_language 中指定 en，中文讲解指定 zh。未指定时先读 language 和任务书的讲稿语言，再按原文判断。自动提示、时段和图表指引会采用讲稿语言。引用的原文、文件名和自写讲稿保留原样，不自动翻译。若原文与目标语言不同，需在 CIM 中提供核对过的讲者提示。

复核主要比较时，查 paper_scope.json 的 primary_interval 和 conclusion_scope_*。有独立来源的区间句在图下有足够空间时采用可编辑文字，否则在备注中核对。特别留意统计不显著与等效的区别。图表未能匹配时核对页内警告及缺图清单。

若自动生成的主要差值页已在本页备注引用唯一的等效限制原句，且该页明确报告不显著，程序会再次核对来源和版面，尝试把底部讨论问题换成这条原句。使用内置版式时，正文页脚并列两条定位。使用指定模板时，两条定位放入备注。引文歧义、空间不足或使用自写页稿时保留原提示。speakers_notes.md 中的原文引句单列为核验材料。

独立图片和 PDF 中的表格可以同时使用。在 `figure_map` 填写外部图片及摘要，在 `required_figures` 列出要展示的图表编号。中文“表 3 样本特征”等空格分隔的短题名可用于定位原表。检查 `figure.caption` 是否保留原题名，以及 `figure.clip` 是否涵盖全部表头、单位和外框。只有正文提到编号、题注不清楚或多个区域竞争时，请回查原 PDF。

自动模式处理带明确方法、结果和局限性标题的单篇 PDF 且任务指定展示图表时，会用主要比较区间、研究设计、分组数量或推断范围替换重复题注和重复的图像文件说明。若原表由单元格矩形逐格绘制，只有能验证完整网格时才会将裁剪扩至外框。`figure.clip` 是放映时使用的原图区域，`figure.table_text_bbox` 若存在则记录提取单元格文字所用的检测区域。

在结果节，若主结果紧接着一个独立差值区间句，自动模式会检查原文连续性、比较对象和计量单位。可关联的原句优先占用重复题注页，页数紧张时保留在讲稿，另列 `note_evidence`。查看 `paper_scope.json` 中 `sample`、`scope`、`primary_interval` 的正文或备注位置。若识别出的某一类依据全部缺失，或出现 `unresolved_interval`，证据检查失败并保留部分交付。请按 `missing` 中的原句与定位核对归属。自动检查只覆盖识别出的原句，仍需人工核对各组分母、随访时间、先导研究、次要结局限定和外推条件。

**做什么**：论文/材料 + 听众与时长约束 → 可编辑 `deck.pptx` + 矢量 `deck.pdf` + 每页 PNG +
每页证据映射 + 讲稿备注 + 页级自检。

**一条命令**：

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

**产出**：`result.json`（契约字段全平铺）、`deck.pptx`（真文本框、真备注）、`deck.pdf`、
`previews/slide-*.png`、`contact-sheet.png`、`slide_evidence.json`、`speakers_notes.md`、
`outline.md`、`selfcheck.json` / `.md`。

**三条硬规则**：

1. **一页一个主张**：标题是一句可反驳的话，不是「结果」这种章节名。
2. **每页可回溯**：每页挂一条原文引文（或图号/表号），能重切才算数；`slide_evidence.json` 逐页记。
3. **备注不复读**：讲稿要说「为什么讲这页、会被问什么」，与页面文字重合度过高会被自检拦下。

预览突出显示数值的页时，同时核对原句中的负号、比较符和区间两端。置信水平和实验条件另随原句保留，数字卡片应展示对应观测。

---

## When to use

用在「把论文/材料变成可讲的演示」的题目：论文转 PPT、组会/答辩/评审汇报、按听众与时长重组、
套用单位模板、在既有 deck 上做增量编辑。输入通常是论文 PDF + 明确的页数/时长/模板约束。

**不适用**：科研绘图本身（那是示意图题）、论文正文润色、统计重算。

## Inputs

| 输入 | 必需 | 说明 |
|---|---|---|
| `/input/case.json` | 是 | `case_id`、`output_contract`、`constraints`（audience / duration_min / slide_count / template） |
| `/input/task.md` | 是 | 人读的任务说明 |
| 论文或材料 | 是 | PDF / DOCX / Markdown；每段有 locator，引文从这里切 |
| `--cim`（可选） | 否 | Agent 写好的 `deck.json`（页主张 + bullets + evidence + notes + minutes） |

## Outputs

| 文件 | 内容 | 为什么重要 |
|---|---|---|
| `deck.pptx` | 采用指定模板尺寸，默认 16:9，含可编辑文本和讲者备注 | 可编辑性、可放映 |
| `deck.pdf` | 与 PPTX 同一几何的矢量导出 | 换机不崩版 |
| `previews/slide-*.png` | 每页一张，150 dpi | 评委不用打开 PPT 也能看 |
| `slide_evidence.json` | 每页 → claim / quote / locator / figure | 可核验性 5 分 |
| `speakers_notes.md` | 逐页讲稿 | 讲解逻辑 |
| `outline.md` | 页序 + 分钟数 + 证据 | 主线是否成立，一眼可见 |

## Pipeline

1. **读约束，先算页数和分钟**

   ```bash
   python3 /skills/weekly-skill/src/reproduce.py --stage prepare --input /input --out /app/output --work /app/work
   ```

   用 `constraints.slide_count` 指定正文页数，`duration_min` 指定总时长。总时长含问答时填 `qa_minutes`，主讲按逐页权重分配剩余分钟。用 `outline.md` 核对时间窗。

   提供 `constraints.template` 时沿用模板画布和母版，移除示例页，在模板的命名版式上填入可编辑内容。`template_report.json` 列出移除数与逐页文本核对结果，使用模板时优先从最终 PPTX 经 PowerPoint 或 LibreOffice 导出，检查 template_report.json 的 render.fidelity。若为 limited_preview，简化预览无法保证母版一致，保留 partial。请另查自定义页脚、装饰和主题字体。

2. **写 deck spec（Agent 负责内容）**

   `work/deck.json`：每页 `claim`、`bullets`（≤3 条、每条 ≤2 行）、`evidence.quote`（逐字）、
   `evidence.figure`（`Fig. 3B` / `Table 1`，必须真实存在）、`notes`（讲稿，别复读页面）、`minutes`。

3. **生成并自检**

   ```bash
   python3 /skills/weekly-skill/src/reproduce.py --stage build --cim /app/work/deck.json \
       --input /input --out /app/output --work /app/work
   cat /app/output/selfcheck.md
   ```

4. **看预览再改**

   `previews/` 每页 PNG 是最终版式；改内容改 spec，改版式改 profile，不要手改 PPTX。

## 证据与图表规则

- `evidence.quote` 必须能在材料里逐字找到；图号（`Fig. 3B`）必须在该材料的图注里出现过。
- 数值、单位、分组、`P` 值原样搬运：`2.4-fold`、`P = 0.003`、`n = 3 donors`。
- 示意图不能当实验数据用：机制图只讲关系，数值必须来自结果段。
- 别人的结果不能写成「我们」；材料没做的实验，写进 limitations，不要补。
- 讲稿与页面文字的 Jaccard 相似度 < 0.5（自检里会算）。

## Status 判定

| status | 什么时候 |
|---|---|
| `success` | 页数/时长符合约束、每页证据可重切、导出与备注检查全过 |
| `partial` | 页数或时长超限、某页证据缺失、备注复读、模板未套上 |
| `failed` | 材料无法解析或没有任何可用页 |

## 失败处理

| 情况 | 行为 |
|---|---|
| 指定的模板文件缺失 | 用内置 16:9 母版，结果标记 `partial`，报告 `missing_input:template` |
| 模板存在但占位符不足 | 沿用画布和母版，在可用区域回退到主题文本框，检查回退记录和原生预览 |
| 图号对不上 | 该页证据标 `figure_not_found`，`status=partial`，不猜编号 |
| 页数超限 | 按 claim 重要性截断，`uncertainty` 记录被删页 |
| 溢出版面 | 先缩字号到 `min_pt`，再砍 bullet，最后才缩文本框 |

## 自检

```bash
cat /app/output/selfcheck.md    # 期望 5/5 PASS：contract / evidence / structure / export / notes
```

## 限制（如实写）

自动生成的备注会优先核对主张所在段的范围限制、观测方式或结果。打开 PPTX 备注页和 `slide_evidence.json`，通过 `note_evidence` 的定位及字符区间回读原句。页数不足时，仅在已有证据的句界拆页。

- 逐页 PNG 来自所交付的 PDF。核对母版背景、页脚、标题及关键图表有无遮挡。
- 已验证英文论文、10 页 / 12 分钟、单栏正文、内置母版，以及有样页的 4:3 模板和含问答的教学报告。
- 未验证超宽表格、公式图片化、双屏演示备注打印机版式。
- 不联网；不写 `--out` 与 `--work` 以外的路径。

## A/B 与复用

- `docs/ab.md`：BASE（把论文按句子切块贴页）与本 Skill 的对照，指标从产物算。
- `examples/`：自建同构示例（`case.json` + `task.md` + `material.md` + `model.example.json`）。
 
## 单段摘要的页级核对

同段含结果和至少两类其他论证内容，且候选句超过页数时，自动模式先去重，再按句筛选主张。逐页检查 `slide_evidence.json` 的 `claim` 是否覆盖研究问题、比较方法、主要估计与适用范围。特别核对以下两点。

- 把摘要中的既往发现、示意图和探索性结果与本研究的主要结果分开。对照 `evidence.figure` 与原文，中文图表编号只表示文字引用，不能证明已提取图片。
- 用原段落的 `[char_start:char_end]` 回读引句，确认负号、单位和区间。对照讲者备注中的过渡语及下一页主题。规则只能识别常见措辞，遇到多项研究共用摘要或交叉引用时，使用人工核定的 `--cim`。

### 精确定位与讲解提示

逐页对照 `outline.md` 和 PPTX 讲者备注。形如 `S1:p1#b03[80:145]` 的记录使用材料块内从零开始、末端不含的字符范围。遇到同一段中的次要或探索性终点、成本及既往研究时，先检查与主张是否属于同类证据。自动生成的同段补充还需匹配主题词，缺少对应依据时只保留讲解提示。短句页可能附一条讨论问题，问题不代表论文结论。若源文件含糊，请人工核查人群、观察时间和终点。

## 论文另附独立图表文件

在 `case.json` 内填写 `constraints.figure_map`，例如 `{"Figure 2":{"path":"delay.png"},"图 3":"distance.png"}`。映射项表示本次必须展示的图片。把主张选在逐字含有该图号的原句上，必要时用 `--cim` 指定页序。一页限一张映射图。支持 Fig.、Figure、Table、图、表与数字编号，分图字母须一致。只读输入目录内的静态 PNG 或 JPEG，推荐 RGB PNG。若有可信源文件摘要，可在 path 旁提供 sha256。不要自行猜测图号与文件的对应关系。

核对 `slide_evidence.json` 的原图路径、图号、来源哈希与文字引文。查看 `figure_audit.json` 中 PPTX 图片字节、四边裁切、宽高比、PDF 图片位置和 RGB 像素、PNG 全页重渲染结果。未使用、重号、缺失、校验错误或回读不一致时按 partial 处理，保留可复核正文。遇到调色板、透明度或色彩转换时，RGB 核对可能失败。像素比对不能证明图内数字和主张在科学意义上一致，须逐一复核图例和单位。插入图片保留原貌，图内数据点不可单独编辑。

可用 `examples/make_charts.py` 在本地生成合成材料与模板，参见 `examples/README.md`。

## 分离图像复核

`figure_map` 中的文件名及图片文本元数据 Title、Description、Caption 如含可识别图号，必须与映射一致。不同编号复用同一文件摘要会暂停这几张插图并保留正文，详见 `figure_audit.json.errors`。多面板请分别提供标清编号的独立图片。无编号元数据仍依赖作者映射，`reference_signals` 为空时尤其要逐张核实原图。未执行 OCR，图片内的数值、单位和内容语义均需人工核对。

### 长文中的引文范围

在自动选页时，独立的 References、Bibliography 或参考文献等标题之后的文献条目不作为正文主张，附录与补充材料标题恢复取句。检查 `selection.json` 中跳过的块号与所选主张。显式映射图号优先保留，研究问题、方法和范围也占页数。核实图注是否确属本文结果。若标题与条目混排在同一个 PDF 文本块中，或多个研究共用相似图号，请手工提供带定位的页稿。

### 无映射复合图

PDF 图注带有 (A)、(B) 等标记时，检查与图注同页、同一行或连续矩形网格的候选位图及左上方可提取的独立字母。每个字母必须唯一对应一幅位图，且不能与其他图注竞争。检查 `panel_audit.json` 的源文件、定位、面板框、整图框及摘要。缺失或歧义会暂停该图并返回 partial。按图注字母顺序从左到右逐行核对，grid 给出行列数，tags 给出标签框。另有 figure_map 时，未映射的 PDF 候选图仍须过此检查。只支持下方有图注、各行列对齐、标签可从文字层读取的布局。异形拼图、内嵌文字和扫描件请单独核对。

### 来源与图像复核

核对 result.json 的 uncertainty 和每页的 evidence。主张与引文不完全一致时，展示引文，尤其要保留否定、比较对象、单位和范围。显式的“本研究：既往综述……”归属矛盾另见 source_review.json。请人工检查隐含转述、跨句和跨文献归属。

PDF 中引用的图缺失、正文和图注单一浓度同数异单位、或 PDF 提取区域中位图有效分辨率低于 72 DPI 时，保留待复核稿，检查 no_matching_source_graphic、unit_conflict 和 low_resolution_source。72 DPI 是内部提示线，不代表出版质量标准。source_images 的 pixels、bbox 和 effective_dpi 分别记录源像素、原文显示框与有效分辨率，输出栅格化 DPI 不能替代源分辨率。纯文本材料仅作引文的图号不强制配图，可在指定幻灯片设置 require_figure 为 true。

### 起始稿修订

在 case.json 的 constraints.source_deck 填写输入目录中的 PPTX 文件名。先从工作目录 original_pages.json 找到原生 slide_id，再在 case.json 顶层 edits 中指定修改。shorten 需提供 slide_id、text 和 replacement。检查 edit_log.json 和保留页，另存原稿。普通论文转稿时省略 source_deck。

仅当任务明确接受图号或文字引文且无需展示原图时，才可显式设置 constraints.citation_only 为 true。找不到原图的非图页会标注 citation_only_no_graphic，讲者备注说明未匹配到图像。需要原图时保持默认，切勿用该选项跳过缺图核验。

长论文短报告请对照摘要中的主要估计、比较对象及限制检查选页。单篇有独立摘要和量化结果的论文，在 4–14 页自动提纲中优先保留研究问题、方法、主读数、适用边界和有来源的图示。核对 work/deck.json 中 story_role、原句和 locator，检查被省略的次要结果是否改变结论。计划中的研究不能当成已验证的结果。摘要中出现不相关的数字、分组条件不完整或图号与正文不一致时，回到论文正文并用逐页引文显式改稿。显式图号映射与作者提纲优先。

## 模板中的证据与不确定性

- 在 `constraints.layouts` 按页写原版式名称，末项可复用。自写页面可用 `template_layout` 指定单页版式。若没有指定名称，按正文和插图需要选择。优先填充标题、正文、图片及通用内容占位符，继承主题和版式。只有示例页已启用的同版式页脚才随页复用。未指定模板时用内置版式。
- 在 `template_report.json` 查看 `requested_layout_used`、`required_placeholders_inherited`、`filled`、`paragraphs`、`release_issues`。查对正文实际字号、槽位索引、图片边界和最终 PDF。疑似字体替换、缺槽或版式缺失需要人工复核。
- 模板页的精确文件与字符定位在备注和 `slide_evidence.json`。若同一来源在所选主讲页中仅有一条能核实的总体样本或适用范围限制，主要结果页可并列该原句，查看 `scope_evidence`。遇到不同研究、亚组、来源歧义或超长条件，需人工确认归属。
- 明确报告单一差值、单位和完整跨零置信区间时，程序按原文的上下限判断区间是否跨零。在有足够空间的宽正文槽中可添加原生 XY 图，菱形是估计值，横线为报告区间，零线表示差值为零。不会据此推断等效、效应方向或另算显著性。比值、多区间混用、缺单位或重叠风险较高时不画。用 `constraints.interval_chart=false` 关闭补图。
- 单一主结果可以写成 `difference=−1.20 points (95% confidence interval: [−4.70 points, +2.30 points])` 或 `差值为−0.91毫米（95%置信区间：[−2.77毫米，+0.95毫米]）`。核对负号、小数末尾的零和单位。点估计必须带单位，区间两端共用同一单位或各自标明相同单位。遇到多条读数、不同单位、相对指标、括号不完整等情况时保留原句，勿根据相邻数字补图。
- 在 `interval_reading` 查原文中的值、字符范围和定位。在 `template_report.slides[].interval_chart` 核对每个 `marks` 的原值、工作簿地址、缓存及 PDF 中可见标签。图表可在 PowerPoint 中编辑。数据标签保留原文精度，修改数据后请同步校核标签和标题或重新生成。

## 交付前复查

完整生成后运行 `python3 /skills/weekly-skill/src/check_example.py --verify-delivery /app/output /input/case.json`，路径随实际目录调整。重点检查主张出处和参考文献排除情况。对照原材料处理 issues，无法解决时保留限制。uncertainty 是待核记录数，逐项阅读 result.json。局部修订和分阶段任务若缺少标准报告，按实际工单核验，不能据此宣称全面通过。

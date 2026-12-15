---
name: p8-academic-outline
description: 在需要按听众、演讲时长和页数预算安排学术汇报时使用。输出含逐页主张、证据、讲解目的、预计问题和独立备答区的提纲。
---

# 学术汇报内容组织

**仓库目录** [`p8-academic-outline/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p8-academic-outline)

**入口文件** [`p8-academic-outline/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p8-academic-outline/SKILL.md)

选择学院母版时，按输入目录解析带 ./ 或 .\ 前缀的路径。文件名含空格时用引号包住整个路径。先核对实际选中的相对路径，再从导出的 PPTX、PDF 各抽查一页，与指定文件比较页面尺寸和内容。

按工单的 constraints.template 或模板文件名核对实际母版，再检查首张幻灯片和讲稿中的主张、数据区间和观众信息。 同名文件请给出相对路径。指定文件缺失或工单与配置冲突时，先补齐或更正，禁止用其他文件替代。

先读实际工单、材料和输出要求。按下文选择入口，先生成再复核。示例目录仅用于本地测试。

打开 presenter.html 对照主张、时间段、引文和出处。用“查备答”检索现场追问，返回主讲后确认计时状态。出现待核提示时先回到原始材料，勿把未通过定位复核的引文用作答复。

## 最短执行路径

先锁定听众、页数、主讲和问答预算。指定版式写入 `constraints.layouts`，模板写入 `constraints.template`。先交付初稿，再核验主讲与备答的边界，打开 `presenter.html` 逐页排练、查引文和备答，按实际用时重跑。只允许原图时设 `constraints.interval_chart=false`。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --work /app/work --out /app/output
```

先查 `result.json`、`selfcheck.json`，再逐页检查 `deck.pptx` 和 `deck.pdf`。若当前工单需要手写模型，将模型留在工作目录，按下文要求传入。不要将示例数据加入正式案件。

## 先核对实际任务

按实际受众与分钟数确定主线，分别检查主要结果、探索结果和适用范围的顺序。留出答疑时间，核对每页转场和提问能否由该页证据回答。在主讲与备答中都保留预测、仿真等限定词，明确哪些主张仍待实测验证。

先检查原始 PPTX、论文和工单中的版式、总时间及页数约束。打开实际导出的 deck.pdf，对照 slide_evidence.json 和 result.json 的 qa.render_review 逐页检查。小字、疑似孤字、自动轴刻度属于人工复核提示。若模板要求保留原样，就在修改记录说明问题及页码，保留可编辑对象。

先写出指定听众要做的决定或最可能问的问题。按主讲与问答时长排页。逐页回到原文确认数据来自本研究，尤其核查文末参考文献、附录及既往研究。打开最终 PDF 检查每个主张、讲者备注和备答依据是否在同一证据范围内。

从 `case.constraints` 读取 `audience`、`duration_min` 和 `slide_count`。按听众的决定或技术问题选择主线。主报告的每一页用一句主张、一条逐字引文、讲解目的和预计问题说明为什么值得占用时间。备答内容单列，主讲分钟数仅分配给正文。

可直接运行默认规则，也可用 `--cim plan.json` 指定主线顺序。输入 `slides` 数组的条目包含 `claim`、`evidence.quote`，可附 `why`、`question`、`bullets` 和补充 `notes`。在 `qa_backup` 中提供 `question`、`claim` 和 `evidence.quote`。默认规则从材料中选取不同论证角色，给专业听众的测量方法或一般听众的主要结果分配更多时间。

核对 `outline.json` 的 `slides` 分钟数之和、`qa_backup` 的证据，以及 PPTX 中每页的讲者备注。证据不足以覆盖页数时查看 `selfcheck.json` 的结构检查。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

[示例与复现步骤](examples/README.md) · [实测指标](docs/ab.md)

在 `outline.json` 中可核验主讲页的分钟数和备答的原文位置。遇到既往文献、主要结局和探索性结果并列时，逐项核对人群、比较对象和置信区间。规则按关键词粗分角色，有歧义时用 `--cim` 明确取舍。

提供 `constraints.template` 时保留母版和画布，移除样页，使用命名版式和原生占位符。`template_report.json` 逐页记录可编辑正文、备注定位和 PDF 文本检查。使用模板时优先从最终 PPTX 经 PowerPoint 或 LibreOffice 导出，检查 template_report.json 的 render.fidelity。若为 limited_preview，简化预览无法保证母版一致，保留 partial。

遇到零结果时，主讲保留原文对差异、显著性和适用人群的限定。图号和对应主张一同引用。排练时可直接使用 `outline.md`，正文后的主讲提示与独立备答列出问题、答复和材料定位。

总时长包含问答时，填入 `constraints.duration_min` 和 `constraints.qa_minutes`（分钟）。逐页核对 `start_min` 与 `end_min`，再核对 `qa_window` 的终点。面向工程听众优先分配方法讲解时间，面向决策听众优先分配结果解释时间。备答优先使用主讲之外的原文。

## 失败处理

| 状态与原因 | 处理 |
|---|---|
| `partial` · `missing_input:claims` | 材料支持的独立主张不足。核对证据来源和页数预算。 |
| `failed` · `no_readable_material` | 输入目录缺少可引用的正文或数据行。检查文件内容及文字层。 |

## 预演与取舍

同一份材料可在不同输出目录分别试跑以下听众，检查 `outline.json` 的 `narrative_role`、分钟数和讲稿。

- `博士答辩` 或 `doctoral defense` 优先展示原文明确声称的贡献，接着讲验证方法、结果及局限。查不到贡献时不补写创新。贡献仅代表作者的主张，需另查既有工作与对照。
- `外审` 或 `external review panel` 先讲结果，再交代方法与边界。核对置信区间和参照条件，防止把不显著解读为等效。

默认自动排序只对候选原句做关键词分类，`--cim` 可保留手工页序。备答中的 `related_slide` 指向适合继续讨论的主讲页，`discussion_role` 说明该页用途。回答依据须另查备答自身的 `evidence`。话题匹配不保证两处数据来自相同群体，引用前要回读。无法核对原句或没有匹配主题时，备答不附跳转页码。

### 复核讨论问题与用时

自动模式只在同一来源内寻找备答对应页。检查 `shared_terms` 的重合词或物理量与单位，例如功率与 W。缺少唯一匹配、成本主题不一致时保持独立。相同单位仍可能属于不同测量，必须复核研究对象和测量条件。短句页可能附讨论问题，讲稿与提纲里的 `[起点:终点]` 是材料块内字符范围，从零计数，末端不含。PPTX 备注显示计划时段，按累计秒数四舍五入，未测量实际语速。

## 排练与控时

先生成提纲，再运行以下命令。每页讲完按一次回车，末行输出逐页用时和主张序列摘要。

```bash
python src/pacing.py /app/output/outline.json
```

把输出中的 `rehearsal_seconds`、`rehearsal_sha256` 放入 case.json 的 constraints 后重新生成。摘要随主张及顺序变化，旧摘要会触发冲突提示。未提供摘要的手填秒数需自行确认页序。计时器仅测量按键间隔，讲稿变动要重新计时。

`outline.json.pacing` 记录每页时长需求、目标、压缩量和来源。缺少记录时按中文每分钟 220 字、西文或数字每分钟 120 词，每页加 3 秒换页估算，仅覆盖主张。页面按 0.01 分钟规划，向上取整后若不能容纳主讲则返回 partial，原定问答时间保留。估算可行仍需实际排练。

组会优先保留材料中明确完成的试点进展。页数紧张时检查结果页备注中的限定条件，答辩和外审分别复核创新与证据强度。校准设备与唯一对应的物理量可作为备答导航，单位相同的多页仍须人工确认。

### 超时后的压缩试讲

主讲超过预算且每页引文已核验时，打开 `short_script.md`。仅朗读逐页正文，展开说明、讨论题与追问留给问答。首屏为方法或进度时可补入同一来源中唯一的研究问题，结果页可附同源唯一的范围限制。若来源含多项研究，请先核实是否针对同一比较。讲稿不截断数值、否定词或限定条件。每页目标按原逐页秒数加权，原始用时、压缩稿估算与复测应分开保存。

运行 `python src/pacing.py /app/output/outline.json --short`，按屏幕上的压缩稿逐页实讲计时。估算或生成稿件不会自动消除超时状态。将新计时字段放入 constraints 另存一次复测，保留旧目录。未输入原始讲稿时，无法计算删减了原稿的哪些词句。

### 将压缩稿复测带回成稿

保留原 constraints 中的 rehearsal_seconds 和可选的 rehearsal_sha256。在原 constraints 中合并 `--short` 计时器末行给出的 `short_rehearsal` 对象，重新运行入口并指定新输出目录。记录包含 source、seconds 和 script_sha256，分别为来源、逐页用时和绑定页序、逐字稿、引文定位及时间目标的摘要。来源 stopwatch 表示本地按键，manual 表示手填，synthetic_audio 和 simulation 用于明确标注合成音频和模拟测试。来源由调用方声明，无法由工具确认真人身份。

核对 `outline.json.pacing.recheck`、逐页讲者备注和问答窗口。原压缩需求保留在 pages；复测必须逐页达标且合计不超预算。记录过期、缺页、秒数无效或任一页超时都保留 partial。合成音频通过仅说明该段录音时长符合分配，不能替代真人试讲与现场问答。压缩稿或目标改变时重新计时。

### 决策汇报的取舍

在 constraints.audience 写明委员会或决策层，在 task.md 标出要讨论的预算、工时或经费。自动选页优先保留结果和适用范围，其次列明缺失的核算、带单位的投入及建议。用 outline.json 的 narrative_role 和 evidence 逐页核对。resource 表示材料中列出的金额或时间，须按引文区分估算与实付。resource_gap 表示明确写明的缺口。未提及成本时不可推断为零。校验周期、币种、总量与人均口径，不从单点记录推算扩点支出。分组与抽样细节可在备答查阅。复杂语境请手工指定主张与引文。

### 来源与图像复核

核对 result.json 的 uncertainty 和每页的 evidence。主张与引文不完全一致时，展示引文，尤其要保留否定、比较对象、单位和范围。显式的“本研究：既往综述……”归属矛盾另见 source_review.json。请人工检查隐含转述、跨句和跨文献归属。

PDF 中引用的图缺失、正文和图注单一浓度同数异单位、或 PDF 提取区域中位图有效分辨率低于 72 DPI 时，保留待复核稿，检查 no_matching_source_graphic、unit_conflict 和 low_resolution_source。72 DPI 是内部提示线，不代表出版质量标准。source_images 的 pixels、bbox 和 effective_dpi 分别记录源像素、原文显示框与有效分辨率，输出栅格化 DPI 不能替代源分辨率。纯文本材料仅作引文的图号不强制配图，可在指定幻灯片设置 require_figure 为 true。

检查主讲及备答引文前后的否定、时段、亚组和初步结论。对可定位的截断引文恢复原句，再重新核对排练时长。

主讲与备答选句前按材料分别识别独立的 References、参考文献等书目标题，过滤其后的文献条目，到附录或补充材料标题后恢复。查 outline.json 的 excluded_reference_blocks 核对排除范围。若书目和正文混排、标题未独立成段，须人工回到原页核实。引用前人研究时使用正文实际讨论该研究的段落。答问时先查讲者备注里的“答问依据”和引文定位，展开未入选的材料可查 qa_backup。探索性结果不得替代主要终点。

## 讲稿与答问复核

外审自动编排把主结果放在前面，再说明研究问题、比较条件、适用范围和结论。依据相同来源的已选页面，首屏可附研究问题，末页讲稿可回指适用范围。检查 opening_context 和 scope_reference，确认同一文档没有混入另一项研究。conclusion 表示作者对证据的解读，未证实优效不能据此认定等效。

手写逐页计划保留讲稿与预计问题，仍记录原文定位和用时。请检查自填讲稿中的判断是否有据，逐页答问卡将讲稿用于提示，证据字段只核验原文。

从 `outline.md` 的逐页答问卡核实原句和出处，在幻灯片备注中查看讲述提示。若任务明确要求对比主要结果与探索性分析，请逐页标清作用范围。若只要求主讲主要结果，补充分析可放入备答。讲稿估算不包含现场讨论，不能当作实测。输入逐页排练记录后，再按主讲与问答时段核对超时页。

## 多份材料的汇报检查

把先导试点、正式研究、费用和部署测算分别列入 `case.json` 的 `materials`，保留来源标题。需要正面对比时，在任务中写明主讲要比较的两项研究及其指标。分别核对比较对象、测量时段、差异和区间。不要根据试点金额推算正式支出。预算、已支付金额、实施周期和人员工时应分开解释。

管理决策的对比或预算加部署任务、专业组会要求的下一步计划，可查 `outline.json` 中的 `brief_coverage.locators` 和 `unresolved`。缺金额或时间时先核对原文。组会请检查方法是否已经执行，进度、下一步与未完成事项是否分别表述。遇到同名研究、材料没有明确标识、听众要求冲突或页数过少时，先人工核对归属，再用逐页计划补充取舍。自动匹配只识别部分常用表述。

## 模板中的证据与不确定性

- 在 `constraints.layouts` 按页写原版式名称，末项可复用。自写页面可用 `template_layout` 指定单页版式。若没有指定名称，按正文和插图需要选择。优先填充标题、正文、图片及通用内容占位符，继承主题和版式。只有示例页已启用的同版式页脚才随页复用。未指定模板时用内置版式。
- 在 `template_report.json` 查看 `requested_layout_used`、`required_placeholders_inherited`、`filled`、`paragraphs`、`release_issues`。查对正文实际字号、槽位索引、图片边界和最终 PDF。疑似字体替换、缺槽或版式缺失需要人工复核。
- 模板页的精确文件与字符定位在备注和 `slide_evidence.json`。若同一来源在所选主讲页中仅有一条能核实的总体样本或适用范围限制，主要结果页可并列该原句，查看 `scope_evidence`。遇到不同研究、亚组、来源歧义或超长条件，需人工确认归属。
- 明确报告单一差值、单位和完整跨零置信区间时，程序按原文的上下限判断区间是否跨零。在有足够空间的宽正文槽中可添加原生 XY 图，菱形是估计值，横线为报告区间，零线表示差值为零。不会据此推断等效、效应方向或另算显著性。比值、多区间混用、缺单位或重叠风险较高时不画。用 `constraints.interval_chart=false` 关闭补图。
- 单一主结果可以写成 `difference=−1.20 points (95% confidence interval: [−4.70 points, +2.30 points])` 或 `差值为−0.91毫米（95%置信区间：[−2.77毫米，+0.95毫米]）`。核对负号、小数末尾的零和单位。点估计必须带单位，区间两端共用同一单位或各自标明相同单位。遇到多条读数、不同单位、相对指标、括号不完整等情况时保留原句，勿根据相邻数字补图。
- 在 `interval_reading` 查原文中的值、字符范围和定位。在 `template_report.slides[].interval_chart` 核对每个 `marks` 的原值、工作簿地址、缓存及 PDF 中可见标签。图表可在 PowerPoint 中编辑。数据标签保留原文精度，修改数据后请同步校核标签和标题或重新生成。

## 离线试讲与备答

打开 `presenter.html`。页面缩略图、主张、出处、适用范围和讲者备注均在本地，离开网络也可使用。需要 JavaScript 才可计时、查找和切页。点击“开始排练”从第 1 页计时，逐页点击“下一页”。查备答会暂停主讲，返回后手工继续，最后一页点“结束并记录”。仅记录手动切页所花的时间，不能评价讲述好坏。浏览器刷新前将输出框内的 `rehearsal_seconds` 和 `rehearsal_sha256` 合并到原 `constraints` 并重跑。完整记录必须与主张及顺序一致。该入口只测主讲，压缩稿复测按上文的单独流程。打印时主讲和备答分区呈现，答复仅引用可按原字符范围复查的原文。

## 交付前复查

完整生成后运行 `python3 /skills/weekly-skill/src/check_example.py --verify-delivery /app/output /input/case.json`，路径随实际目录调整。重点检查提问、证据定位及讲解总时长。对照原材料处理 issues，无法解决时保留限制。uncertainty 是待核记录数，逐项阅读 result.json。局部修订和分阶段任务若缺少标准报告，按实际工单核验，不能据此宣称全面通过。

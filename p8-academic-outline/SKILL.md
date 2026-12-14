---
name: p8-academic-outline
description: 在需要按听众、演讲时长和页数预算安排学术汇报时使用。输出含逐页主张、证据、讲解目的、预计问题和独立备答区的提纲。
---

# 学术汇报内容组织

**仓库目录** [`p8-academic-outline/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p8-academic-outline)

**入口文件** [`p8-academic-outline/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p8-academic-outline/SKILL.md)

从 `case.constraints` 读取 `audience`、`duration_min` 和 `slide_count`。按听众的决定或技术问题选择主线。主报告的每一页用一句主张、一条逐字引文、讲解目的和预计问题说明为什么值得占用时间。备答内容单列，主讲分钟数仅分配给正文。

可直接运行默认规则，也可用 `--cim plan.json` 指定主线顺序。输入 `slides` 数组的条目包含 `claim`、`evidence.quote`，可附 `why`、`question`、`bullets` 和补充 `notes`。在 `qa_backup` 中提供 `question`、`claim` 和 `evidence.quote`。默认规则从材料中选取不同论证角色，给专业听众的测量方法或一般听众的主要结果分配更多时间。

核对 `outline.json` 的 `slides` 分钟数之和、`qa_backup` 的证据，以及 PPTX 中每页的讲者备注。证据不足以覆盖页数时查看 `selfcheck.json` 的结构检查。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

[示例与复现步骤](examples/README.md) · [实测指标](docs/ab.md)

在 `outline.json` 中可核验主讲页的分钟数和备答的原文位置。遇到既往文献、主要结局和探索性结果并列时，逐项核对人群、比较对象和置信区间。规则按关键词粗分角色，有歧义时用 `--cim` 明确取舍。

提供 `constraints.template` 时保留母版和画布，移除样页，使用空白版式。`template_report.json` 逐页记录可编辑正文、备注定位和 PDF 文本检查。矢量预览不模拟母版背景。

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

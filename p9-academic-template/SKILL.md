---
name: p9-academic-template
description: 在学术汇报必须适配已有 PPTX 母版或单位模板时使用。沿用模板尺寸、主题字体与命名版式，填写真实占位符，并记录缺失和回退。
---

# 学术幻灯片模板适配

**仓库目录** [`p9-academic-template/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p9-academic-template)

**入口文件** [`p9-academic-template/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p9-academic-template/SKILL.md)

输入目录可直接放论文、一份 PPTX 或 POTX 及 `task.md`。例如“按所给模板做四页汇报，第一页封面，依次讲方法、结果、局限。”自动模式优先以材料首个标题作为封面，缺少标题时使用首句。正文从原句选取并按任务中的章节顺序匹配，需复核章节分类。多份模板请在 `case.constraints.template` 指定文件。要精确控制版式，用 `layouts` 按页列出名称，包含封面。示例页供读取母版和已启用的页脚字段，输出按正文内容建页。

默认从材料抽取主张。要指定讲稿、图表引文和各页版式，传入 `--cim slides.json`，其 `slides` 数组包含 `claim`、`evidence.quote`、`notes` 和 `minutes`，可附 `bullets` 与 `layout`。在 `template_report.json` 对照 `requested_layout` 与 `layout`，查看实际主题、已填充占位符的索引，以及跳过原因。标题或正文缺少兼容占位符时，脚本创建主题文本框并登记 `fallbacks`。

回读 PPTX 的实际页数、页面大小及占位符文字。标题和正文从版式继承位置与样式；多栏正文按阅读顺序填入独立内容区。可定位的原文配图优先填入图片占位符。逐页检查 `filled[].idx`、`bounds_pt` 及缺失版式的回退原因。用 PowerPoint 检查包含母版图形、背景和复杂内容的最终外观。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

[示例与复现步骤](examples/README.md) · [实测指标](docs/ab.md)

保存后对照 `template_report.json` 与实际占位符可核验版式使用情况。

科研图片按原比例居中放入模板图片位，完整保留边缘的轴标、图例和标记。报告中 `slot_bounds_pt` 是原版式图片位，`bounds_pt` 是成稿中实际显示的图片边界。

核对 `template_report.slides[].title` 与 PPTX 标题，`claim` 记录页级主张。自动生成的章节标题标为 `section_heading`，原句在正文中。手工指定的标题若缺乏引文支持，报告会登记原标题，以原句填充并返回 `partial`。原生渲染引擎记录在 `export_checks.pdf.renderer`，PNG 从该 PDF 逐页生成。引擎不可用时返回带说明的简化预览。
摘取短标题时保留完整分句及其否定词和数字，避免分句片段改变实验结论。

## 失败处理

| 状态与原因 | 处理 |
|---|---|
| `partial` · `missing_input:template` | 当前输出使用内置母版。提供模板，并核对 `constraints.template`。 |
| `failed` · `no_readable_material` | 输入目录缺少可引用的正文或数据行。检查文件内容及文字层。 |

## 将一份原稿换到另一套模板

有起始 PPTX 时先确认文件角色。在 `case.json` 使用如下约束，然后运行上面的命令。此模式不传 `--cim`，传入手写模型将优先按模型生成。原稿与模板分开保存，文件名不清楚时显式指定两者。

```json
{"constraints":{"source_deck":"原稿.pptx","template":"学院.pptx","layouts":["院级封面","学术正文","数据图解","学术正文"],"slide_count":4,"duration_min":6}}
```

先读取原页标题、普通正文框、讲稿和每页一张无裁剪、无旋转的内嵌图片，再在模板中按原序建页。标题与正文继承目标占位符，备注追加定位和讲解提示。未指定布局时按槽位选择。版式只有标题坐标但缺少尺寸时，标题采用左上对齐并关闭换行，报告记录回退。完整原图按比例装入图片位。原稿页数与指定页数冲突时保留原页并提示复核。

检查 `template_report.migration.pages` 的原页 ID、原稿定位、原图摘要、逐段 `material_matches` 和成稿回读 `saved_checks`。原稿引文只证明转录内容。另有论文时逐段查原文，找不到原句的正文登记警告；没有独立材料时无法确认研究结论。查看 `warnings` 并复核包含多个图片、裁剪图、外链图表、带链接表格、组合对象或动画的页面，这些对象不做完整迁移。富文本样式、超链接、母版装饰与原稿脚注不保证迁移。复杂页面请单独规划，必要时附上核验过的逐页模型。

原生渲染后，检查 `export_checks.pdf.native_text_audit[].missing` 定位疑似裁切或缺字的静态段落。包含动态字段的段落需手动复核。对照 PDF 与可编辑稿逐页检查标点孤行、图例、遮挡、留白和字体，文本匹配不代表排版无误。

## 逐页来源与换行

套版时原稿标题与正文合并为一条完整原页引文。原标题与同页标题框完全一致、整页引文回查通过时，保留原题及标点。一个正文框中的多段文字分别核对，`material_matches` 中的 `frame` 是正文框顺序，`paragraph` 是框内段号，均从 1 起算。没有正文时核对标题。追加讲稿只从正文选取同单位的两项读数，跳过常见图表号、页码。仍需核对读数是否具有可比性。

检查 `slide_evidence.json` 中每页的 `objects`。按原稿形状核对 `original`，按逐字引文核对 `source_span` 与独立材料 `paper`。在 `quantities` 中，`start/end` 指成稿段落中的范围，`char_start/char_end` 指来源块中的范围，从 0 起算、右端不含。图像的 `same_bytes` 只比较内嵌媒体，不验证图中实验值。多个相同文本框可能只有候选原始 ID。

中文正文刚好差一个标点时，利用版式或母版字号估算行宽，在原占位符内调整右内边距；尾部短数字和单位可能作为第二行整体展示。查看每页 `adjustments` 与原生 PDF 报告中的 `orphan_punctuation`。这一规则不覆盖全部语言和字体。


## 表格和图表并列迁移

原稿使用标题框，另放原生表格及带单个内嵌 XLSX 的原生图表。例如将两个对象放在同页左右两侧，在 constraints.layouts 为该页指定带两个通用内容占位符的版式。迁移按左边距排序，逐栏填充。正文额外占用内容槽。原表格保留单元格和样式，按栏宽同比分配列宽。图表重建内嵌工作簿关系，使用目标主题，未设置的空图例默认置底。

检查 template_report.slides[].filled 的原始与成稿 ID、占位符索引、边界。migration.pages[].saved_checks 核对原表文字、成稿图表 XML 与工作簿摘要。缺槽、表高超限、额外外部关系等会提示复核；先换用足够栏位的版式再重跑。还需手动检查 PDF 中的字号、表格换行、坐标与数据标签。仅核实迁移一致性，不能证明实验值本身正确。

原稿若用整段文字形状设置“单击跳转到指定幻灯片”，脚本在成稿页全部生成后按唯一全文恢复跳转，重新打开成稿检查目的页。请查看 template_report.slides[].navigation 的 checked 与目标页。多段合并、重复文本或局部文字上的链接可能无法恢复，须查阅迁移警告并手动核对。

### 成稿核查

查看 `template_report` 中逐页的 `requested_layout_used`、`required_placeholders_inherited` 和 `release_issues`。缺少指定版式或必需槽位时保留回退稿并标为部分完成。原生 PDF 检查重叠、页外文字和孤行标点。`font_check` 列出主题拉丁字体、Windows 字体注册表匹配和 PDF 页面实际字体。两处都未发现请求字体时报告可能的替代。

包含汉字且没有假名或韩文音节的段落默认使用简体中文语言标记，字体继续由模板控制。可在 `filled[].hans` 查看主题或版式中的东亚字体。原生导出后按占位符和段号核对 PDF 中的汉字，`font_check` 列出请求字体与实际字体。若出现 `font_substitution` 或 `font_unconfirmed`，请按页查看字体替换或未能定位的段落。PDF 字体别名、文字转曲、跨框换行可能影响判断。繁体中文、日文、韩文及其他混排请另行确认语言、标点和特殊符号。

导出后核对相同段落实际出现次数。两处重复标题只读回一次时，检查是否有文字框被裁切或隐藏。

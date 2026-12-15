---
name: p9-academic-template
description: 在学术汇报必须适配已有 PPTX 母版或单位模板时使用。沿用模板尺寸、主题字体与命名版式，填写真实占位符，并记录缺失和回退。
---

# 学术幻灯片模板适配

**仓库目录** [`p9-academic-template/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p9-academic-template)

**入口文件** [`p9-academic-template/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p9-academic-template/SKILL.md)

选择源演示文稿和目标母版时，按输入目录解析带 ./ 或 .\ 前缀的路径。文件名含空格时用引号包住整个路径。先核对实际选中的相对路径，再从导出的 PPTX、PDF 各抽查一页，与指定文件比较页面尺寸和内容。

将 constraints.source_deck 与 constraints.template 分别对应到工单中的原稿与目标母版。迁移后核对版式名、页序、备注、链接目标和嵌入数据，另查 PDF 跳转。 同名文件请给出相对路径。指定文件缺失或工单与配置冲突时，先补齐或更正，禁止用其他文件替代。

先读实际工单、材料和输出要求。按下文选择入口，先生成再复核。示例目录仅用于本地测试。

迁移含图片的原稿时，核对原图字节、裁切、旋转与水平和垂直翻转。即使图片文件完全相同，仍须在实际导出的 PPTX 和 PDF 中对照方向、版式和原页备注。

## 最短执行路径

先分清原稿 `constraints.source_deck` 与模板 `constraints.template`。套版时按页填写 `constraints.layouts`，优先选择有足量图片位或通用内容位的版式。直接迁移时请勿传入 `--cim`。逐页核对 `template_report.json` 的图片、科学符号上下标、链接及母版占位符。原生图表和表格按类型匹配专用占位符，通用栏位也可承载数据。用 `data_caption` 检查与数据共用栏位的短说明，用 `migration.pages[].saved_checks` 查原图表和表格是否实际写入。图形不得因换模板擅自改值或更新图例。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --work /app/work --out /app/output
```

先查 `result.json`、`selfcheck.json`，再逐页检查 `deck.pptx` 和 `deck.pdf`。若当前工单需要手写模型，将模型留在工作目录，按下文要求传入。不要将示例数据加入正式案件。

## 先核对实际任务

先读真实母版与命名版式，逐页对照标题、正文、图表占位符和机构标志。比对模板字体与 PDF 的实际字体，报告替代或回退，不能为美化而更换指定母版。原稿与材料核对时读完整句，避免把带有模拟或预测限定的句子截成无条件结论。

先检查原始 PPTX、论文和工单中的版式、总时间及页数约束。打开实际导出的 deck.pdf，对照 slide_evidence.json 和 result.json 的 qa.render_review 逐页检查。小字、疑似孤字、自动轴刻度属于人工复核提示。若模板要求保留原样，就在修改记录说明问题及页码，保留可编辑对象。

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

先读取原页标题、普通正文框、讲稿和逐页无裁剪、无旋转的内嵌图片，再在模板中按原序建页。标题与正文继承目标占位符，迁移原稿时按原页保留讲者备注文本，空备注不补写，定位和引文另存到证据文件。逐页核对模板报告中的原文哈希、notes 与 notes_no_extra_text。额外的备注页文本框需要人工复核，备注格式不保证完全相同。未指定布局时按槽位选择。版式只有标题坐标但缺少尺寸时，标题采用左上对齐并关闭换行，报告记录回退。完整原图按比例装入图片位。原稿页数与指定页数冲突时保留原页并提示复核。

检查 `template_report.migration.pages` 的原页 ID、原稿定位、原图摘要、逐段 `material_matches` 和成稿回读 `saved_checks`。原稿引文只证明转录内容。另有论文时逐段查原文，找不到原句的正文登记警告；没有独立材料时无法确认研究结论。查看 `warnings` 并复核包含裁剪图、外链图表、非网页链接表格、组合对象或动画的页面，这些对象不做完整迁移。富文本样式、超链接、母版装饰和含动态域的原稿脚注需另行检查。复杂页面请单独规划，必要时附上核验过的逐页模型。

原生渲染后，检查 `export_checks.pdf.native_text_audit[].missing` 定位疑似裁切或缺字的静态段落。包含动态字段的段落需手动复核。对照 PDF 与可编辑稿逐页检查标点孤行、图例、遮挡、留白和字体，文本匹配不代表排版无误。

## 逐页来源与换行

套版时原稿标题与正文合并为一条完整原页引文。原标题与同页标题框完全一致、整页引文回查通过时，保留原题及标点。一个正文框中的多段文字分别核对，`material_matches` 中的 `frame` 是正文框顺序，`paragraph` 是框内段号，均从 1 起算。没有正文时核对标题。追加讲稿只从正文选取同单位的两项读数，跳过常见图表号、页码。仍需核对读数是否具有可比性。

检查 `slide_evidence.json` 中每页的 `objects`。按原稿形状核对 `original`，按逐字引文核对 `source_span` 与独立材料 `paper`。在 `quantities` 中，`start/end` 指成稿段落中的范围，`char_start/char_end` 指来源块中的范围，从 0 起算、右端不含。图像的 `same_bytes` 只比较内嵌媒体，不验证图中实验值。多个相同文本框可能只有候选原始 ID。

中文正文刚好差一个标点时，利用版式或母版字号估算行宽，在原占位符内调整右内边距；尾部短数字和单位可能作为第二行整体展示。查看每页 `adjustments` 与原生 PDF 报告中的 `orphan_punctuation`。这一规则不覆盖全部语言和字体。


## 表格和图表并列迁移

原稿使用标题框，另放原生表格及带单个内嵌 XLSX 的原生图表。例如将两个对象放在同页左右两侧，在 constraints.layouts 为该页指定带两个通用内容占位符的版式。优先匹配目标版式的图表位和表格位，通用栏位按原稿从左到右填充。正文有独立栏位时仍填入原生占位符。原表格保留单元格和样式，按栏宽同比分配列宽。图表重建内嵌工作簿关系，使用目标主题，未设置的空图例默认置底。

只有数据栏位时，可在同一排顶边和高度一致的栏内留出一条可编辑文字区。普通短说明在上，带“来源”“数据来源”“注”“Source”或“Note”等明确前缀及冒号的来源说明在下。原稿页脚占位符只读取有上述标记且不含动态域的文字，目标模板的机构页脚单独保留。在 `adjustments` 查内容区调整前后的边界，在 `data_caption` 查实际文本框和原生 PDF 文字位置的 `pdf_checked`。说明过长、表格过高或位置不兼容时，请检查回退记录和原生对象数量，改用留有独立正文栏的版式。

检查 template_report.slides[].filled 的原始与成稿 ID、占位符索引、边界。migration.pages[].saved_checks 核对原表文字、成稿图表 XML 与工作簿摘要。缺槽、表高超限、额外外部关系等会提示复核；先换用足够栏位的版式再重跑。还需手动检查 PDF 中的字号、表格换行、坐标与数据标签。仅核实迁移一致性，不能证明实验值本身正确。

原稿若用整段文字形状设置“单击跳转到指定幻灯片”，脚本在成稿页全部生成后按唯一全文恢复跳转，重新打开成稿检查目的页。请查看 template_report.slides[].navigation 的 checked 与目标页。多段合并、重复文本或局部文字上的链接可能无法恢复，须查阅迁移警告并手动核对。

### 成稿核查

查看 `template_report` 中逐页的 `requested_layout_used`、`required_placeholders_inherited` 和 `release_issues`。缺少指定版式或必需槽位时保留回退稿并标为部分完成。原生 PDF 检查重叠、页外文字和孤行标点。`font_check` 列出主题拉丁字体、Windows 字体注册表匹配和 PDF 页面实际字体。两处都未发现请求字体时报告可能的替代。

包含汉字且没有假名或韩文音节的段落默认使用简体中文语言标记，字体继续由模板控制。可在 `filled[].hans` 查看主题或版式中的东亚字体。原生导出后按占位符和段号核对 PDF 中的汉字，`font_check` 列出请求字体与实际字体。若出现 `font_substitution` 或 `font_unconfirmed`，请按页查看字体替换或未能定位的段落。PDF 字体别名、文字转曲、跨框换行可能影响判断。繁体中文、日文、韩文及其他混排请另行确认语言、标点和特殊符号。

导出后核对相同段落实际出现次数。两处重复标题只读回一次时，检查是否有文字框被裁切或隐藏。

## 多图与科学符号

多图按原页左边距、上边距和原形状 ID 排序，依次放入图片或通用内容占位符，居中等比保留原图、名称和可用替代文字。优先指定有充足图片位的版式。没有足够槽位时尝试在空余区域分配独立图片，记录回退并返回部分完成。检查 `migration.pages[].pictures`、`saved_checks`、`filled[].original_id`、`slide_evidence.json` 的 `same_bytes` 和 PDF 中的图例、边界。图像一致仅证明转录，不推断像素内的读数。复核多排或复杂图注与图片的对应关系。

对可唯一定位的普通标题与正文段落，保留原字符中的上下标偏移和局部粗斜体，字体、字号和主题颜色继续随目标版式。查看 `migration.pages[].scientific_runs` 的原段、字符偏移、`baseline` 和 `checked`。重复段落、手动换行、复杂域和公式对象需要另行核对。PDF 文字抽取会把上标和平字拼在一起，请放大预览确认基线。

## 交付前复查

完整生成后运行 `python3 /skills/weekly-skill/src/check_example.py --verify-delivery /app/output /input/case.json`，路径随实际目录调整。重点检查逐页实际版式、占位符与回退。对照原材料处理 issues，无法解决时保留限制。uncertainty 是待核记录数，逐项阅读 result.json。局部修订和分阶段任务若缺少标准报告，按实际工单核验，不能据此宣称全面通过。

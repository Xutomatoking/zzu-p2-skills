---
name: p7-academic-deck-edit
description: 在收到现有学术 PPTX 和逐页修改要求时使用。按原页标识缩短主张、替换指定的内嵌图片或图号、调整强调和页序，回读媒体摘要与原页记录。
---

# 学术幻灯片增量编辑

**仓库目录** [`p7-academic-deck-edit/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p7-academic-deck-edit)

**入口文件** [`p7-academic-deck-edit/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p7-academic-deck-edit/SKILL.md)

选择原稿时，按输入目录解析带 ./ 或 .\ 前缀的路径。文件名含空格时用引号包住整个路径。先核对实际选中的相对路径，再从导出的 PPTX、PDF 各抽查一页，与指定文件比较页面尺寸和内容。移页后按原始页 ID 逐页核对受保护的讲者备注。

先按工单中的原稿相对路径定位 constraints.source_deck。重排时以原始页 ID 对照修改清单，检查跨页跳转、原备注和嵌入工作簿。 同名文件请给出相对路径。指定文件缺失或工单与配置冲突时，先补齐或更正，禁止用其他文件替代。

先读实际工单、材料和输出要求。按下文选择入口，先生成再复核。示例目录仅用于本地测试。

工单明确要求保留全部讲者备注时，可在 constraints 中设 preserve_notes 为 true。仅保护部分页时，写明“禁止修改原第2页讲者备注”等原稿页码。移页仍可更新正文导航，受保护备注中的原页码保留。请查看 edit_log.json 各页的 notes_protected 和 protected_notes_sha256。与保护范围冲突的备注修改会登记为 protected_speaker_notes，其他有效操作仍可交付。

重排后需要保护特定备注或指定例外时，在结构化 edits 中给出完整的 reorder 顺序，并在工单逐页标明“原第”或“新第”。例如“除原第2页和新第2页外，各页备注逐字保留。”新页码按最后一次重排定位，未标明的页码沿用原稿顺序。例外只限定保护范围，具体追加或替换仍需另列操作。连续页码含首尾，按升序写，例如“禁止修改新第2至4页的讲者备注。”或“Keep all speaker notes unchanged except those on original slides 2 through 4.”。同一区间的起止页须属于同一顺序。英文用 original slides 指原页，new slides 指重排后页。

新增或替换整页备注时，写明阿拉伯页码并使用成对引号。可写“第3页备注追加「请对照附表」，别动正文。”调序后需明确原页或新页，例如“第4页移到第1页，原第2页备注改为「见新第1页」。”写入会替换整段备注，追加会保留原文。结构化 write_notes 需给出 slide_id、target 为 notes、mode 为 append 或 replace、原文 before 和新文本 replacement。回读 edit_log.json 的 operations 与原页 ID。

## 最短执行路径

先区分页面正文与讲者备注。收到原 PPTX 和普通文字工单时可直接运行。中英文页码都指原稿，完整内容放在成对引号内。例如“第2页备注中，将「观察期共计四周」缩短为「观察期四周」。”英文可写 On slide 2, shorten "The mean was 12 mm." to "Mean 12 mm." 或 Slide 2 speaker notes: bold "Scope". 每条明确写出页码。只需局部修改时，可另起一句“不要改动其他页面。”核对 edit_log.json 的原页、修改位置、未触及页面和拒绝记录。含否定操作、条件、排除范围或无法唯一定位时，核实后改用下文的结构化工单。

中文页码可写一至九十九，较长页码请直接写阿拉伯数字。比如“第十二页将「本研究共纳入40人。」精简为「纳入40人。」”。仅编辑备注时，可写“仅在讲稿中，第十一页将「复测共计三次。」压缩为「复测三次。」”。不同页和区域分行写，避免让一条前置备注限定同时管辖多个操作。回读时同时检查原页 ID、正文和备注。

压缩不能把“未证实有效”改成“证实无效”，也不能把“非显著”改成“显著”。`evidence_polarity_changed` 提示核对否定词修饰的证据或结论，`conclusion_*` 提示核对显著性、等效性、非劣效性或优效性表述。检查原句中的生存率与死亡率是否各自保留数值。规则只覆盖常见明确表述，长段落内的指代和隐含否定仍需人工核对。

逐项精简前，先核对数字描述的是均值还是中位数、SD 还是 SE、置信区间还是预测区间，以及主要或次要结局、是否经校正。保留原文精度、每个组别归属和各子句的否定词。写入前若发现同一数值更换统计含义，原段不动并写入 edit_log.rejected。遇到 statistic_ 开头的原因，重新核对原表、脚注或图例，保留原有统计名称再精简。缩写歧义、未标明的误差类型、指代及复杂并列仍需逐句判断。

先按原始页 ID 和授权范围列工单。普通正文可用 `shorten`、`emphasis`，逐处指定 `shape` 和从 1 开始的 `paragraph`。只修改原备注时附 `target: notes`。修订原生图数据用 `chart_point`，仅当用户明确要求正值柱图从零起轴时使用 `bar_axis` 或附带 `axis`。检查 `edit_log.json` 的 `text_changes`、`axis_changes`、`slides`、`rejected`。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --work /app/work --out /app/output
```

先查 `result.json`、`selfcheck.json`，再逐页检查 `deck.pptx` 和 `deck.pdf`。若当前工单需要手写模型，将模型留在工作目录，按下文要求传入。不要将示例数据加入正式案件。

## 先核对实际任务

先锁定指定修改范围，再逐页比较原稿、输出、未改对象与备注。柱图若为自动刻度，检查渲染图的首个刻度和原工作簿。只记录潜在误读，未经授权不改坐标轴。逐句检查精简前后能否区分估算值与实测值、初步结论与正式结论。

先检查原始 PPTX、论文和工单中的版式、总时间及页数约束。打开实际导出的 deck.pdf，对照 slide_evidence.json 和 result.json 的 qa.render_review 逐页检查。小字、疑似孤字、自动轴刻度属于人工复核提示。若模板要求保留原样，就在修改记录说明问题及页码，保留可编辑对象。

输入目录可只放一份 PPTX 和 `task.md`，例如“把第2页的‘实验样本共120人’缩短为‘120人’，加粗第3页的‘86%’。”使用原页码和引号内的完整匹配文字。多份原稿请在 `case.json` 的 `constraints.source_deck` 中指定文件。没有独立论文时，引文只证明原稿内容，不能证明原始研究结果。

自动解析支持按页缩写、加粗。遇到复杂任务，先读工作目录的 `original_pages.json`，按原页 ID、形状名及表格坐标填写编辑工单。即使页面移动，后续指令仍按同一 ID 定位。缩写会比对所在段落的阿拉伯数字、常见单位与否定词，冲突时保留该处原文，返回 `partial` 并登记 `edit_log.rejected`。这项检查不验证全部语义，仍需核对主语和比较方向。

在 `case.edits` 或传给 `--cim` 的 JSON 的 `edits` 数组中按顺序写操作。缩短标题用 `shorten`，更换图号用 `replace_figure`，两者均提供原 `text`、`replacement` 和 `slide_id`。局部加粗用 `emphasis` 和原文字。若文字在多处出现，增加 `shape` 指定形状名称。整组调序用 `reorder` 和包含全部原页 ID 的 `order`。示例见 [编辑工单](examples/case.json)。

要更新图片本身，请在 `replace_figure` 中提供输入目录内的 `image` 相对路径，用 `picture_shape` 或 `picture_id` 唯一定位原图。下例只换图，也可同时填写原图号 `text` 和新图号 `replacement` 来更新正文。默认清除旧裁剪，按新图像素比例在原图框内居中完整显示，保留层级。仅在用户明确要求保留旧裁剪时添加布尔字段 preserve_crop_confirmed=true，此时必须人工确认轴、数值和图例没有被裁掉；同页或其他页复用同一旧图的对象保留原媒体。外链图及含备用图层的对象会报告定位冲突。

组合图形里的文字按子形状名称定位。编辑原生表格时，`shape` 填表格名称；同一表格内有相同文字时，加上 `"cell":[行号,列号]`，从 1 起算。合并单元格使用左上角坐标。

```json
{"op":"replace_figure","slide_id":257,"picture_shape":"Result trace","image":"revised.png"}
```

为每页在 `case.slide_evidence` 中用字符串页 ID 映射到支持修改后主张的 `quote`，可附 `locator` 和 `figure`。缺省时脚本尝试匹配原页标题或正文。把输出写到独立目录。回读 `edit_log.json` 的 `slides` 核对页序，在 `picture_replacements` 核对图片形状 ID、新旧关系 ID 和媒体 SHA-256。逐页哈希覆盖页与备注 XML、页面直接关系的 ID 和类型、外链目标和内嵌图字节。默认保留原排版，明确需要重新布局简单双文本页时可设 `constraints.reflow=true`。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

[示例与复现步骤](examples/README.md) · [实测指标](docs/ab.md)

`edit_log.json` 的页标识与修改前后哈希可核验未指定页面是否保留。

核对输出 PDF 的 `export_checks.pdf.fidelity`。原生办公软件完成转换时为 `native`，PNG 从同一 PDF 逐页生成。缺少可用渲染器时为 `limited_preview`，结果标记为 `partial`。

## 失败处理

| 状态与原因 | 处理 |
|---|---|
| `partial` · `missing_input:starting_deck` | 当前输出为基础幻灯片。提供原稿，并核对 `constraints.source_deck`。 |
| `failed` · `no_readable_material` | 输入目录缺少可引用的正文或数据行。检查文件内容及文字层。 |

## 混合调序与原稿核对

可直接写“把第4页移到第2页之前，交换第1页和第3页，加粗第2页的‘观察期’”。英文支持 “Move slide 4 before slide 2” 和 “Swap slides 1 and 3”。所有页码都指原始顺序，移动按出现顺序执行。只写“移动到第2页”可能有歧义，请明确写前或后。复杂、否定或省略对象的工单按结构化操作处理。请逐条对照原要求与 `edit_log.operations`，自动语法不能识别全部指令。

缩写还核对常见升降词、大小关系与不等号。例如把“海面温度由17°C升至21°C”缩成“17°C降至21°C”会留下 `comparison_direction_changed`，全部指令被拒时完整保留原稿字节。原生 PDF 逐段对照静态文本，核对 `export_checks.pdf.native_text_audit[].missing`。含动态字段段落跳过，需要另看页码和日期。文字抽取不能证明遮挡、颜色和间距均合格。


## 数字、表格与图表回读

逐页打开 `slide_evidence.json`。没有手写引文时，短标题下优先选择含数据或完整句子的正文作为主张。`objects` 逐段列出成稿形状 ID、表格坐标、`original` 原页及原形状、`source_span` 原稿文字定位和 `paper` 独立材料中能逐字核对的片段。存在论文时原稿对象由 `original` 标识，原稿不冒充论文。每项 `quantities` 的 `start/end` 是成稿段内范围，`paper` 或 `source_span` 内的 `char_start/char_end` 是引文块范围，均从 0 起算、右端不含。单纯字符串命中不保证语义相同。缺少独立来源时仍需核对论文。

图片记录媒体摘要，换图另有 `replacement`。普通原生图表记录图表 XML 和嵌入工作簿摘要，`series[].points` 按原缓存索引对应类别和值。纯数字表格字段采用该行首列作为候选类别。只有类别和值出现在独立材料同一分句且数值唯一、命中唯一时，才将该片段附给该点。图表缓存、坐标轴单位与原始工作簿公式仍需核对，外部链接和多级分类不保证解析。缺失、歧义及未命中的对象不得当作已核实。

## 按独立记录修订分类图

在工作目录的 original_pages.json 查 charts、系列、类别和原值。把以下操作放入 case.json 的 edits 数组，另在 materials 列出的独立记录中提供“中游午间温度17.75°C。”这样的单值原句。以下为虚构示例。

```json
{"op":"chart_point","slide_id":256,"shape":"测温","series":"午间温度","category":"中游","before":17,"value":17.75,"table":{"shape":"温度表","cell":[3,3]}}
```

仅支持单张 Sheet1、纵向连续引用、共享字符串标签、无公式的内嵌 XLSX 分类图。改值前核对系列、类别、缓存及原单元格。可选 table 指向同页表格，行首必须等于类别，首行列名需唯一匹配系列前缀，旧值必须一致，且为单段数字。未指定的表格、其他正文和备注不会自动更新。请逐项检查重复引用、单位与语义。遇到无设置的空图例节点时将图例放到底部以防遮挡。用 edit_log.chart_updates 检查来源、单元格、工作簿摘要及图例调整，回读 PDF 标签。不同单位换算、公式、透视图及固定标签请另行处理。

调序时可在 reorder 操作中明确加上 `"update_references":true`。脚本按原始页号到最终页号一次更新正文、表格及演讲备注中的“见第5页”“回到第3页”“与第5页相比”等中文数字页码导航，记录在 edit_log.page_references。当前支持阿拉伯数字，依赖上下文判断。标有论文、文献、附录等来源的句子跳过。动态域、无提示词或指代含混的引用需人工复核。默认保留原页码。

缩写时检查比较双方是否互换、否定词是否移到另一句以及正负相关是否颠倒。拒绝时保留原文，检查编辑记录。

## 定位与拒绝记录

若没有手工提供该页引文，已接受的 chart_point 优先用包含类别、数值和单位的来源上下文，shorten 可用独立材料中唯一命中的缩写前原句。检查 slide_evidence.json 的 operation、slide_id 及字符范围。同页有多项操作时，页级只选一条代表证据，其他对象仍需逐项核对。存在独立材料时，同时改号换图也会在材料中核实完整新编号，图 20 无法证明图 2。

在 `edit_log.rejected` 查原始操作和原因。单项被拒后其他安全操作仍可执行。全部被拒时保留原稿文件的完整字节，并返回 `partial`。缩写会按顺序核对常见组名与数值，例如甲乙组、对照组、英文 Group A 和 Group B。若出现 `group_assignment_changed`，请回到原文核实每项观测属于哪组。组名缩写、少见地名和自由改写仍需人工复核。

更换图号需同时给出完整旧编号和新编号。Figure 1、Figure 10、Figure 1a 是三个不同的引用。只找到编号前缀时报告 `original_reference_not_found` 或 `replacement_reference_not_found`。用同一工单更换图片及编号时，若编号未核实，两项均不执行。

原生图表修订还核对类别边界。遇到 `category_not_standalone`，请确认来源是否把短名称嵌在较长类别中，例如“北站”和“西北站”。建议将每条更正独立成句，以明确的类别开头，紧接系列名称、准确数值和单位。含复杂分隔、简称或单位换算的记录需人工核对。图表点或表格的 `paper_issue` 标明未通过此项的候选引文。

## 保留格式、备注和柱图刻度

- `original_pages.json` 列出原稿文字、备注和图表。正文为默认目标。要缩写演讲备注第 2 段，可用 `{"op":"shorten","target":"notes","slide_id":256,"paragraph":2,"text":"本次共记录了 12 人","replacement":"共 12 人"}`。正文中的同名文字不会跟着变化。备注操作只处理已有文本。
- 精简跨格式句子时，对齐保留下来的字符，保留相应的局部链接、上下标和强调。编辑不能跨过动态字段或手动换行。目标不唯一时按段号或表格坐标缩小范围，查看 `edit_log.rejected`。在 `text_changes` 核对段落全文和修改前后字符范围，均从 0 起算、右端不含。需要保留原稿时不要启用重排版。
- 只在明确授权时使用 `{"op":"bar_axis","slide_id":256,"shape":"测温","before":"auto","minimum":0,"title":"晚间温度（°C）"}`。仅支持单值轴、数据非负、线性范围的普通原生条形图或柱图。显式旧下限时把 `before` 写成真实旧值。可省略标题，保留原标示。新增标题须为唯一系列名加括号单位，完整标题在独立材料中作为单独段落唯一出现，且图中没有旧轴标题。禁止从数值猜单位。
- 同时更新读数时，给 `chart_point` 增加 `"axis":{"before":"auto","minimum":0}`。轴要求不适用会保留此项原始数据与坐标轴。无轴指令时，默认保留原轴。核对 `axis_changes` 中的旧下限、目标、出处及 `checked`，再对照 PDF 的实际起始刻度和读数。图例、表头与精度按原工单保留。

## 交付前复查

完整生成后运行 `python3 /skills/weekly-skill/src/check_example.py --verify-delivery /app/output /input/case.json`，路径随实际目录调整。重点检查原页标识、顺序和非目标页摘要。对照原材料处理 issues，无法解决时保留限制。uncertainty 是待核记录数，逐项阅读 result.json。局部修订和分阶段任务若缺少标准报告，按实际工单核验，不能据此宣称全面通过。

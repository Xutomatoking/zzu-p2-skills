---
name: p5-graphical-abstract
description: 为图形摘要、graphical abstract 或研究亮点图绘制问题、方法、结果三幕或四幕图，核对读数、单位与范围，导出可编辑 SVG、PDF、PNG 和 TIFF。
---

# 三幕图形摘要

**仓库目录** [`p5-graphical-abstract/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p5-graphical-abstract)

**入口文件** [`p5-graphical-abstract/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p5-graphical-abstract/SKILL.md)

多组比较先按组对照原句。若结果卡显示待核，请在 result.json 的 qa.comparison_issues 中找到 source_conditions，按 locator、char_start 和 char_end 回读原句，核对 failed_pair 指出的比较次序。仅有一侧写明条件、句式不平行或条件分散在多段时，逐组补齐有出处的 conditions[].subject。保留原始读数，缺少依据时不要给出排名。

正文若把测量和条件分成两段，请分别引用读数所在段与条件所在段，并为每个条件填写 subject。纯文本或 Word 中，“该组”仅在相邻正文段无已识别分页或表格分隔、上一句能明确定位到该组读数时才可回指。先对照原句与定位，再看导出结果。Word 自动分页需人工复核。跨页、隔段、标题切换或前一句提到多组时，需找到明确写出所属组的证据，不得把指代不明的条件设为共同条件。

普通 SVG 文字修订中，若数字和单位分在不同 tspan，请给出完整标签的修改前后文本，或精确指定数字片段。只在能唯一定位单处变更时修订。按 edit_log.json 的 label_before、label_after 与 label_readback 检查符号、数字及单位，并与 PDF 核对。多段同时改变时回到源数据或原稿重建。

先读实际工单、材料和输出要求。按下文选择入口，先生成再复核。示例目录仅用于本地测试。

先按相对路径区分摘要原文和数据表，再核对摘要图里的每项结论、统计单位和引文。若同名表的步骤重复，先查明版本和各自用途，避免将重复材料当成独立结果。

## 先判断研究设计与比较范围

若结果是“甲组 > 乙组 = 丙组”这类连续比较或“甲组比乙组高”，逐一核对相邻组的名称、时间、条件、测量方法和原值。排序符号不计入组名的六词上限。遇到相等读数但声称严格大小、错组或跨条件比较，检查 `qa.comparison_issues[].failed_pair` 的序位、左右组和原符号。未通过的结论不能当作事实绘制。对仍可直接比较的原始读数保留图示，原句与来源存入问题记录。

1. 新绘时先判定是并行比较、连续方法还是定性路线。已有 SVG 修订走下文的原图入口。若有分组读数，先用原表运行并保留首版。仅有论文正文时走下文的证据映射流程，不能将示例表替换成推测读数。
2. 表格也可用中文表头 `阶段,标签,前驱,读数,单位,分钟,条件,测量方法,适用范围`。阶段可填问题、方法、结果、结论。前驱用完整标签，以 `|` 分隔。适用范围只在结果行填写，测量方法只在方法行填写。保留限定词，原文没有独立结论时不增补推论。
3. 当各并行方法各有一个读数、至少一项明确共同条件或时间、记录的时间条件测法一致且版面足够时，两至四组在图顶集中列出共同条件，五至六组则在各组内保留测法、时间和条件。若版面不足，使用逐组卡片，优先保留测量记录。统一长度或功率单位，保留括号内原始精度与单位。非负可比读数使用零基线短条，温度或含负值的读数采用带左右端值的位置点。点间距表示差异，不用摄氏或华氏温标推断倍数。方法、条件、单位不一致或跨度过大时保留分组标签与原始读数，禁止自行补成同一尺度。
4. 在 `qa.reading_scale` 核对单位、上下限、各组原值和展示值、共同条件来源，以及从 SVG 实际读回的 `marks`。三组及以上无并列且版面足够时，结果框会将原句和由全组读数推得的排序分开列示。排序只表明记录值的次序，不证明统计显著性或因果关系。结果和独立结论分别核对。若有矛盾，查看 `qa.comparison_issues`，仅对被质疑的陈述提示复核。
5. 改变读数、条件或分组时，保留原件，在一份新输入副本中更新有依据的字段后重新运行。逐一核对原始值、轴端点、条长或点位、结果和范围。不得仅改 SVG 读数让标记保持旧比例。

在包根运行 `python -B examples/check_scale.py --out ../demo-scale`，使用尚未创建的输出路径。该教学例将同一设备的第二组读数从 750 mW 改到 1250 mW，实读 SVG 和 PDF 条长、原始数值及指定像素，并复测一条反向结论。

## 修订原件与运行入口

按工单尺寸回看实际 PNG。逐列对齐比较对象、读数与原单位，复核每项结论适用的条件。若读数冲突，分别保留出处并标注待核。

输入目录只读。原图修订优先于新建。若已有 `svg_revision`，按原工单运行。若只有 SVG 和文字勘误，把计划另存到工作目录，原图相对路径与引文文件均以输入根目录为准。使用实际文件名替换下例的 original.svg。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work --source-svg original.svg --revision-plan /app/work/plan.json
```

文字摘要需同时记录各组读数和时长。某组既有照度等读数又有 min 时，分钟作为时间条件参与核对。只比较分钟时保留为主读数。比较被阻断时检查各组的原句、时长和单位。已画出共轴条形的读数不能局部改字，需用勘误核对数据、结论和量程，再重建比较图并与原稿并列复核。

文字校订可引用可搜索的 PDF。例如证据项 `{"file":"inspection.pdf","page":2,"quote":"Probe T2 read 24.8 °C."}` 表示第二页的唯一引文。页码从 1 开始，原句须落在一个文本块内，空白按单空格处理。用 `edit_log.json` 里的文件哈希、页码、块序号和字符范围核对原件。扫描页或重复引文需补证。父文字只有一条独立的 `tspan` 链时可按父 ID 修改，多个片段需精确指向目标。

计划为 JSON 对象，`evidence` 引用文本时按证据键记录 file、line（从 1 起）与完整原句 quote。每条 `edits` 用唯一 id 或 data-el 选择图元，给出 field、before、after 与 evidence 键。文字用 #text。仅修改有依据的字段。检查 edit_log.json、改后 SVG 及真实 PDF。找不到唯一原件或来源时保留未决项，不能交一张新图冒充已修订。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

CSV、TSV 或 XLSX 使用 `act, label, predecessors` 三列。幕取 question、method、result。材料若另有明确结论，用可选的 conclusion 行接在唯一的 result 之后。两行中的比较必须分别满足同一组源数据与条件，scope 仅填于 result 行。前驱用已出现的标签标识，多个前驱用 `|` 分隔。每个标签最多六个英文词，整图最多八个实体且只有一个结果。若结果或结论给出两组的长度差、百分比变化或倍数，另允许一组经原始读数核验的数值和单位。相对变化按被比较的第二组作分母，分母必须为正值。功率读数按原始大小写区分 µW、mW、W、kW 与 MW，图上保留原单位。不得将能量单位 Wh 当成功率或将跨条件读数直接排在一起。先核对方向、时间与条件，再将两组读数和差值统一单位。差值不符时保留原始记录，图中提示复核。

1. 读取输入目录中的 `case.json`、`task.md` 及材料，核对输出契约。
2. 默认画布为 16∶9，服从工单实际尺寸，问题、方法和结果从左至右排列，同一幕内可以并列比较。按材料中的前驱记录连接方法分支与结果。
3. 对照 `provenance.json` 及 `elements.md` 检查逐字引文。逐项核对材料中的实体、分支和结论。把 PNG 的实际宽高与案例指定的像素尺寸比对。
4. 查阅 `selfcheck.md` 六项检查和 `result.json` 中的状态。遇到缺列、缺证据或模型约束问题，按 `uncertainty` 定位并核对原材料。

需要校订时，在同一输入和工作目录运行 `--stage prepare`，编辑 `work/cim.json` 后运行 `--stage build --cim work/cim.json`。保留引文、定位符、实体标识和本题所需字段。

输入仅含可读正文时，运行 `--stage prepare` 并阅读 `work/materials.json`。按原文拟定三幕，从原句截取标签，保留决定结论的限定词。每条边选取能支持比较或研究流程且含两端标签的引文。核对每个方法都从问题连到结果。将输入材料的定位符写入 `examples/prose/evidence-map.json` 所示的映射格式，通过 `src/map_abstract.py` 生成独立 CIM 后执行 `--stage build --cim`。完整命令见 README。原文未交代比较或结果时应保留缺项。

数值填写 `quantities[].value`、`unit` 和对应 `label`。该数值和单位需在对应标签所在分句中逐字连续出现，允许数值与单位之间有空白。每个数值图元都关联其引用。检查 `qa.prose_evidence.issues` 并结合正文复核否定、样本条件和推论范围。段落共现本身不能证明因果关系。

分支特有条件在 conditions 条目中加 subject，值为方法节点的完整标签。分别登记各组条件，即使两组条件文字相同也要核对原文归属。条件不同或只给一组时，先核对工单是否允许比较。短引文按原段落的完整分句检查。两个英文读数后出现平行的时间、地点或测量条件短语时，检查 qa.comparison_issues 中的 source_conditions，按位置核对原句。此检查只覆盖部分句式，不能替代逐组登记。将对两条分支共同生效的实验条件写为 `conditions[]`，用可重切的短语及段落定位符展示于主图。保留结果标签本身的限定条件，或另填 `result_scope`，从同一引文中标出结果和范围。两类文字都会进入图元溯源表。

比较句含多个分支时，为每个读数选取指明对应对象的分句，保留原始正负号和单位。仅与另一分支共现或归属有歧义的数值会记入自检并从主图隐藏。

导出文件包括可编辑 SVG、内嵌字体的 PDF、PNG 和 TIFF。示例操作见 [README](README.md)。

在 `qa.three_act` 中可核验每个问题、方法分支和结果的行引文。可选的 `minutes` 列保留各行原值；缺失时输出 `null` 并记入 `uncertainty`。

## 失败处理

| 状态与原因 | 处理 |
|---|---|
| `partial` · `missing_input:predecessors` | 补充原材料中的阶段及前驱记录。 |
| `failed` · `no_readable_material` | 输入目录缺少可引用的正文或数据行。检查文件内容及文字层。 |

XLSX 输入使用各工作表首个非空行作为表头。程序读取列名匹配的数据表，按工作表序号和实际行号定位每条引文。请在 case.json 的 materials 中列出工作簿。

## 两组读数与原图修订

表格可增加 reading 或 value、unit、condition、minutes。读数保留正负号、精度和单位，条件在对应卡片显示。两组方法的结论宜从完整分支名开始，如 “North plate stayed cooler”。脚本对 cooler、higher、lower、更低、更高等明确方向词，在同单位、同条件和同时间下检查数值顺序。发现矛盾或无法归属时，图上标出条件或时间错配、错组或读数矛盾，无法归类时提示 Comparison needs review，状态为 partial，qa.comparison_issues 保留分支行和原句。复杂统计推断、速率、不同量纲与其他比较措辞需要人工核对，不能由数字大小直接推断。

若工单已指定 SVG 修订，例如 case.json 含有 "svg_revision": {"source":"original.svg","plan":"plan.json"}，使用同一入口。计划示例为 {"evidence":{"r":{"file":"note.txt","line":1,"quote":"Revised reading 17.5 cm"}},"edits":[{"id":"reading","field":"#text","before":"8.0 cm","after":"17.5 cm","evidence":"r"}]}。证据文件位于计划所在目录，按 UTF-8 读取。源图的命名图层与画布须保留。对照 edit_log.json、provenance.json 和 PDF 预览核验修改位置及证据。修订时保留 SVG 和 PDF 画布。在 constraints.canvas_px 填入像素宽高，例如 [1200,675]，对 PNG 和 TIFF 使用相同的指定尺寸，打印分辨率另填 constraints.dpi。指定像素而未给出 DPI 时默认 300。目标比例与原图不符时仅保留原比例预览，状态 partial，详见 export_checks。未给出像素时沿用原图尺寸和导出分辨率。

新绘图也使用 constraints.canvas_px 与 dpi 确定物理画布。例：[1600,900] 在 300 dpi 对应 384 × 216 pt 的 PDF。若同时给出 canvas_mm，允许换算后每边最多差半个像素。尺寸冲突先修正工单，勿拉伸成图。

### 修订核验范围

新标签须逐字见于对应引文，未定问号使用 certainty 为 uncertain 的引文。核对数字的正负号、精度、单位和对应对象。verification 为 field_and_quote 的标记或颜色修改只核验字段和引文，方向及语义仍需看图确认。PDF 无法读回新文字时检查裁切和转曲。渲染优先使用 librsvg 或 CairoSVG，简单静态图可由 PyMuPDF 处理，包括绝对 M、L、H、V 直段的常用末端标记和单直线虚线。复杂 SVG 另需 Chromium 等完整渲染器。导出失败时保留 SVG 并标注 partial。

表格模式还支持 nm、µm、mm、cm、m 及对应中文单位之间的长度换算。保留原读数，比较时按十进制换算。四组及以上的混合长度单位表，空间足够时并列显示毫米等值与原读数，原始精度和行号保留。可核对单组明确的最大、最小结论，如 “A had the highest reading” 和“甲的伸长量最小”。若条件不同、遇到并列、否定或推测，查看 comparison_issues 并复核，勿据图自行推断排序。若结果行指定时间或条件，它必须与两组一致。可写 “Strip A longer than Strip B” 或“甲条比乙条更长”，显式对照名应与另一分支相同。错组记为 comparison_wrong_arm，条件不一致记为 comparison_context_mismatch。未记录共同条件时，数值顺序通过也需要另行确认可比性。

表格有四到六个方法分支时，同列共用 B Method 标题。复核导出图中的每个标签、每支箭头和分支汇合顺序。若额外条件或多行文本导致空间不足，应按用户允许的目标尺寸调整画布，保留所有原始分支。

直接修改 SVG 几何属性不予通过。数值或连接发生改变时，从原数据表和坐标尺度或连接模型重新生成，并核对关联标签。
在 method 之间用显式前驱表达先后顺序。独立结论可用 conclusion 连接在 result 后。多条不一致的原文读数保留在 comparison_issues 中供复核。

## 原图数值勘误的复核

勘误的引文应包括对象名、读数和单位。检查原图与修改记录中的元素路径、旧值和新值。对于数字开头的文本，原图已有 data-subject、data-series 或明确同行同列名称时，核对能识别的对象名与读数是否相符，成功绑定会在修改项留下 reading_owner。引文来自其他行列或读数被明确否定时应回到原始记录。没有绑定记录时请单独确认对象，尤其是合并单元格、多层变换、重复数值与有歧义的对照句。不要据此改动未指定元素。

## 交付前复查

完整生成后运行 `python3 /skills/weekly-skill/src/check_example.py --verify-delivery /app/output /input/case.json`，路径随实际目录调整。重点检查问题、方法、结果与比较冲突。对照原材料处理 issues，无法解决时保留限制。uncertainty 是待核记录数，逐项阅读 result.json。局部修订和分阶段任务若缺少标准报告，按实际工单核验，不能据此宣称全面通过。

---
name: p4-apparatus-route
description: 按实验记录、设备表或原 SVG 生成与修订实验装置图、技术路线图和连接图，核对同名设备、端口、分支、汇流、回流及信号，交付可编辑 SVG、PDF、PNG 和逐线证据。
---

# 实验装置与技术路线图

**仓库目录** [`p4-apparatus-route/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p4-apparatus-route)

**入口文件** [`p4-apparatus-route/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p4-apparatus-route/SKILL.md)

## 从接线记录到可复核的实图

接线表也可按“物料连接”“回流”“信号线”分别起一行标题，下面逐行列出“水箱[W1] → 循环泵[IN]”或“循环泵[O] 接至 恒温槽[P1]”。每次换类型必须另起分组。查看 `qa.step_sequence.links` 的 `evidence` 原行和 `flow_context` 分组标题。R 编号按记录出现次序重编，回流可能早于信号。支持“物料：水箱的出水口 W1 接至水泵的入口 IN。”及“流量计的信号输出端 CH1 接至记录仪的信号输入端 U1。”这类两端角色明确、口号完整的记录。一般的“接至”无法确定流类型，请核对原始记录。

先判断工单要求新绘、补充接线还是校订原 SVG。设备同名时保留唯一设备编号，用原记录中的端口号追踪每条线。收到可读材料后先运行下文的单命令流程，再逐项查看图、引文和未决项。

- 正文可直接写“物料：储罐[W] → 水泵[I]。物料：水泵[O] → 冷却器[C]。回流：冷却器[R] → 储罐[V]。信号：水泵[S] → 记录仪[T]。”用方括号注明一对端口时，每条连接单列。无端口的整链依旧可用。只列一端、重用同一接入口或回流无法沿物料路径闭合时，请查看原因并核实原件。设备表和正文并用时，已声明 device_id 的表须用编号引用。
- 连线之外的直接参数可单独成句，例如“水泵的流量为 3.50 L/min。”或“Meter pressure is 12.0 kPa.”。确认该名对应已有设备。多个数值冲突时查看 `qa.route_conflicts`。未覆盖的单位、多实体句与条件性陈述仍应人工核对。
- 前向分支按连接拓扑平行摆放。Record 或 ID 表明原表记录次序，Node 表明从接线推导的排布编号。它们均不表示并行分支存在先后。图例示出物料实心箭头与信号虚线开口箭头。端口清单按 SVG 箭头实际落点从上往下排，原始 R 编号不变。查看 `qa.wiring.ports` 的 `tip`、`baseline` 和 `socket`，再用 PDF 核对每个线号的源口、目标口与中途标牌。
- 修订原图时提供 `constraints.canvas_px`，可同时保持原 SVG/PDF 纸张大小并为 PNG、TIFF 选定同宽高比像素。仅给像素时打印密度默认 300 dpi。检查 `export_checks.raster_readback` 及 `png_readback`，显式最小分辨率相对原稿纸张复算。目标比例冲突时保留原比例预览，报告 partial。

## 修订原件与运行入口

逐线核对设备编号、端口、流向及线型。对照回流线与主线检查是否串接，信号线与物料线分别从起点追到终点，禁止靠同名标签猜设备。

输入目录只读。原图修订优先于新建。若已有 `svg_revision`，按原工单运行。若只有 SVG 和文字勘误，把计划另存到工作目录，原图相对路径与引文文件均以输入根目录为准。使用实际文件名替换下例的 original.svg。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work --source-svg original.svg --revision-plan /app/work/plan.json
```

计划为 JSON 对象，`evidence` 按证据键记录 file、line（从 1 起）与完整原句 quote。每条 `edits` 用唯一 id 或 data-el 选择图元，给出 field、before、after 与 evidence 键。文字用 #text。仅修改有依据的字段。检查 edit_log.json、改后 SVG 及真实 PDF。找不到唯一原件或来源时保留未决项，不能交一张新图冒充已修订。

先根据原件选路径。修图保留原 SVG 和未指定元素。新图先列出每条物料、信号、分流和回流的原句及起终点，再与实际图中箭头逐一核对。特别检查箭头记法之后的自然语言补充。出现遗漏时先补证据与连接，禁止把已有主线当作全部任务。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

先看工单是改原图还是从材料新建。已有 SVG 时先备份并按 `svg_revision` 的 `source` 和 `plan` 定位原图和修订计划，核查未改图层和原画布。缺少计划时在工作区复制输入，依据原件创建修订计划，保留原 case_id、输出契约和材料清单，以副本为 --input。见 [修订示例](README.md#原位修订示例)。新建时对照实际原件，逐条确认设备、连接方向与流的种类。

输入带表头的 CSV、TSV 或 XLSX，列为 `step,device,from_device,incoming_flow`，也可用 `步骤,设备,前驱设备,流类型`。每个独立入口的前驱和流类型同时留空。汇流两列按位置对应，例如 `流量计|旁通管` 对应 `物料|物料`。回流在起始设备的行中用 `return_to,return_flow` 或 `回流至,回流类型` 标明目标和类型，目标须是上游设备。离散设备、重复边和没有原始依据的反馈应退回核对。

设备参数可追加三列 parameter,value,unit 或 参数,数值,单位，例如 容积,250,mL。每行一个参数，三列一起填或一起留空。核对图内数值和 qa.step_sequence.parameters 的设备及来源行。参数范围、多个测量条件和端口规格需逐项人工核对，不得用步骤号代替测量值。

有端口号时在下游行加 from_port,to_port 或 上游端口,接入端口。按前驱顺序分别用 | 分隔，上游端口和接入端口数量应与前驱相同。框中 R 编号在两端相同，逐条核对 caption.md。并行入口用 ID 表示记录编号，不暗示时序。每条带端口的连线都有 R 编号，沿线对照两端的 OUT 与 IN。同一设备向同一目标提供多条线时，逐项重复前驱设备名，给出不同的端口对。回流所在行可补 return_from_port、return_to_port 或 回流出口、回流入口。两列要么同时省略，要么一一填写，每个输入端口只可接入一次。分线器或共享接口请明确画成独立节点。图示表达逻辑连接，不能推断实物尺寸和布置。缺参数时保留连线，标记 Parameter incomplete，向原记录追查。

文字材料允许逐句混合有类型的箭头和明确的原文方向，例如“物料：水箱 → 分配器；水从分配器分别流向计量腔与旁路。计量腔向记录仪发送信号。水从计量腔回流至水箱。”英文例为 Water flows from Tank to Meter. Meter sends a signal to Recorder. 用句号或分号分隔。显式回流可写“回流：计量腔 → 水箱”，必须回到可达上游。图中 Node 是排版编号。逐条对照原文与 qa.step_sequence.links 的 evidence、flow 和 feedback，尤其核查分支和记录信号。仅支持上述明确句式，不从设备邻近、推测、否定句推断流向。未覆盖的表述或设备参数须从原件逐项定位并核实，不能将未解析的段落当成完整结果。

设备表与补充记录并存时，把两份文件都列入 `case.json` 的 `materials`。补充记录可用上述句式写明表内设备间的新连接。若表中有 `device_id`，原句须使用该编号，否则用完整设备名。重复陈述只画一次，新增边保留原句和定位。逐项复核 `qa.route_conflicts` 中的方向、类型及端点冲突，部分完成的图仅供校对。原文未明确端口时不补造。同一设备对的多条平行端口线请在设备表中逐条记录。

支路名称已出现时，可写“水从左支路和右支路汇入集水箱。集水箱中的水回流至储罐。采集卡将信号传送至记录仪。” 英文也可写 Water flows from A to B and C. Water flows from B and C into D. 汇流必须能识别各自的上游。交叉处的连线编号要同时对照源端、目标端和线中标牌。仅当画布允许调整时才加宽或增高。若结果提示版面问题，核查 `work/scene.json` 的 `panels[].overflow.unresolved_wire_labels` 和预览，不要把未放下的线号当作完成。

1. 读取输入目录中的 `case.json`、`task.md` 及材料，核对输出契约。
2. 从 1 起按步骤号排序并校验连续性。设备名称、前驱、传输类型和步骤编号共用该行证据。设备标签放在箭头之间，图下注明两种连线的含义。
3. 对照 `provenance.json` 及 `elements.md` 检查逐字引文。逐行比对实际设备名称、前驱及传输类型，确认每条实线和虚线都与该连接的记录一致。
4. 查阅 `selfcheck.md` 六项检查和 `result.json` 中的状态。遇到缺列、缺证据或模型约束问题，按 `uncertainty` 定位并核对原材料。

需要校订时，在同一输入和工作目录运行 `--stage prepare`，编辑 `work/cim.json` 后运行 `--stage build --cim work/cim.json`。保留引文、定位符、实体标识和本题所需字段。

导出文件包括可编辑 SVG、内嵌字体的 PDF、PNG 和 TIFF。示例操作见 [README](README.md)。

`qa.step_sequence` 提供入口 roots、前向入线数 incoming、回流数量 feedback_count 和逐边证据。对照实际 SVG，追踪每条回流线的箭头是否指向原文上游。`examples/branch` 演示跨列信号线。

## 失败处理

| 状态与原因 | 处理 |
|---|---|
| `failed` · `constraint_conflict` | 核对编号是否连续、前驱是否均已出现，以及流类型和前驱是否逐项对应。 |
| `failed` · `no_readable_material` | 输入目录缺少可引用的正文或数据行。检查文件内容及文字层。 |

XLSX 输入使用各工作表首个非空行作为表头。程序读取列名匹配的数据表，按工作表序号和实际行号定位每条引文。请在 case.json 的 materials 中列出工作簿。

附带的 examples/ports 可直接用作输入目录。应只有两根虚线、两组端口和信号图例。把 A1|A2 改为 A1|A1 可复核接口冲突处理。

### 可选等比例俯视图

仅当原始记录有同一平面、同一坐标系的实测矩形范围时，追加 x_mm,y_mm,width_mm,height_mm 四列。坐标为左下角，向右和向上为正，尺寸为正数，单位毫米。平面图 plan.svg、plan.pdf 和 plan.png 与逻辑连接图分开。按 qa.plan_view.devices 的设备编号、原始行和比例核对。相邻边接触允许，占位重叠、缺坐标或无法读回标签时保留路线并提示部分完成。不可据此推断设备高度、端口物理位置或管线长度。

设备表有 `device_id` 时，俯视图的占位框直接使用原始编号，旁表给出内部编号、原始编号及设备名。指定 `constraints.canvas_mm` 时，俯视图和主图共用该物理画幅。旁表可移至图下方，长宽共用同一比例。核对 `export_checks.plan_page` 中的请求尺寸和 PDF 实测毫米数。未指定尺寸时附图保留默认 800 磅宽、至少 370 磅高的画布。遇到版面过小、无法清楚展示编号或标注时，查看 `qa.plan_view.issues`，不要擅自拉伸图形或放大画幅。

核对 `constraints.min_dpi` 与 `export_checks.png_readback`，主图、预览和俯视图分别按实际 PDF 页宽高与 PNG 像素复算，并读取 PNG 密度元数据。实际渲染支持 72 至 1200 dpi。

### 多阶段路线

在设备原表提供 phase_id,phase 或 阶段号,阶段 两列。沿用原编号，允许同一阶段中有多个独立入口。阶段号为正整数，相同编号需对应同名阶段。普通流向只能在同一阶段内部或从较早阶段指向后续阶段；回指需有明确的回流证据。阶段与设备逐一显示，分组见 qa.step_sequence.phases 和 caption.md。不要从行序推断阶段。

device_id（设备编号）提供时逐行非空唯一，前驱及回流按 ID 引用。downstream_status（下游状态）可填 unknown、terminal、connected 或留空，分别表示未知、终点、已连接、未声明。

### 保留原稿的方向校订

仅在明确原句要求纠正方向、原有连接的两个设备和各个折点都不变时，允许把末端带三角箭头的实线物料路径完整反转。使用原图上唯一可见的设备名或编号，设备需在独立矩形框内。只支持单条开放路径的绝对 M、L、H、V 指令。可同时改框内文字。检查 `edit_log.json` 与 `qa.rendered_directions`，逐条核对两版 PDF 的箭头、实际设备框和原句，再检查 PNG。普通文字修订仍可单独执行。不支持任意挪动、增删折点或由位置推断连接。无法核验时报告原因并保留原件。

若契约要求步骤数值，核对原图文字和源文件。明确的 Step 2、步骤 2 或第 2 步可按原文定位。原件及文本校订单没有步骤数据时，`not_provided` 附核对范围和依据。设备代号、年份、坐标和折点不能代替步骤。无法检查额外材料或不能判断标号时，按 `unresolved` 复核。

## 原图数值勘误的复核

勘误的引文应包括对象名、读数和单位。检查原图与修改记录中的元素路径、旧值和新值。对于数字开头的文本，原图已有 data-subject、data-series 或明确同行同列名称时，核对能识别的对象名与读数是否相符，成功绑定会在修改项留下 reading_owner。引文来自其他行列或读数被明确否定时应回到原始记录。没有绑定记录时请单独确认对象，尤其是合并单元格、多层变换、重复数值与有歧义的对照句。不要据此改动未指定元素。

中文接线记录中，节点号只用于定位。以线路编号 R 配对两端，“出”“入”后逐字保留原端口名。复核时按线号分别核对发送设备、接收设备、两端端口和信号线型，不能把端口名 IN 或 OUT 当作方向说明删除。

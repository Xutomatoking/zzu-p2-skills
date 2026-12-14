---
name: p4-apparatus-route
description: 按实验记录生成实验装置图、技术路线图及设备连接流程图。连续步骤从左至右排列，实心实线箭头表示物料输送，开放虚线箭头表示信号传递。
---

# 实验装置与技术路线图

**仓库目录** [`p4-apparatus-route/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p4-apparatus-route)

**入口文件** [`p4-apparatus-route/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p4-apparatus-route/SKILL.md)

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

先看工单是改原图还是从材料新建。已有 SVG 时先备份并按 `svg_revision` 的 `source` 和 `plan` 定位原图和修订计划，核查未改图层和原画布。新建时对照实际原件，逐条确认设备、连接方向与流的种类。

输入带表头的 CSV、TSV 或 XLSX，列为 `step,device,from_device,incoming_flow`，也可用 `步骤,设备,前驱设备,流类型`。每个独立入口的前驱和流类型同时留空。汇流两列按位置对应，例如 `流量计|旁通管` 对应 `物料|物料`。回流在起始设备的行中用 `return_to,return_flow` 或 `回流至,回流类型` 标明目标和类型，目标须是上游设备。离散设备、重复边和没有原始依据的反馈应退回核对。

设备参数可追加三列 parameter,value,unit 或 参数,数值,单位，例如 容积,250,mL。每行一个参数，三列一起填或一起留空。核对图内数值和 qa.step_sequence.parameters 的设备及来源行。参数范围、多个测量条件和端口规格需逐项人工核对，不得用步骤号代替测量值。

有端口号时在下游行加 from_port,to_port 或 上游端口,接入端口。按前驱顺序分别用 | 分隔，上游端口和接入端口数量应与前驱相同。框中 R 编号在两端相同，逐条核对 caption.md。并行入口用 ID 表示记录编号，不暗示时序。每条带端口的连线都有 R 编号，沿线对照两端的 OUT 与 IN。同一设备向同一目标提供多条线时，逐项重复前驱设备名，给出不同的端口对。回流所在行可补 return_from_port、return_to_port 或 回流出口、回流入口。两列要么同时省略，要么一一填写，每个输入端口只可接入一次。分线器或共享接口请明确画成独立节点。图示表达逻辑连接，不能推断实物尺寸和布置。缺参数时保留连线，标记 Parameter incomplete，向原记录追查。

原文明确写出“物料：甲 → 乙 → 丙”“信号：乙 → 丁”时可以直接处理，每行或分号分隔一条。英文前缀为 material 和 signal。图中 Node 表示按依赖得到的排版顺序。原文只给自然语言时，逐句整理连接和引用，单独保留原文位置，逐项复核后再制图。不得将排版序号当成来源数据。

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

### 多阶段路线

在设备原表提供 phase_id,phase 或 阶段号,阶段 两列。沿用原编号，允许同一阶段中有多个独立入口。阶段号为正整数，相同编号需对应同名阶段。普通流向只能在同一阶段内部或从较早阶段指向后续阶段；回指需有明确的回流证据。阶段与设备逐一显示，分组见 qa.step_sequence.phases 和 caption.md。不要从行序推断阶段。

直接修改 SVG 几何属性不予通过。数值或连接发生改变时，从原数据表和坐标尺度或连接模型重新生成，并核对关联标签。
device_id（设备编号）提供时逐行非空唯一，前驱及回流按 ID 引用。downstream_status（下游状态）可填 unknown、terminal、connected 或留空，分别表示未知、终点、已连接、未声明。

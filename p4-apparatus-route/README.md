# 实验装置与技术路线图

**仓库目录** [`p4-apparatus-route/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p4-apparatus-route)

**入口文件** [`p4-apparatus-route/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p4-apparatus-route/SKILL.md)

按实验记录生成实验装置图、技术路线图及设备连接流程图。连续步骤从左至右排列，实心实线箭头表示物料输送，开放虚线箭头表示信号传递。

## 运行示例

### 途经设备和回流

把下列正文保存为 notes.md 并列入工单材料，运行正式入口。核对五个节点、三条前向物料边、一条虚线信号和一条回流边。读数应附在流量计上，端口只在明示的信号线上出现。

```text
冷却水从缓冲罐依次经过水泵、流量计和换热器，最后回到缓冲罐。
流量计的读数为 4.00 L/min。
信号：流量计[脉冲] → 记录仪[计数]。
```

多台途经设备用“依次”或“先后”表明串联。替代设备、条件性路径和未说明先后的多台设备需要人工核对。单台可写“水从集水箱经增压泵流入储槽。”每条边的原句可查 `qa.step_sequence.links[].evidence`。

需要 Python 3.10 或更高版本，以及 PyMuPDF、Pillow 和 lxml。字体由宿主提供。

```bash
python src/reproduce.py --input examples --out output --work work
```

输入 CSV、TSV 或 XLSX，列名为 `step, device, from_device, incoming_flow`。步骤从 1 连续编号。首步的前驱和类型留空，其余设备可引用任一较早设备。汇流行在两列分别用 `|` 列出前驱和类型，逐项对应。流类型取 `material` 或 `signal`。

## 两支水路与独立读数

### 分组接线记录

把下列正文保存为 record.md 并列入工单 materials。每个分组都从标题开始，箭头和“接至”均从源口指向目标口。

```text
物料连接
- 水箱[W1] → 循环泵[IN]
- 循环泵[O] 接至 恒温槽[P1]
回流
- 恒温槽[RET] → 水箱[R0]
信号线
- 恒温槽[S] → 记录仪[CH2]
```

运行正式入口后核查 R3 回水箱、R4 虚线指向记录仪。每条链接的 `qa.step_sequence.links` 包含 `evidence` 原行和 `flow_context` 分组原文。把最后一条改成“恒温槽的信号输出端 S 接至记录仪的信号输入端 CH2。”应保留相同连接。只给出单端、方向不完整、条件性连接或同一入口重复接入时应核对原件。标题不会沿用到另一份材料。

```bash
python src/reproduce.py --input examples/branch --out output-branch --work work-branch
```

在这份教学记录中，流量计与旁通管并行进水，再流入称重容器。流量计还通过独立信号线把读数送至记录器。对照 `caption.md` 的六条有向连接和 `result.json` 的 `qa.step_sequence.links`。图中相邻的设备仅在有记录时连线。多个独立入口可留空前驱，在下游合并。显式回流用 return_to 和 return_flow 指向可达的上游设备。纯文本例子为「物料：水箱 → 水泵 → 水槽；信号：水泵 → 记录器」，图中 Node 编号只表示排布顺序。

## 核查产物

核对储液槽、流通池、探测器和记录器的顺序。第一条边传递物料，后两条边传递信号。主图使用同一套坐标导出 SVG、PDF、PNG 和 TIFF。主图默认 600 dpi，预览默认 150 dpi，俯视附图默认 300 dpi。工单要求更高的 `constraints.min_dpi` 时，按要求提高对应图片的实际渲染分辨率。检查 `result.json` 的 `export_checks.png_readback` 可逐件确认像素、元数据和按 PDF 页面尺寸反算的分辨率。实际字体、证据和自检结果分别记录在 `output/fonts.json`、`output/provenance.json` 和 `output/selfcheck.md`。

[内核方法](docs/method.md) · [示例 A/B 实测](docs/ab.md)

## 俯视图尺寸和比例

使用带毫米坐标与占地尺寸的设备表时，`constraints.canvas_mm` 的宽高同时作用于主图与附图。打开 `plan.svg` 和 `plan.pdf` 检查占位框及旁表，按 `export_checks.plan_page` 核对实际尺寸。未指定画幅时沿用默认附图尺寸。

俯视图的图元坐标以磅为单位。记 `qa.plan_view.points_per_mm` 为 s，`qa.plan_view.transform` 提供四个参照值。源表左下角为 (x, y)，占位尺寸为 (w, h)。对应 SVG 矩形的左边界为 `left_pt + (x - x_min_mm) × s`，上边界为 `top_pt + (y_max_mm - y - h) × s`，宽高分别为 `w × s` 和 `h × s`。纸面中的比例只表示设备占位，无法推出管线长度。

## 原位修订示例

下例是教学片段。实际运行时请从工单和 SVG 逐项核实原值、原句和目标。保留原件，在工作区的输入副本中增加 `plan.json`。在 `case.json` 中增加 `"svg_revision":{"source":"setup.svg","plan":"plan.json"}`，保留其他字段。若 `notes.md` 第 1 行明确写着 “Water flows from Tank to Meter.”，原图的两个独立设备框内分别有 Tank 与 Meter 文字，且原折线从右侧 Meter 错指左侧 Tank，计划可写成以下形式。

```json
{
  "evidence": {"flow": {"file": "notes.md", "line": 1, "quote": "Water flows from Tank to Meter."}},
  "edits": [{"id": "feed", "field": "d", "before": "M260 60 H190 V100 H140",
             "after": "M140 100 H190 V60 H260", "evidence": "flow"}]
}
```

按同一入口运行 `python src/reproduce.py --input input-copy --out output --work work`。普通文字修订可单列 `field` 为 `#text` 的记录，`before` 和 `after` 分别填写原标签和引文中确有的新标签。方向修订只核验已有三角末端箭头的实线物料折线，需保留每个折点。脚本以 XML 规范化比对未改部分，再读取两版 PDF 中的矢量线段、箭头及文字框。成功时在 `result.json` 的 `qa.rendered_directions` 核对端点，`edit_log.json` 查看原件与成稿哈希及引文，`figure.svg` 保留可编辑结构。

简单折线可用 PyMuPDF。复杂图稿可能需要 librsvg、CairoSVG 或 Chromium，脚本按可用环境选择渲染器。若文字转曲、端点同名、连接不在设备框边界、曲线或标记无法唯一核验，须回看原件并说明限制。交付前打开 PDF 与 PNG 复核，尤其检查同色遮挡与缺字。

在 `qa.crossing_points` 查看两条路线的编号和相交坐标。位置按页面左上原点给出，单位为磅。交叉不表示接口。俯视附图中的 `plan_device_1` 等组可整体选中设备框与原始编号，`plan_key_1` 等组保留同一设备的表格信息。修改布局后请同步复核图形、尺寸和表格。

## 从接线记录到可复核的实图

先判断工单要求新绘、补充接线还是校订原 SVG。设备同名时保留唯一设备编号，用原记录中的端口号追踪每条线。收到可读材料后先运行下文的单命令流程，再逐项查看图、引文和未决项。

- 正文可直接写“物料：储罐[W] → 水泵[I]。物料：水泵[O] → 冷却器[C]。回流：冷却器[R] → 储罐[V]。信号：水泵[S] → 记录仪[T]。”用方括号注明一对端口时，每条连接单列。无端口的整链依旧可用。只列一端、重用同一接入口或回流无法沿物料路径闭合时，请查看原因并核实原件。设备表和正文并用时，已声明 device_id 的表须用编号引用。
- 连线之外的直接参数可单独成句，例如“水泵的流量为 3.50 L/min。”或“Meter pressure is 12.0 kPa.”。确认该名对应已有设备。多个数值冲突时查看 `qa.route_conflicts`。未覆盖的单位、多实体句与条件性陈述仍应人工核对。
- 前向分支按连接拓扑平行摆放。Record 或 ID 表明原表记录次序，Node 表明从接线推导的排布编号。它们均不表示并行分支存在先后。图例示出物料实心箭头与信号虚线开口箭头。端口清单按 SVG 箭头实际落点从上往下排，原始 R 编号不变。查看 `qa.wiring.ports` 的 `tip`、`baseline` 和 `socket`，再用 PDF 核对每个线号的源口、目标口与中途标牌。
- 修订原图时提供 `constraints.canvas_px`，可同时保持原 SVG/PDF 纸张大小并为 PNG、TIFF 选定同宽高比像素。仅给像素时打印密度默认 300 dpi。检查 `export_checks.raster_readback` 及 `png_readback`，显式最小分辨率相对原稿纸张复算。目标比例冲突时保留原比例预览，报告 partial。

### 反转表格顺序后复核端口

先运行 `python -B src/reproduce.py --input examples/ports --out ../ports-out --work ../ports-work`。原例两条独立信号汇入 Monitor。在包外复制一份输入，把末行中的 `NW|SE`、`X1|X2`、`A1|A2` 同时改成 `SE|NW`、`X2|X1`、`A2|A1`。沿用相同命令并替换输入和两处输出路径。新版中上方 NW 仍接 A1，下方 SE 仍接 A2。R 编号随表格次序发生变化。打开新版 SVG、PDF 并核对 `qa.wiring`。仅把 `A2|A1` 改为 `A1|A1` 再运行，程序应报告重复接入。

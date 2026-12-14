# 实验装置与技术路线图

**仓库目录** [`p4-apparatus-route/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p4-apparatus-route)

**入口文件** [`p4-apparatus-route/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p4-apparatus-route/SKILL.md)

按实验记录生成实验装置图、技术路线图及设备连接流程图。连续步骤从左至右排列，实心实线箭头表示物料输送，开放虚线箭头表示信号传递。

## 运行示例

需要 Python 3.10 或更高版本，以及 PyMuPDF、Pillow 和 lxml。字体由宿主提供。

```bash
python src/reproduce.py --input examples --out output --work work
```

输入 CSV、TSV 或 XLSX，列名为 `step, device, from_device, incoming_flow`。步骤从 1 连续编号。首步的前驱和类型留空，其余设备可引用任一较早设备。汇流行在两列分别用 `|` 列出前驱和类型，逐项对应。流类型取 `material` 或 `signal`。

## 两支水路与独立读数

```bash
python src/reproduce.py --input examples/branch --out output-branch --work work-branch
```

在这份教学记录中，流量计与旁通管并行进水，再流入称重容器。流量计还通过独立信号线把读数送至记录器。对照 `caption.md` 的六条有向连接和 `result.json` 的 `qa.step_sequence.links`。图中相邻的设备仅在有记录时连线。多个独立入口可留空前驱，在下游合并。显式回流用 return_to 和 return_flow 指向可达的上游设备。纯文本例子为「物料：水箱 → 水泵 → 水槽；信号：水泵 → 记录器」，图中 Node 编号只表示排布顺序。

## 核查产物

核对储液槽、流通池、探测器和记录器的顺序。第一条边传递物料，后两条边传递信号。 主图使用同一套坐标导出 SVG、PDF、PNG 和 TIFF。位图分辨率为 600 dpi。实际字体、证据和自检结果分别记录在 `output/fonts.json`、`output/provenance.json` 和 `output/selfcheck.md`。

[内核方法](docs/method.md) · [示例 A/B 实测](docs/ab.md)

---
name: p4-apparatus-route
description: 按实验记录生成实验装置图、技术路线图及设备连接流程图。连续步骤从左至右排列，实心实线箭头表示物料输送，开放虚线箭头表示信号传递。
---

# 实验装置与技术路线图

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

输入带表头的 CSV、TSV 或 XLSX，列为 `step, device, from_device, incoming_flow`。第一步的来源和流类型留空。后续行填写编号更早的前驱设备。分支可重复引用同一设备。汇流的前驱和类型分别用 `|` 列出并一一对应，例如 `Flow meter|Bypass tube` 对应 `material|material`。前驱与类型的数量不一致时，需要核对原记录。

1. 读取输入目录中的 `case.json`、`task.md` 及材料，核对输出契约。
2. 从 1 起按步骤号排序并校验连续性。设备名称、前驱、传输类型和步骤编号共用该行证据。设备标签放在箭头之间，图下注明两种连线的含义。
3. 对照 `provenance.json` 及 `elements.md` 检查逐字引文。逐行比对实际设备名称、前驱及传输类型，确认每条实线和虚线都与该连接的记录一致。
4. 查阅 `selfcheck.md` 六项检查和 `result.json` 中的状态。遇到缺列、缺证据或模型约束问题，按 `uncertainty` 定位并核对原材料。

需要校订时，在同一输入和工作目录运行 `--stage prepare`，编辑 `work/cim.json` 后运行 `--stage build --cim work/cim.json`。保留引文、定位符、实体标识和本题所需字段。

导出文件包括可编辑 SVG、内嵌字体的 PDF、PNG 和 TIFF。示例操作见 [README](README.md)。

`qa.step_sequence` 列出设备编号、真实端点、流类型、每个设备入线数和行引文。`topology` 为 `linear` 或 `branched`。以 `examples/branch` 为输入可复演带跨列信号线的五设备水路。步骤号标识设备记录，同层设备允许并行。支持单源前向路线。

## 失败处理

| 状态与原因 | 处理 |
|---|---|
| `failed` · `constraint_conflict` | 核对编号是否连续、前驱是否均已出现，以及流类型和前驱是否逐项对应。 |
| `failed` · `no_readable_material` | 输入目录缺少可引用的正文或数据行。检查文件内容及文字层。 |

XLSX 输入使用各工作表首个非空行作为表头。程序读取列名匹配的数据表，按工作表序号和实际行号定位每条引文。请在 case.json 的 materials 中列出工作簿。

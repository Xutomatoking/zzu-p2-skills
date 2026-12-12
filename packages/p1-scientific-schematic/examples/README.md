# 示例（自建同构 fixture，非官方案例）

本目录用于说明接口与完整流程，**不是**官方固定案例，也**不是**正式答案。
材料与数值由本作品自行撰写；图/页只允许包含材料里明确写出的实体、关系与数值。

## 文件

| 文件 | 说明 |
|---|---|
| `case.json` | 与官方同形态的输入：`case_id`、`output_contract`（中文字段名）、`constraints`（画布/期刊/dpi） |
| `task.md` | 人读工单 |
| `material.md` | 材料（HIF-1α / PHD2 / VHL 负反馈），内含显式关系、数值与「未确定」表述 |
| `model.example.json` | 可编辑的 CIM 样例。转录关系保留原句中的复合主语 HIF-1alpha/ARNT，另列实验条件与未确定反馈。 |

## 跑一遍

```bash
mkdir -p /tmp/ex && cp examples/case.json examples/task.md examples/material.md /tmp/ex/
python3 src/reproduce.py --input /tmp/ex --out /tmp/exout --work /tmp/exwork \
    --cim examples/model.example.json
cat /tmp/exout/selfcheck.md      # 期望 6/6 PASS
```

产物：`figure.svg` / `figure.pdf` / `figure.png` / `figure.tiff` / `provenance.json` /
`elements.md` / `result.json` / `selfcheck.*`。

## 预期结果（示例，不是评测结果）

- 面板 A 和 B 对应图注的常氧和缺氧条件。用 `caption.md` 查原句，用 `provenance.json` 定位图元。
- 抑制/降解用 T 形头，激活用实心箭头，结合用圆点，未确定连接用虚线 + `?`。
- `provenance.json` 里每条元素的 `checked` 应为 `true`（引文可逐字重切）。
- `export_checks` 的 14 项应全过（SVG 真文字、PDF 字体嵌入且文字可复制、PNG/TIFF 600 dpi、线宽 ≥0.25 pt）。

若宿主没有中文字体，`fonts.json` 会显示回退字体，`uncertainty` 会出现字体风险条目；
这属于**可解释的降级**，不影响英文材料。

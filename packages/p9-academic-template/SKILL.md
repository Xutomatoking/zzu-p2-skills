---
name: p9-academic-template
description: 在学术汇报必须适配已有 PPTX 母版或单位模板时使用。沿用模板尺寸、主题字体与命名版式，填写真实占位符，并记录缺失和回退。
---

# 学术幻灯片模板适配

将 PPTX 或 POTX 模板文件名填入 `case.constraints.template`，用 `layouts` 数组列出正文各页的版式名称。示例页供读取母版和已启用的页脚字段，输出按正文内容建页。先确认模板中同名版式是否符合汇报需求。

默认从材料抽取主张。要指定讲稿、图表引文和各页版式，传入 `--cim slides.json`，其 `slides` 数组包含 `claim`、`evidence.quote`、`notes` 和 `minutes`，可附 `bullets` 与 `layout`。在 `template_report.json` 对照 `requested_layout` 与 `layout`，查看实际主题、已填充占位符的索引，以及跳过原因。标题或正文缺少兼容占位符时，脚本创建主题文本框并登记 `fallbacks`。

回读 PPTX 的实际页数、页面大小及占位符文字。标题和正文从版式继承位置与样式；多栏正文按阅读顺序填入独立内容区。可定位的原文配图优先填入图片占位符。逐页检查 `filled[].idx`、`bounds_pt` 及缺失版式的回退原因。用 PowerPoint 检查包含母版图形、背景和复杂内容的最终外观。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

[示例与复现步骤](examples/README.md) · [实测指标](docs/ab.md)

保存后对照 `template_report.json` 与实际占位符可核验版式使用情况。

科研图片按原比例居中放入模板图片位，完整保留边缘的轴标、图例和标记。报告中 `slot_bounds_pt` 是原版式图片位，`bounds_pt` 是成稿中实际显示的图片边界。

核对 `template_report.slides[].title`，它与 PPTX 标题及结果中的主张一致。直接引文和能在同一段落核实主题、数量与单位的标题可沿用；需要额外证据的改写会登记原标题，以原句填充并返回 `partial`。原生渲染引擎记录在 `export_checks.pdf.renderer`，PNG 从该 PDF 逐页生成；引擎不可用时返回带说明的简化预览。
摘取短标题时保留完整分句及其否定词和数字，避免分句片段改变实验结论。

## 失败处理

| 状态与原因 | 处理 |
|---|---|
| `partial` · `missing_input:template` | 当前输出使用内置母版。提供模板，并核对 `constraints.template`。 |
| `failed` · `no_readable_material` | 输入目录缺少可引用的正文或数据行。检查文件内容及文字层。 |

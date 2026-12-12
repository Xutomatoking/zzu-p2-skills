---
name: p8-academic-outline
description: 在需要按听众、演讲时长和页数预算安排学术汇报时使用。输出含逐页主张、证据、讲解目的、预计问题和独立备答区的提纲。
---

# 学术汇报内容组织

从 `case.constraints` 读取 `audience`、`duration_min` 和 `slide_count`。按听众的决定或技术问题选择主线。主报告的每一页用一句主张、一条逐字引文、讲解目的和预计问题说明为什么值得占用时间。备答内容单列，主讲分钟数仅分配给正文。

可直接运行默认规则，也可用 `--cim plan.json` 指定主线顺序。输入 `slides` 数组的条目包含 `claim`、`evidence.quote`，可附 `why`、`question`、`bullets` 和补充 `notes`。在 `qa_backup` 中提供 `question`、`claim` 和 `evidence.quote`。默认规则从材料中选取不同论证角色，给专业听众的测量方法或一般听众的主要结果分配更多时间。

核对 `outline.json` 的 `slides` 分钟数之和、`qa_backup` 的证据，以及 PPTX 中每页的讲者备注。证据不足以覆盖页数时查看 `selfcheck.json` 的结构检查。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

[示例与复现步骤](examples/README.md) · [实测指标](docs/ab.md)

在 `outline.json` 中可核验主讲页的分钟数和备答的原文位置。

遇到零结果时，主讲保留原文对差异、显著性和适用人群的限定。图号和对应主张一同引用。排练时可直接使用 `outline.md`，正文后的主讲提示与独立备答列出问题、答复和材料定位。

总时长包含问答时，填入 `constraints.duration_min` 和 `constraints.qa_minutes`（分钟）。逐页核对 `start_min` 与 `end_min`，再核对 `qa_window` 的终点。面向工程听众优先分配方法讲解时间，面向决策听众优先分配结果解释时间。备答优先使用主讲之外的原文。

## 失败处理

| 状态与原因 | 处理 |
|---|---|
| `partial` · `missing_input:claims` | 材料支持的独立主张不足。核对证据来源和页数预算。 |
| `failed` · `no_readable_material` | 输入目录缺少可引用的正文或数据行。检查文件内容及文字层。 |

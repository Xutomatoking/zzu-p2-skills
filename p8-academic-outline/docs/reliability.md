# 输入容错与失败分类

每次生成都写入 `result.json`。成功时 `status=success`，`reason_code=null`；部分交付和失败时，`reason` 用一句话说明结果，`uncertainty` 有一项记录相同的原因码。

| 原因码 | 含义 |
|---|---|
| `no_readable_material` | 未提供正文，或文件没有可引用的文本层 |
| `missing_input:<name>` | 缺少指定输入；能生成替代交付物时报 `partial` |
| `parse_error:<format>` | 提供的文件无法按指定格式解析 |
| `constraint_conflict` | 输入约束互相冲突，或交付物未通过必要检查 |
| `internal_error` | 内核产生意外异常；压力门禁始终判为问题 |

## 六种输入

| 名称 | 测试内容 |
|---|---|
| `empty` | 只有任务和契约文件，没有正文 |
| `corrupt_pdf` | 伪 PDF 文件有格式头，但无法解析 |
| `no_text_layer` | 合法 PDF 仅有图形，没有文字层 |
| `tiny_material` | 一小段含多条主张的可读材料，无表格、原稿或模板 |
| `long_labels` | 36 段含长标签的材料，检验布局和内容选取 |
| `contract_english` | 同一短材料配六个英文字段，检验契约映射 |

## 九种任务

| 任务 | 可读正文的处理方式 |
|---|---|
| P1 科研示意图 | 抽取实体和关系，检查定位、布局与导出 |
| P2 数据图表 | 需要分组观测表，缺表时报 `missing_input:observations` |
| P3 机制图 | 抽取有出处的关系，记录未确定项 |
| P4 技术路线 | 需要含设备、前驱和流向的步骤表，缺表时报 `missing_input:route` |
| P5 图形摘要 | 优先读取前驱表；缺表时尝试从原文提取两条首尾相连的关系。无法恢复时仍输出问题、方法、结果三幕，用虚线标出未确定连接，并报告 `missing_input:predecessors` |
| P6 论文转 PPT | 从材料生成带引用的幻灯片，检查主张与时间预算 |
| P7 幻灯片编辑 | 有原稿时应用编辑；缺少原稿时从材料生成基础稿，在结果和不确定项中写入 `starting_deck=generated` |
| P8 汇报提纲 | 直接从正文选取可核验主张；缺少汇报要求时，默认一般学术听众、最多四页、每页一分钟。仅有标题或不足两条独立主张时交付简要提纲 |
| P9 模板适配 | 优先沿用指定模板；缺少模板时使用内置 16:9 母版，并在模板报告中写入 `fallback=builtin` |

## 54 格实测结果

| 任务 | empty | corrupt_pdf | no_text_layer | tiny_material | long_labels | contract_english |
|---|---|---|---|---|---|---|
| P1 | 无正文 | PDF 损坏 | 无正文 | 成功 | 成功 | 成功 |
| P2 | 无正文 | PDF 损坏 | 无正文 | 缺观测表 | 缺观测表 | 缺观测表 |
| P3 | 无正文 | PDF 损坏 | 无正文 | 成功 | 部分 · 约束 | 成功 |
| P4 | 无正文 | PDF 损坏 | 无正文 | 缺路线表 | 缺路线表 | 缺路线表 |
| P5 | 无正文 | PDF 损坏 | 无正文 | 成功 | 部分 · 三幕框架 | 成功 |
| P6 | 无正文 | PDF 损坏 | 无正文 | 成功 | 成功 | 成功 |
| P7 | 无正文 | PDF 损坏 | 无正文 | 部分 · 基础稿 | 部分 · 基础稿 | 部分 · 基础稿 |
| P8 | 无正文 | PDF 损坏 | 无正文 | 成功 | 成功 | 成功 |
| P9 | 无正文 | PDF 损坏 | 无正文 | 部分 · 内置母版 | 部分 · 内置母版 | 部分 · 内置母版 |

“无正文”“PDF 损坏”“缺观测表”“缺路线表”均为预期的 `failed`，原因码依次为 `no_readable_material`、`parse_error:pdf`、`missing_input:observations`、`missing_input:route`。四种部分交付对应 `constraint_conflict`、`missing_input:predecessors`、`missing_input:starting_deck` 和 `missing_input:template`。

## 复现

在仓库根目录运行。压力测试调用各发布包自己的入口，因此修改内核后先构建。

```sh
python tools/build.py
python tools/stress.py
python tools/devrun.py --profile profiles/p1_schematic.json --input fixtures/p1 --out out/acc_p1
python tools/devrun.py --profile profiles/p2_chart.json --input fixtures/p2 --out out/acc_p2
python tools/devrun.py --profile profiles/p3_pathway.json --input fixtures/p3 --out out/acc_p3
python tools/devrun.py --profile profiles/p4_apparatus.json --input fixtures/p4 --out out/acc_p4
python tools/devrun.py --profile profiles/p5_graphical_abstract.json --input fixtures/p5 --out out/acc_p5
python tools/devrun.py --profile profiles/p6_deck.json --input fixtures/p6 --out out/acc_p6
python tools/devrun.py --profile profiles/p7_deck_edit.json --input fixtures/p7 --out out/acc_p7
python tools/devrun.py --profile profiles/p8_outline.json --input fixtures/p8 --out out/acc_p8
python tools/devrun.py --profile profiles/p9_template.json --input fixtures/p9 --out out/acc_p9
python tools/ab.py all
python tools/build.py
python tools/check_package.py
```

单格复现示例为 `python tools/stress.py p7 tiny_material`。每次运行会重新生成 `out/stress`。终端表格显示各格的状态与原因码，完整记录见 `out/stress/report.json`。出现异常退出、无有效结果、异常栈、非法状态或原因码、内部错误，或可读正文缺少可选输入却失败时，门禁返回非零。

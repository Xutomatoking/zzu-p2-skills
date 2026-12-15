# 论文转学术 PPT：把「段落搬运」变成「页级论证」

**仓库目录** [`p6-paper-to-ppt/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p6-paper-to-ppt)

**入口文件** [`p6-paper-to-ppt/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p6-paper-to-ppt/SKILL.md)

## 好任务：真实问题是什么

论文是连续的论证，学术 PPT 是离散的页级表达：一页一个主张，主张背后挂着论文里的某张图、
某张表或某段结论。现有 Agent 的失败不是「生成不出幻灯片」，而是生成了一份进不了真实科研流程
的产物：把摘要按段落贴进页面、图号与正文引用错位、讲稿把页面文字复读一遍、换台机器打开就崩版。

这个任务值得做，因为它的判据同样可检验：**主线成立、每页可回溯、打开能放映能编辑**。

## 好作品：怎么用

同一内核的 deck 分支：Agent 写 `deck.json`（每页 claim / bullets / evidence / notes / minutes），
内核负责版式、渲染、导出与校验。

```bash
python3 /skills/weekly-skill/src/reproduce.py --stage prepare --input /input --out /app/output --work /app/work
# Agent 写 /app/work/deck.json：claim + bullets + evidence.quote + evidence.figure + notes + minutes
python3 /skills/weekly-skill/src/reproduce.py --stage build --cim /app/work/deck.json \
    --input /input --out /app/output --work /app/work
cat /app/output/selfcheck.md
```

先按听众、主讲时间与问答时间安排页数，再用原文引句和图表编号组织页序。正文明确标出主要结局时，自动模式会把它与摘要中的其他结果一并比较，避免探索性亚组挤占唯一的结果页。用 `constraints.required_figures` 指定必须放映的图表。检查 `slide_evidence.json` 中的引文范围、图注定位和原图裁剪区域，核对 `pdf_figure_audit.json` 中的图片回读结果。

**适用条件**：英文论文或材料、10 页 / 12 分钟量级、单栏正文、16:9。
**不适用**：科研绘图本身、论文润色、统计重算。

**输入输出**：见 `README.md`；`slide_evidence.json` 逐页给出 claim → quote → locator → figure。

## 好效果

在同一自建示例上，关闭部分功能的本地对照组与默认规则组的逐页引文重切覆盖率分别为 0.000 和 1.000。引文中命中的必引项数分别为 0 和 3。按规则计数的待复核项分别为 13 和 0。这些数字仅用于本地功能对照，未测人工工时或平台基础 Agent。[A/B 实测记录](docs/ab.md)

四页主讲分别使用指定命名版式、原生正文槽和模板样页已启用的页脚。相同本地材料上，上次提交版保留了文稿内容，但 4 页都使用空白版式，本文版本 4 页全部使用指定版式。结果页另回读同源限制、跨零区间图和工作簿。 运行 `python -B examples/check_roundtrip.py ../local-check` 可复核当前版本的自建工单。上述对照使用同输入和 Microsoft PowerPoint，未使用官方案例，不能换算为正式得分或人力节省。

另用三份自建双页 PDF 对照改动前后版本。两版使用相同的论文、母版、四页上限、六分钟主讲和一分钟问答，均由 Microsoft PowerPoint 导出 PDF。验收时要求原文主要结局与指定图表在可编辑稿和 PDF 同页出现，并从原论文独立重取图像核对。旧版三份均漏选，新版三份均满足。表格案例另核对了可编辑行中的单位、负号和区间。三次运行总耗时从约 33 秒增加至约 41 秒，样本量不足以估计通常运行时间。该对照仅覆盖本地自建材料，未测量平台成绩。

## 自检与边界

- `selfcheck.json` 五块：契约覆盖、页级证据、结构（页数/时长/主张）、导出（PPTX 重开/PDF 尺寸）、
  备注（与正文 Jaccard < 0.5）。本次样例 5/5 PASS。
- 模板保留母版和画布，正文优先占用真实版式槽位。模板演示稿经 PowerPoint 或 LibreOffice 生成 PDF，逐页 PNG 来自该 PDF。缺少原生渲染器时标为部分交付，简化预览不保证母版与字体一致。
- 对独立原图使用 `constraints.figure_map`。示例生成器为 `examples/make_charts.py`，完整步骤见 `examples/README.md`。逐图回读结果见 `figure_audit.json`。

示例由作者自建，仅用于演示输入与复核流程。

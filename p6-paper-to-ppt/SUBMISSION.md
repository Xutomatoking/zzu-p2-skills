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

**关键流程**：约束（听众/时长/页数/模板）→ deck spec → 逐页版式（主张 28 pt、正文 15 pt、
右侧证据卡、页脚页码与分钟数）→ 同一几何写 PDF/PNG → PPTX 用真文本框与真备注 → 五块自检
（契约、证据、结构、导出、备注）→ `result.json` + `slide_evidence.json`。

**适用条件**：英文论文或材料、10 页 / 12 分钟量级、单栏正文、16:9。
**不适用**：科研绘图本身、论文润色、统计重算。

**输入输出**：见 `README.md`；`slide_evidence.json` 逐页给出 claim → quote → locator → figure。

## 好效果

在同一自建示例上，BASE 与默认规则组的逐页引文重切覆盖率分别为 0.000 和 1.000。引文中命中的必引项数分别为 0 和 1。按缺项计算的人工返修动作数分别为 13 和 2。这项代理计数未进行人工计时。[A/B 实测记录](docs/ab.md)

## 自检与边界

- `selfcheck.json` 五块：契约覆盖、页级证据、结构（页数/时长/主张）、导出（PPTX 重开/PDF 尺寸）、
  备注（与正文 Jaccard < 0.5）。本次样例 5/5 PASS。
- 模板保留母版和画布，正文使用独立可编辑文本框。PDF 与 PNG 按同一版面生成，不能模拟母版背景及跨设备字体替换。
- 对独立原图使用 `constraints.figure_map`。示例生成器为 `examples/make_charts.py`，完整步骤见 `examples/README.md`。逐图回读结果见 `figure_audit.json`。

示例由作者自建，仅用于演示输入与复核流程。

# 论文转学术 PPT：把「段落搬运」变成「页级论证」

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
- 已知边界：预览 PNG 由同几何矢量页渲染，**不是 PowerPoint 导出**（环境有 LibreOffice 时才切换，
  且会在 `result.json` 注明渲染器）；换机字体替换风险由「只用系统 sans + 真文本框」降低但不消除；
  模板若只给母版不给版式，则继承尺寸与主题色、正文用自建文本框，并在 `uncertainty` 写明。

**示例声明**：`examples/` 的材料与 `deck.json` 是本作品自建的**同构示例**，用于演示接口与完整流程，
不是官方固定案例，也不是正式答案。

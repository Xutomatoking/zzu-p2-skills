---
name: paper-to-academic-deck
description: Turn a research paper into a claim-per-slide academic deck (PPTX + PDF + per-slide PNG) where every slide carries a source anchor, speaker notes that add information instead of repeating the slide, and a slide-count/time budget that matches the brief. Use for 论文转学术 PPT、组会汇报、答辩 slides、学术汇报内容组织、按模板适配、讲稿备注, or when a case asks for an editable deck plus page-level evidence.
---

# 论文转学术 PPT：一页一主张，一页一证据

**做什么**：论文/材料 + 听众与时长约束 → 可编辑 `deck.pptx` + 矢量 `deck.pdf` + 每页 PNG +
每页证据映射 + 讲稿备注 + 页级自检。

**一条命令**：

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

**产出**：`result.json`（契约字段全平铺）、`deck.pptx`（真文本框、真备注）、`deck.pdf`、
`previews/slide-*.png`、`contact-sheet.png`、`slide_evidence.json`、`speakers_notes.md`、
`outline.md`、`selfcheck.json` / `.md`。

**三条硬规则**：

1. **一页一个主张**：标题是一句可反驳的话，不是「结果」这种章节名。
2. **每页可回溯**：每页挂一条原文引文（或图号/表号），能重切才算数；`slide_evidence.json` 逐页记。
3. **备注不复读**：讲稿要说「为什么讲这页、会被问什么」，与页面文字重合度过高会被自检拦下。

预览突出显示数值的页时，同时核对原句中的负号、比较符和区间两端。置信水平和实验条件另随原句保留，数字卡片应展示对应观测。

---

## When to use

用在「把论文/材料变成可讲的演示」的题目：论文转 PPT、组会/答辩/评审汇报、按听众与时长重组、
套用单位模板、在既有 deck 上做增量编辑。输入通常是论文 PDF + 明确的页数/时长/模板约束。

**不适用**：科研绘图本身（那是示意图题）、论文正文润色、统计重算。

## Inputs

| 输入 | 必需 | 说明 |
|---|---|---|
| `/input/case.json` | 是 | `case_id`、`output_contract`、`constraints`（audience / duration_min / slide_count / template） |
| `/input/task.md` | 是 | 人读的任务说明 |
| 论文或材料 | 是 | PDF / DOCX / Markdown；每段有 locator，引文从这里切 |
| `--cim`（可选） | 否 | Agent 写好的 `deck.json`（页主张 + bullets + evidence + notes + minutes） |

## Outputs

| 文件 | 内容 | 为什么重要 |
|---|---|---|
| `deck.pptx` | 16:9、真文本框、真备注，可按模板继承 | 可编辑性、可放映 |
| `deck.pdf` | 与 PPTX 同一几何的矢量导出 | 换机不崩版 |
| `previews/slide-*.png` | 每页一张，150 dpi | 评委不用打开 PPT 也能看 |
| `slide_evidence.json` | 每页 → claim / quote / locator / figure | 可核验性 5 分 |
| `speakers_notes.md` | 逐页讲稿 | 讲解逻辑 |
| `outline.md` | 页序 + 分钟数 + 证据 | 主线是否成立，一眼可见 |

## Pipeline

1. **读约束，先算页数和分钟**

   ```bash
   python3 /skills/weekly-skill/src/reproduce.py --stage prepare --input /input --out /app/output --work /app/work
   ```

   `constraints.slide_count` 与 `duration_min` 是硬约束；每页 `minutes` 之和必须等于预算（±5%）。

2. **写 deck spec（Agent 负责内容）**

   `work/deck.json`：每页 `claim`、`bullets`（≤3 条、每条 ≤2 行）、`evidence.quote`（逐字）、
   `evidence.figure`（`Fig. 3B` / `Table 1`，必须真实存在）、`notes`（讲稿，别复读页面）、`minutes`。

3. **生成并自检**

   ```bash
   python3 /skills/weekly-skill/src/reproduce.py --stage build --cim /app/work/deck.json \
       --input /input --out /app/output --work /app/work
   cat /app/output/selfcheck.md
   ```

4. **看预览再改**

   `previews/` 每页 PNG 是最终版式；改内容改 spec，改版式改 profile，不要手改 PPTX。

## 证据与图表规则

- `evidence.quote` 必须能在材料里逐字找到；图号（`Fig. 3B`）必须在该材料的图注里出现过。
- 数值、单位、分组、`P` 值原样搬运：`2.4-fold`、`P = 0.003`、`n = 3 donors`。
- 示意图不能当实验数据用：机制图只讲关系，数值必须来自结果段。
- 别人的结果不能写成「我们」；材料没做的实验，写进 limitations，不要补。
- 讲稿与页面文字的 Jaccard 相似度 < 0.5（自检里会算）。

## Status 判定

| status | 什么时候 |
|---|---|
| `success` | 页数/时长符合约束、每页证据可重切、导出与备注检查全过 |
| `partial` | 页数或时长超限、某页证据缺失、备注复读、模板未套上 |
| `failed` | 材料无法解析或没有任何可用页 |

## 失败处理

| 情况 | 行为 |
|---|---|
| 模板 `.pptx` 缺失 | 用内置 16:9 母版，`uncertainty` 写明「no_template_supplied」 |
| 模板存在但占位符不足 | 继承 slide size 与主题色，正文用自建文本框，报告 `template` 限制 |
| 图号对不上 | 该页证据标 `figure_not_found`，`status=partial`，不猜编号 |
| 页数超限 | 按 claim 重要性截断，`uncertainty` 记录被删页 |
| 溢出版面 | 先缩字号到 `min_pt`，再砍 bullet，最后才缩文本框 |

## 自检

```bash
cat /app/output/selfcheck.md    # 期望 5/5 PASS：contract / evidence / structure / export / notes
```

## 限制（如实写）

自动生成的备注会优先核对主张所在段的范围限制、观测方式或结果。打开 PPTX 备注页和 `slide_evidence.json`，通过 `note_evidence` 的定位及字符区间回读原句。页数不足时，仅在已有证据的句界拆页。

- 预览 PNG 由**同一几何的矢量页**渲染，不是 PowerPoint 导出；环境里有 LibreOffice 时可以换，
  但渲染器会在 `result.json` 里注明，绝不冒充。
- 已验证：英文论文、10 页 / 12 分钟、单栏正文、内置母版。
- 未验证：超宽表格、公式图片化、非 16:9 的旧模板、双屏演示备注打印机版式。
- 不联网；不写 `--out` 与 `--work` 以外的路径。

## A/B 与复用

- `docs/ab.md`：BASE（把论文按句子切块贴页）与本 Skill 的对照，指标从产物算。
- `examples/`：自建同构示例（`case.json` + `task.md` + `material.md` + `model.example.json`）。

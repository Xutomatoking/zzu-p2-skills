# p6-paper-to-ppt

**仓库目录** [`p6-paper-to-ppt/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p6-paper-to-ppt)

**入口文件** [`p6-paper-to-ppt/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p6-paper-to-ppt/SKILL.md)

论文转学术 PPT Skill：一页一主张，一页一证据，产出可编辑 PPTX + 矢量 PDF + 每页 PNG + 讲稿 + 页级证据表。

## 依赖

- Python 3.10+
- `python-pptx`（生成可编辑 deck、写备注、回读校验）
- `PyMuPDF`（矢量页 → PDF / PNG）
- Pillow（文本度量、拼版预览，运行示例 make_charts.py 时请用 10.1 或更高版本）
- `lxml`

```bash
pip install python-pptx pymupdf pillow lxml
```

按宿主环境发现字体。带模板任务需要 Microsoft PowerPoint 或 LibreOffice 进行原生导出，见 `template_report.json` 中的 `render`。缺少可用的 Office 渲染器时，仅提供简化预览并标注部分交付。

## 快速开始

```bash
python3 src/reproduce.py --stage prepare --input /input --out /app/output --work /app/work
# Agent 写 /app/work/deck.json（claim / bullets / evidence / notes / minutes）
python3 src/reproduce.py --stage build --cim /app/work/deck.json \
    --input /input --out /app/output --work /app/work
cat /app/output/selfcheck.md
```

## 输出

| 文件 | 说明 |
|---|---|
| `deck.pptx` | 16:9、真文本框、真备注；有模板时继承其尺寸与主题 |
| `deck.pdf` | 与 PPTX 同几何的矢量导出（每页一页） |
| `previews/slide-*.png` | 每页 150 dpi 预览 |
| `contact-sheet.png` | 全部页面拼版，评审一眼看完整 deck |
| `slide_evidence.json` | 每页 claim → quote → locator → figure |
| `required_figures.json` | 指定原图表时记录请求编号、展示页和缺项 |
| `paper_scope.json` | 记录识别出的样本、适用范围、主要比较区间在正文或备注中的位置，以及区间归属疑点 |
| `pdf_figure_audit.json` | 使用 PDF 原图时核对裁剪范围、源图与 PPTX 像素、导出位置和外观 |
| `speakers_notes.md` / `outline.md` | 讲稿 / 页序与分钟数 |
| `selfcheck.json` / `.md` | 五块自检 |

## 目录

```
SKILL.md              触发词、流程、失败处理
SUBMISSION.md         好任务 / 好作品 / 好效果（含 A/B 表）
docs/method.md        内核方法
docs/ab.md            BASE（按句切块）vs SKILL 的指标表
examples/             自建同构示例
kernel/               解析、版面、PPTX/PDF/PNG、校验
profiles/             本题参数（16:9、字号、配色、页脚）
schema/               result.json 的 JSON Schema
```

## 例子（示例，不是正式结果）

`examples/material.md` + `examples/model.example.json` 组成 10 页 / 12 分钟的组会 deck：
第 4 页嵌入由同一内核渲染的通路示意图，其余页为「主张 + 3 条要点 + 右侧证据卡」，
`selfcheck.md` 应为 5/5 PASS。

## 边界

- 预览 PNG 从交付的 PDF 逐页生成。没有指定模板时使用内置画布并直接绘制 PDF。
- `constraints.required_figures` 接受图表编号数组。表格有文字层且行列清楚时可保留单元格定位并提取一行可编辑文本。图内读数、复杂表头与自动匹配的指标行请对照原文人工确认。
- 模板只给母版时，继承尺寸与主题色，正文用自建文本框，并在 `uncertainty` 写明。
- 不联网；不写 `--out` / `--work` 以外的路径。


## 独立回读示例

在包根目录执行 `python -B examples/check_roundtrip.py ../local-check`，传入尚未创建的输出目录。脚本自行构造合成材料，运行正式入口并检查原始输入摘要、原生 PPTX 和实际导出 PDF。各子目录的 `checks.json` 保存逐项判定，`out/` 保留成品。需要可用的 PowerPoint 或 LibreOffice。仅供本地功能复测。

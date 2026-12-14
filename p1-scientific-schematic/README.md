# p1-scientific-schematic

**仓库目录** [`p1-scientific-schematic/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p1-scientific-schematic)

**入口文件** [`p1-scientific-schematic/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p1-scientific-schematic/SKILL.md)

科研示意图 Skill：从材料生成**可编辑**图稿（SVG）+ 矢量导出（PDF）+ 600 dpi 位图（PNG/TIFF），
每个图元都能回到原文的 locator 与逐字引文。

## 依赖

- Python 3.10+
- `PyMuPDF`（PDF 读写、字体嵌入、位图导出）
- `Pillow`（文本度量、TIFF、拼版预览）
- `lxml`（SVG 结构自检）
- 可选：`python-docx` / `openpyxl`（读 docx/xlsx 材料）

```bash
pip install pymupdf pillow lxml python-docx openpyxl
```

字体：不打包字体文件（比赛规定只收文本）。内核会按
`Noto Sans CJK SC / Source Han Sans SC / Microsoft YaHei / SimHei / DejaVu Sans` 顺序发现宿主字体，
实际使用的字体写进 `output/fonts.json`；找不到中文字体时会在 `uncertainty` 标注风险。

## 快速开始

```bash
# 1) 看材料、拿契约字段、生成 CIM 草稿
python3 src/reproduce.py --stage prepare --input /input --out /app/output --work /app/work

# 2) Agent 按 docs/method.md §3 写 /app/work/cim.json

# 3) 出图 + 自检
python3 src/reproduce.py --stage build --cim /app/work/cim.json \
    --input /input --out /app/output --work /app/work

# 4) 看结果
cat /app/output/selfcheck.md
ls /app/output    # figure.svg / figure.pdf / figure.png / figure.tiff / provenance.json / result.json
```

## 输出

| 文件 | 说明 |
|---|---|
| `result.json` | `output_contract` 全字段 + `status` + `artifacts` + `export_checks` + `qa` + `uncertainty` |
| `figure.svg` | 可编辑源文件：真 `<text>`、`data-el` 稳定 id、`data-cim` 模型指针、按图层分组 |
| `figure.pdf` | 矢量、字体嵌入并子集化、文字可复制 |
| `figure.png` / `.tiff` | 600 dpi、RGB、TIFF 用 LZW |
| `provenance.json` | 图元 → locator / quote / 是否重切通过 |
| `elements.md` | 人读的元素—证据表 |
| `selfcheck.json` / `.md` | 六块自检 |

## 目录

```
SKILL.md              触发词、流程、失败处理
SUBMISSION.md         好任务 / 好作品 / 好效果（含 A/B 表）
docs/method.md        内核方法：CIM、布局、渲染、证据、指标
docs/ab.md            同 fixture 的 BASE vs SKILL 指标表
examples/             自建同构示例（case.json / task.md / material.md / model.example.json）
kernel/               材料解析、内容模型、布局、四端渲染、自检
profiles/             本题参数（画布/字号/线宽/配色/布局/导出）
schema/               result.json 的 JSON Schema
```

## 例子（示例，不是正式结果）

`examples/material.md` 是一段自建的 HIF-1α / VHL 负反馈材料，`examples/model.example.json` 是对应的
CIM。把两者放进一个目录跑第 1、3 步，会得到双面板示意图（A 常氧降解 / B 缺氧反馈），
`selfcheck.md` 应为 6/6 PASS。

## 边界

- 语义抽取的上限由 Agent 决定；脚本只做确定性规则、校验与渲染。
- 只写 `--out` / `--work` 下的路径；不联网。
- CMYK 未做真转换；期刊要求 CMYK 时会在 `uncertainty` 标 `not_converted`。

## 在已有工程图上修订

收到带图层的 SVG 和勘误时，先在原图定位需改的连线、读数或图注。按材料确认流向、单位和读数精度。每次修改选择一个唯一节点，记录一个字段的旧值、新值及它的证据键。一个字段有多个匹配项或原值不符时，核对原稿版本。

在 case.json 的 svg_revision 对象中写入 source 与 plan 两个相对路径；计划中的 evidence 使用 UTF-8 材料文件、从 1 起算的行号、逐字引文。图元可按 id、data-el、单一文本或标签和属性定位。路径方向的修改还须在图面确认箭头位于正确端点。两种工单均从 src/reproduce.py 进入。

本包附带换热回路原图与两处勘误，可运行以下命令检查实物。新版沿用原图的图层、尺寸与单位，edit_log.json 保存原图与输出的 SHA-256 和字段逆改核验，provenance.json 按图元列出证据。输入 PNG、截图或 PDF 时仍需按材料重建并说明重建范围。

```bash
python src/reproduce.py --input examples/revision --out output-revision --work work-revision
```

已有图的矢量导出使用本机 librsvg、CairoSVG 或 Chromium。渲染器缺失或启动失败会保留修订 SVG 和引文，result.json 以 partial 记录缺失的导出件。

## 补充核查范围

修订原图时，如果单个矩形内只有分行的普通文字，且左对齐 Arial 或 Helvetica 英文新标签会越过右侧，程序尝试在保留字号和纵坐标的前提下左移，自动变动的 x 另列入 edit_log.json，可随原改动还原。显式指定 x、复杂样式、面板内同排邻字、变换等情形不做此调整。请结合 PDF 和原图核对位置。

若原图含不重叠的多个矩形面板，并按面板分组，修订器会检查目标基线对应的唯一背景矩形、同组邻字及圆形和简单水平垂直刻度，再尝试在本面板内横移长标签。无法解析的图元、复杂变换或重叠背景不自动移位。明确标为凸、凹的透镜分别用中厚、边厚的轮廓表达。形状为示意，曲率不由焦距反推。

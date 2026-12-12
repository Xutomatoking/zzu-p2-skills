---
name: scientific-schematic-editable
description: Turn a source paper or figure legend into an editable relationship schematic (SVG + vector PDF + 600 dpi PNG/TIFF) where every entity, relation direction and number is anchored to a quotable span of the source. Use for 科研示意图、机制图、流程图、通路图、实验流程、结构关系图、可编辑图稿、期刊导出检查, or when a case asks for a figure source file plus exports that a reviewer can verify. Does not decide activation-versus-inhibition polarity and does not own compartment semantics - use the pathway skill for that.
---

# 科研示意图：从材料到可编辑图稿，再到过检导出件

**做什么**：`/input` 里的材料（PDF/DOCX/Markdown/CSV）→ 可编辑 SVG + 矢量 PDF + 600 dpi PNG/TIFF，
同时给出一份「每个图元 → 原文 locator + 逐字引文」的溯源表和一份机器自检报告。

**一条命令**：

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

**产出**：`result.json`（案例 `output_contract` 全字段 + `status` + `uncertainty` + `change_log`）、
`figure.svg`（真文字、每图元带 `data-el` / `data-cim`）、`figure.pdf`（字体嵌入）、`figure.png`
（600 dpi）、`figure.tiff`、`provenance.json`、`elements.md`、`selfcheck.json` / `selfcheck.md`。

**三条硬规则**：

1. 图上每个实体、每条关系、每个数值，都必须有一条能回原文**逐字重切**的引文；切不出来就降级，不许当事实。
2. 原句明确表示某项机制尚未确定时，用虚线和问号表示。其余缺少依据的候选及引文列入 `uncertainty`。
3. 输入坏了、字段缺了、字体没了，都要写清原因并给出 `partial` / `failed`，**永不异常退出**。

---

## When to use

用在「把文字/图注里的结构与关系画成图」的题目：科研示意图、机制图、通路图、实验装置与
技术路线图、图形摘要的可编辑版本。输入通常是一篇论文或一段图注，加上画布/期刊/导出约束。

**不适用**：纯统计图表的数值计算（那是数据图题）、海报版式设计、插画美化、论文正文写作。

## Inputs

| 输入 | 必需 | 说明 |
|---|---|---|
| `/input/case.json` | 是 | `case_id`、`output_contract`（字段名一字不差平铺）、`constraints`（画布 mm、dpi、格式、期刊） |
| `/input/task.md` | 是 | 人读的任务说明 |
| 材料文件 | 是 | PDF / DOCX / Markdown / CSV / JATS；PDF 每页切成段落块，每块有 locator |
| `--cim`（可选） | 否 | Agent 写好的内容模型；不给时用确定性规则抽取 |

## Outputs

| 文件 | 内容 | 为什么重要 |
|---|---|---|
| `result.json` | 契约字段 + `artifacts` + `export_checks` + `qa` + `sources` + `uncertainty` | 评测直接读这个 |
| `figure.svg` | 分层、可选文字、每元素 `data-el`（稳定 id）与 `data-cim`（内容模型指针） | 可编辑性 5 分 |
| `figure.pdf` | 矢量、字体嵌入并子集化、文字可提取 | 期刊导出要求 |
| `figure.png` / `.tiff` | 600 dpi、RGB、LZW（TIFF） | 投稿与预览 |
| `provenance.json` | 元素 → locator / quote / 是否重切通过 | 可核验性 5 分 |
| `elements.md` | 人读的元素—证据表 | 评委快速核对 |
| `selfcheck.json` / `.md` | 五块自检（契约/证据/模型/几何/导出） | 不许凭感觉交 |

## Pipeline（每步都有可复制的命令）

1. **看材料与契约**

   ```bash
   python3 /skills/weekly-skill/src/reproduce.py --stage prepare --input /input --out /app/output --work /app/work
   ```

   产出 `work/materials.json`（每段 locator、页码、字符数）、`work/cim_draft.md`（草稿实体/关系）、
   `output/prepare.json`（契约字段清单）。先确认 `output_contract` 的字段名，后面要一字不差地平铺。

2. **写内容模型（这一步由 Agent 完成，脚本不猜语义）**

   按 `docs/method.md` §3 的字段写 `work/cim.json`：实体（label/kind/zone）、关系
   （src/dst/type/evidence.quote）、数值（value/unit）、未确定连接（unknown）。
   只提交原句明确支持的主谓宾关系，按被动句的施事校正方向。实体须有名称特征且至少出现两次。
   允许的机制动词见 `docs/method.md` §3。证据不足的候选保留引文，写入 `uncertainty`。

3. **出图并自检**

   ```bash
   python3 /skills/weekly-skill/src/reproduce.py --stage build --cim /app/work/cim.json \
       --input /input --out /app/output --work /app/work
   ```

4. **读自检，不改图先改模型**

   ```bash
   cat /app/output/selfcheck.md
   ```

   `geometry` / `export` 失败优先改 `profile` 参数或模型（节点太多、标签太长），
   不要手改 SVG——下次重建会覆盖。

## 证据规则

- 引文只从材料**切片**，不改标点、不加省略号；`quote` 必须在某个 locator 的块文本里逐字出现。
- 关系方向以材料句子为准：`A 抑制 B` 不能画成 `B 抑制 A`；被动句（`X is bound by Y`）方向是 `Y → X`。
- 数值与单位一起引：`2.4-fold`、`P = 0.003`、`24 h`、`1% O2`；单位不许「顺手统一」。
- 仅当同一句同时指出两个端点、机制动词和未确定表述时，绘制未定连接。
- 没有页码就用段落 locator（`S1:p3#para07`），不许编页码。

## Status 判定

| status | 什么时候 |
|---|---|
| `success` | 契约全字段有值、证据 100% 重切通过、几何与导出全过 |
| `partial` | 主体完成，但有字段/证据/几何/导出缺口，已在 `uncertainty` 写清 |
| `failed` | 输入无法解析（空目录、损坏 PDF、无文字层），说明原因与人工接管点 |
| `refused` | 请求超出材料范围（要求补造数据/引用） |

## 失败处理

| 输入异常 | 行为 |
|---|---|
| 无文字层 / 扫描件 | 标 `no_text_layer`，输出 `failed` 或 `partial`，绝不臆造实体 |
| 字段名不认识 | 关键词表兜底 + 通用 handler，仍写满该字段并在 `_contract_report` 标 `fallback` |
| 实体太多 / 标签太长 | 先降字号到 `min_pt`，再减少 `max_entities`，仍放不下就报 `geometry` 失败 |
| 宿主无中文字体 | `fonts.json` 记录实际字体；中文标签有风险时写进 `uncertainty` |
| PDF 导出失败 | 保留 SVG/PNG，`export_checks` 标失败，`status=partial` |

## 自检

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /tmp/check --work /tmp/checkwork
cat /tmp/check/selfcheck.md     # 期望 6/6 PASS
```

自检不过不许交。五块里任何一块红，`status` 至少是 `partial`。

## 限制（如实写）

- 语义抽取的**上限由 Agent 决定**：脚本只做确定性规则与校验，不代替领域判断。
- 已验证：英文论文 PDF / Markdown、双面板机制图、≤14 实体、≤20 关系、180×120 mm 画布。
- 未验证：中文正文 PDF 的断行、跨页表格、手绘草图输入、>20 实体的稠密网络。
- 不联网、不装包；只写 `--out` 与 `--work` 下的路径。

## A/B 与复用

- `docs/ab.md` 是同一 fixture 上 BASE（关掉模型/证据/避让/矢量导出）与本 Skill 的逐项对照，
  指标由 `kernel/ab.py` 从产物里算，不看自述。
- `examples/` 是**自建同构示例**（不是官方案例）：`case.json` + `task.md` + `material.md` +
  `model.example.json`（Agent 写好的 CIM 样例）。


## 在已有工程图上修订

收到带图层的 SVG 和勘误时，先在原图定位需改的连线、读数或图注。按材料确认流向、单位和读数精度。每次修改选择一个唯一节点，记录一个字段的旧值、新值及它的证据键。一个字段有多个匹配项或原值不符时，核对原稿版本。

在 case.json 的 svg_revision 对象中写入 source 与 plan 两个相对路径；计划中的 evidence 使用 UTF-8 材料文件、从 1 起算的行号、逐字引文。图元可按 id、data-el、单一文本或标签和属性定位。路径方向的修改还须在图面确认箭头位于正确端点。两种工单均从 src/reproduce.py 进入。

本包附带换热回路原图与两处勘误，可运行以下命令检查实物。新版沿用原图的图层、尺寸与单位，edit_log.json 保存原图与输出的 SHA-256 和字段逆改核验，provenance.json 按图元列出证据。输入 PNG、截图或 PDF 时仍需按材料重建并说明重建范围。

```bash
python src/reproduce.py --input examples/revision --out output-revision --work work-revision
```

已有图的矢量导出使用本机 librsvg、CairoSVG 或 Chromium。渲染器缺失或启动失败会保留修订 SVG 和引文，result.json 以 partial 记录缺失的导出件。

勘误要求互换两个标签时，两个选择器均使用原图上的文字；两处旧值在改写前一并定位。绘图或修订箭头时，最终 SVG 中每个本地箭头引用都须指向唯一的 SVG marker。通过这一检查后仍需在导出预览中核对箭头方向。

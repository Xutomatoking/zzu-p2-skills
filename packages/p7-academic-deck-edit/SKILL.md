---
name: p7-academic-deck-edit
description: 在收到现有学术 PPTX 和逐页修改要求时使用。按原页标识缩短主张、替换指定的内嵌图片或图号、调整强调和页序，回读媒体摘要与原页记录。
---

# 学术幻灯片增量编辑

读取 `case.json` 的 `constraints.source_deck`、证据材料和 `task.md`。使用 python-pptx 的 `slide.slide_id` 定位原页，读取形状名称和原文字。即使页面移动，后续指令仍按同一 ID 定位。

在 `case.edits` 或传给 `--cim` 的 JSON 的 `edits` 数组中按顺序写操作。缩短标题用 `shorten`，更换图号用 `replace_figure`，两者均提供原 `text`、`replacement` 和 `slide_id`。局部加粗用 `emphasis` 和原文字。若文字在多处出现，增加 `shape` 指定形状名称。整组调序用 `reorder` 和包含全部原页 ID 的 `order`。示例见 [编辑工单](examples/case.json)。

要更新图片本身，请在 `replace_figure` 中提供输入目录内的 `image` 相对路径，用 `picture_shape` 或 `picture_id` 唯一定位原图。下例只换图，也可同时填写原图号 `text` 和新图号 `replacement` 来更新正文。目标图片在原图框中沿用原裁剪、位置和层级；同页或其他页复用同一旧图的对象保留原媒体。外链图及含备用图层的对象会报告定位冲突。

组合图形里的文字按子形状名称定位。编辑原生表格时，`shape` 填表格名称；同一表格内有相同文字时，加上 `"cell":[行号,列号]`，从 1 起算。合并单元格使用左上角坐标。

```json
{"op":"replace_figure","slide_id":257,"picture_shape":"Result trace","image":"revised.png"}
```

为每页在 `case.slide_evidence` 中用字符串页 ID 映射到支持修改后主张的 `quote`，可附 `locator` 和 `figure`。缺省时脚本尝试匹配原页标题或正文。把输出写到独立目录。回读 `edit_log.json` 的 `slides` 核对页序，在 `picture_replacements` 核对图片形状 ID、新旧关系 ID 和媒体 SHA-256。逐页哈希覆盖页与备注 XML、页面直接关系的 ID 和类型、外链目标和内嵌图字节。默认保留原排版，明确需要重新布局简单双文本页时可设 `constraints.reflow=true`。

```bash
python3 /skills/weekly-skill/src/reproduce.py --input /input --out /app/output --work /app/work
```

[示例与复现步骤](examples/README.md) · [实测指标](docs/ab.md)

`edit_log.json` 的页标识与修改前后哈希可核验未指定页面是否保留。

核对输出 PDF 的 `export_checks.pdf.fidelity`。原生办公软件完成转换时为 `native`，PNG 从同一 PDF 逐页生成。缺少可用渲染器时为 `limited_preview`，结果标记为 `partial`。

## 失败处理

| 状态与原因 | 处理 |
|---|---|
| `partial` · `missing_input:starting_deck` | 当前输出为基础幻灯片。提供原稿，并核对 `constraints.source_deck`。 |
| `failed` · `no_readable_material` | 输入目录缺少可引用的正文或数据行。检查文件内容及文字层。 |

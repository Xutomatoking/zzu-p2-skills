# 内核方法（sci-core）

这份文档是 `kernel/` 的设计说明，也是审阅者判断「为什么这图是对的」的依据。
一句话：**模型先行、量字先行、一次布局、四端同坐标、证据重切、失败即降级。**

---

## 1. 坐标与单位

- 内部唯一单位是 **pt**（1/72 inch），y 轴向下。
- 画布由 profile 给 mm，进门就换成 pt；SVG 用 `width="180mm" viewBox="0 0 510.24 340.16"`，
  字体与线宽因此与 PDF/PNG 完全一致。
- 文本度量用 Pillow 在 8× 尺寸测，再除回去：布局阶段就知道每行占多宽，
  所以换行、缩字号、避让都在写文件之前决定，渲染器不许二次回流。

## 2. 材料与 locator

| 格式 | 切块方式 | locator 形态 |
|---|---|---|
| PDF | 每页取文本块 → 按列/字号/行距合并成段落 | `S1:p3#para07` |
| DOCX | 段落 + 表格 | `S1:p1#b03` / `S1:p1#t1` |
| CSV/XLSX | 行 | `S1:r04` / `S1:sh1#r04` |
| Markdown/TXT | 空行分段 | `S1:p1#b02` |
| JATS/XML | `p/title/abstract/caption/td` | `S1:p1#b11` |

`quote` 必须落在**某一个 locator 的块文本**里，字符区间零基、左闭右开。
`evidence.verify()` 只做一件事：`block_text[start:end] == quote`，不等就失败。
PDF 按行切块会让一句话跨块，所以合并步骤带 `source_blocks` 保留原始块 id，便于回查几何位置。

## 3. 内容模型 CIM

```jsonc
{
  "zones":    [{"id": "cytosol", "label": "Cytosol"}],
  "entities": [{"id": "E1", "label": "HIF-1alpha", "kind": "transcription_factor",
                "zone": "cytosol", "source": {"locator": "...", "quote": "..."}}],
  "relations":[{"id": "R1", "src": "E1", "dst": "E2", "type": "activates", "confidence": "verified",
                "evidence": {"locator": "...", "quote": "..."}}],
  "numerics": [{"id": "N1", "value": "2.4", "unit": "fold", "entity": "E5",
                "source": {"locator": "...", "quote": "..."}}],
  "unknown":  [{"id": "U1", "from": "E7", "to": "E1", "reason": "...",
                "evidence": {"quote": "..."}}]
}
```

P1、P3 的规则提取器选取正文中至少出现两次的命名实体，标签限单行、最多 40 个字符。作者提供的普通名称也须重复出现，并有可核验的实体引文。

实线表示已验证关系（`verified`）。内核在原句中核对施事、受事、机制及方向，并按关系类型绘制线端。可识别主动句、带 by 的被动句、activation of Y by X 等名词结构，以及羟化、泛素化、切割、二聚、乙酰化、甲基化、连接、共定位、共沉淀和形成复合物等机制。明确受编号条件约束的关系在图中保留条件。

带问号的开放虚线箭头表示推断关系（`inferred`）。同一段连续引文须涵盖两个端点及关系线索，跨度最多为相邻两句。原文只支持共现，机制和方向仍待确认。每条虚线在 `uncertainty` 中有对应的 `relation_inferred` 记录。缺少引文、端点或关系依据的候选记为 `relation_not_grounded`。列举词本身不能作为机制依据。

作者可显式指定 `confidence`。内核复核每条提议，保留作者的推断标记，并在依据不足时降级或剔除。结果的 `qa.relations_verified` 和 `qa.relations_inferred` 分别统计两类关系。关系图没有获准关系时返回 `partial` 和 `semantic_incomplete`。

三种生产者：`extract_rules`（确定性规则）、`work/cim.json`（Agent 写）、`naive`（BASE 对照臂）。
三者都过同一套 `validate()` 与 `evidence.coverage()`。

## 4. 布局

各 profile 用 `layout.grammar` 选择布局。

- **lanes**：区室横带 × 关系方向分列。列由 DAG 最长路径算；环路通过
  「按材料出现顺序判定哪条边是反馈」来打断（叙事顺序反着走的那条边画成回路）。
  列宽按量出来的文字宽，剩余宽度均摊到列间距，所以图会铺满画布而不是挤在左边。
- **grid**：BASE 对照臂用的朴素栅格（固定盒子、不量字、不避让），故意的。
- **axes** 将每条数据记录绑定到一根柱。颜色取自条件列，纵轴范围按均值与标准差计算，样本量与 P 值保留源表精度。表头由 profile 的 `columns` 映射，证据引文保留 CSV 记录的原始分隔符和引号。
- **sequence** 按材料中的步骤号排序，校验从 1 起连续。实线实心箭头传递物料，`signal` 关系用虚线开放箭头传递信号。
- **three_act** 将实体排入问题、方法、结果三列。同一列可以并列放置比较对象，最后汇入一条结果。示例画布在 150 dpi 下输出 1200 × 675 像素。

质量闸门（`layout.geometry_qa`）：节点两两重叠、文字溢出、越界、越出区室带、
边线交叉数、最终最小字号。任何一项超阈值 → `partial`。

## 5. 四端渲染（同一份坐标）

| 端 | 实现 | 关键点 |
|---|---|---|
| SVG | 手写序列化 | 真 `<text>`、`data-el` / `data-cim`、按图层 `<g>`、无位图 |
| PDF | PyMuPDF | 字体文件嵌入 + `subset_fonts()`（12 MB → 50 KB），写后**抽文字回验** |
| PNG/TIFF | 从 PDF 光栅化 | PNG 与 PDF 不可能不一致；TIFF 用 LZW；DPI 写进元数据 |
| PPTX | python-pptx | 真文本框 + 真备注；按模板继承尺寸/主题；写完回读校验 |

Deck 的页面本身也是同一份 item 列表：幻灯片里的通路示意条是**矢量嵌入**，不是贴图。

## 6. 导出检查（`exportcheck.py`）

- SVG：`<text>` 数量 == 预期、无 `<image>`、每个元素有 `data-el`、≥3 个图层组。
- PDF：页尺寸 == 画布、字体全部嵌入、文字可提取、**标签 token 存活率**（PDF 里抽出来的词
  与场景里的词比对，抓「文字变曲线」这类事故）。
- PNG/TIFF：dpi ≥ 目标、RGB、宽度下限；TIFF 还要无损压缩。
- 全局：最小线宽 ≥ 0.25 pt（印刷下限）。

## 7. 自检的六块（figure）/ 五块（deck）

| 块 | 判据 | 失败后果 |
|---|---|---|
| contract | 契约字段全有值，`fallback` 计数透明 | `partial` |
| evidence | 引文重切 100% 通过 | `partial` |
| cim | 关系端点存在、类型合法、数值有单位 | `partial` |
| geometry | 重叠/溢出/越界/字号/交叉 | `partial` |
| export | 上述导出检查全过 | `partial` |
| determinism | 同输入重建坐标逐字节一致 | 失败即视为不稳定 |
| （deck）structure | 页数/时长/每页主张 | `partial` |
| （deck）notes | 讲稿与页面 Jaccard < 0.5 | 非阻断，扣体验分 |

`status` 只在全部达标时是 `success`；输入不可解析是 `failed`；越权或要求补造是 `refused`。

## 8. 指标（A/B 用，`ab.py`）

`contract_coverage / traceability / entity_recall / relation_precision / relation_recall /
numeric_fidelity / geometry_defects / export_passed / editable_ratio / runtime_s /
manual_fixes`；deck 另有 `slide_evidence / structure_ok / must_cite_hit`。
`manual_fixes` 是「人还要动手改几次」的代理指标：缺实体 + 错关系 + 几何缺陷 + 导出失败 +
溯源缺失，逐项计数。

## 9. 字体

包里不带字体（规则只收文本）。发现顺序：Noto Sans CJK SC → Source Han Sans SC →
Microsoft YaHei → SimHei → PingFang → WenQuanYi，拉丁走 Arial/DejaVu。
`fonts.json` 记录实际路径与覆盖探测结果；CJK 缺字形时 `uncertainty` 写 `cjk_labels_risk`。

## 10. 已知边界

- 语义判断由 Agent 负责：规则抽取用来兜底与做对照，不是替代领域知识。
- 复杂表格、跨页图注、双栏混排的段落合并仍可能漏句，`sources` 与 `warnings` 会体现。
- CMYK 未做真转换（需要 ICC），需要时标 `not_converted` 而不是假装合规。
- 预览走自绘渲染；LibreOffice 存在时可切换，但渲染器字段如实记录。

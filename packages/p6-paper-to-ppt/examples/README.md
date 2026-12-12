# 示例（自建同构 fixture，非官方案例）

本目录说明接口与完整流程，不是官方固定案例，也不是正式答案。

## 文件

| 文件 | 说明 |
|---|---|
| `case.json` | `output_contract`（页面大纲/每页主张/图表引用/讲稿备注/导出与渲染检查/来源与定位）+ 约束（10 页、12 分钟、16:9、无模板） |
| `task.md` | 人读工单 |
| `material.md` | 材料（与示意图题同一份，含 Figure 3 图注、2.4-fold、P = 0.003、「未确定」表述） |
| `model.example.json` | Agent 写好的 deck spec：10 页，每页 claim / bullets / evidence / notes / minutes |

## 跑一遍

```bash
mkdir -p /tmp/ex6 && cp examples/case.json examples/task.md examples/material.md /tmp/ex6/
python3 src/reproduce.py --input /tmp/ex6 --out /tmp/ex6out --work /tmp/ex6work \
    --cim examples/model.example.json
cat /tmp/ex6out/selfcheck.md      # 期望 5/5 PASS
```

## 预期结果（示例，不是评测结果）

- 10 页 / 12.0 分钟；每页一个可反驳的主张，右侧一张证据卡（引文 + 图号 + locator）。
- 第 4 页嵌入同一内核渲染的通路示意条（矢量，不是贴图）。
- `deck.pptx` 每个文本都是真文本框、每页有真备注；`deck.pdf` 10 页、16:9。
- `previews/` 每页一张 PNG，`contact-sheet.png` 一屏看全。
- `slide_evidence.json` 的每条 `quote` 都能在 `material.md` 里逐字找到。

若宿主没有 LibreOffice，预览由同几何矢量页渲染（`result.json` 会注明），这是**如实标注**的降级，
不是冒充 PowerPoint 导出。

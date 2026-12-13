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

- 主讲 10 页，预算 12 分钟，逐页保留原文定位与备注。
- 文字材料仅含图注，遇到缺少原图的引用，核对 `result.json` 的不确定性记录。
- 发布前在演示软件内检查模板背景和字体。这里的 PDF 与 PNG 来自共用版面。

## 独立图文件与 4:3 模板

以下脚本需要 Pillow 10.1 或以上版本和 python-pptx。脚本生成五段说明、两个带单位的合成观测图、4:3 模板和含图号与校验值的输入文件。可在生成时追加 `--template your.pptx` 使用自己的模板。选择未用过的空目录。

```bash
python3 examples/make_charts.py /tmp/junction-demo
python3 src/reproduce.py --input /tmp/junction-demo --work /tmp/junction-work --out /tmp/junction-output
cat /tmp/junction-output/figure_audit.json
```

在第三页核对等待秒数，在第四页核对步行距离。两页图片应保留原始字节、比例和四边，页内文本可独立编辑。用相同路径置换任意一幅图而不更新校验值，改用新的工作和输出目录复跑。预期对应图片被拒绝，状态为 partial。模拟研究仅用于核验流程。

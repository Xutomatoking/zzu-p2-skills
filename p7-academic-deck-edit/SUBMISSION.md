# 学术幻灯片增量编辑

**仓库目录** [`p7-academic-deck-edit/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p7-academic-deck-edit)

**入口文件** [`p7-academic-deck-edit/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p7-academic-deck-edit/SKILL.md)

## 好任务

同事只要求改动几处文字和页序，审阅者需要逐页确认其他内容得到保留。

## 好作品

交付修改后的原稿、原页 ID、操作记录与保存后重算的结构哈希。文本替换保留匹配区外的字体与样式。 从包根目录运行下列命令。

```bash
python src/reproduce.py --input /input --out /app/output --work /app/work
```

主要交付物为 `deck.pptx` 和 `edit_log.json`。示例的输入准备步骤见 [复现说明](examples/README.md)。

## 好效果

在同一自建示例上，BASE 与默认规则组的逐页引文重切覆盖率分别为 0.000 和 1.000。满足的原稿编辑指令数分别为 2 和 4。按缺项计算的人工返修动作数分别为 8 和 0。这项代理计数未进行人工计时。[A/B 实测记录](docs/ab.md)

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

在同一自建示例上，关闭部分功能的本地对照组与默认规则组的逐页引文重切覆盖率分别为 0.000 和 1.000。满足的原稿编辑指令数分别为 2 和 4。按规则计数的待复核项分别为 8 和 0。这些数字仅用于本地功能对照，未测人工工时或平台基础 Agent。[A/B 实测记录](docs/ab.md)

同一份三页原稿缩写两段并交换前两页。上次提交版和本版均写入目标文字。上次提交版丢失两处局部链接和强调，本版两处均保持原锚文本、链接、粗斜体。备注跟随原页，未指定页的结构哈希不变。 运行 `python -B examples/check_roundtrip.py ../local-check` 可复核当前版本的自建工单。上述对照使用同输入和 Microsoft PowerPoint，未使用官方案例，不能换算为正式得分或人力节省。

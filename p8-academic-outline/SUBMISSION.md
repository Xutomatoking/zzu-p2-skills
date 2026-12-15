# 学术汇报内容组织

**仓库目录** [`p8-academic-outline/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p8-academic-outline)

**入口文件** [`p8-academic-outline/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p8-academic-outline/SKILL.md)

## 好任务

面向管理委员会的短汇报需要在时限内讲清结论，并留下可查证的测量细节供提问时使用。

## 好作品

同时生成可讲的幻灯片和结构化提纲。备注逐页给出讲解目的与预计问题，备答单独保留引文和定位。 从包根目录运行下列命令。

```bash
python src/reproduce.py --input /input --out /app/output --work /app/work
```

主要交付物为 `deck.pptx` 和 `outline.json`。示例的输入准备步骤见 [复现说明](examples/README.md)。

## 好效果

在同一自建示例上，关闭部分功能的本地对照组与默认规则组的逐页引文重切覆盖率分别为 0.000 和 1.000。有定位引文的备答数分别为 0 和 2。按规则计数的待复核项分别为 7 和 0。这些数字仅用于本地功能对照，未测人工工时或平台基础 Agent。[A/B 实测记录](docs/ab.md)

同一份两文件汇报要求优先讲主要结果，探索性分析留待问答。上次提交版与本版均保留主线。上次提交版 5 页都使用空白版式，本版 5 页均采用指定命名版式并保留页脚。结果页回读了同源限制和区间图。新手册把实际页图、出典和单独备答集中到离线文件中。 运行 `python -B examples/check_roundtrip.py ../local-check` 可复核当前版本的自建工单。上述对照使用同输入和 Microsoft PowerPoint，未使用官方案例，不能换算为正式得分或人力节省。

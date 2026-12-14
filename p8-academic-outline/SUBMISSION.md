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

在同一自建示例上，BASE 与默认规则组的逐页引文重切覆盖率分别为 0.000 和 1.000。有定位引文的备答数分别为 0 和 2。按缺项计算的人工返修动作数分别为 7 和 0。这项代理计数未进行人工计时。[A/B 实测记录](docs/ab.md)

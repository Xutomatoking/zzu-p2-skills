# 学术幻灯片模板适配

**仓库目录** [`p9-academic-template/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p9-academic-template)

**入口文件** [`p9-academic-template/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p9-academic-template/SKILL.md)

## 好任务

将研究发现放入单位母版后，编辑者仍要能切换版式、使用主题字体，并找出哪些内容因缺少占位符而需要复核。

## 好作品

从模板新建正文页，保留尺寸与主题。逐页报告版式名、字体、强调色、已填与跳过的占位符，以及新增文本框的原因。 从包根目录运行下列命令。

```bash
python src/reproduce.py --input /input --out /app/output --work /app/work
```

主要交付物为 `deck.pptx` 和 `template_report.json`。示例的输入准备步骤见 [复现说明](examples/README.md)。

## 好效果

在同一自建示例上，BASE 与默认规则组的逐页引文重切覆盖率分别为 0.000 和 1.000。实际使用指定版式的页数分别为 1 和 3。按缺项计算的人工返修动作数分别为 7 和 0。这项代理计数未进行人工计时。[A/B 实测记录](docs/ab.md)

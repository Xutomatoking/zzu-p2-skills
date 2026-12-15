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

在同一自建示例上，关闭部分功能的本地对照组与默认规则组的逐页引文重切覆盖率分别为 0.000 和 1.000。实际使用指定版式的页数分别为 0 和 3。按规则计数的待复核项分别为 7 和 0。这些数字仅用于本地功能对照，未测人工工时或平台基础 Agent。[A/B 实测记录](docs/ab.md)

两份自建原稿在同一模板上复跑。上次提交版漏掉同页两幅对照图，还把两处上下标写成平字。本版恢复两幅原图的左右次序、媒体字节和完整边缘，保留另两页的上标与下标。在实际 PDF 中独立检查了图像边界与上下标基线。 运行 `python -B examples/check_roundtrip.py ../local-check` 可复核当前版本的自建工单。上述对照使用同输入和 Microsoft PowerPoint，未使用官方案例，不能换算为正式得分或人力节省。

在另一份四页合成原稿中，三张原生图表、三张表格与短说明同页。用 `python -B examples/check_data_migration.py ../data-check` 复测。逐页查看 `review/checks.json`、PPTX 和 PDF，核对原稿工作簿字节、工作表读数、图表缓存、表格单元格、来源链接和目标模板页脚。第四页的图表位与表格位次序和原稿相反，请核对对象是否随目标位换栏。

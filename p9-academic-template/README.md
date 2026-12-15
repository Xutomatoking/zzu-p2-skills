# 学术幻灯片模板适配

**仓库目录** [`p9-academic-template/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p9-academic-template)

**入口文件** [`p9-academic-template/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p9-academic-template/SKILL.md)

从 PPTX 或 POTX 模板新建正文页，保留尺寸、主题和母版图形。文字直接填入母版占位符，沿用其位置和样式。逐页报告所用版式、字体、强调色、占位符索引及回退原因。

题目编号为 `ppt-710fbc72`。运行需要 Python 3.10+、python-pptx、PyMuPDF、Pillow 和 lxml。

```bash
python src/reproduce.py --input /input --out /app/output --work /app/work
```

输入目录包含 `case.json`、`task.md`、引用材料及 PPTX 原件。输出包括 `deck.pptx`、`template_report.json`、逐页证据、讲稿与自检。PDF 由已安装的 PowerPoint 或 LibreOffice 从最终 PPTX 导出，PNG 逐页来自该 PDF。查看 result.json 的 export_checks.pdf.renderer 和 fidelity 可确认实际引擎。两种引擎均不可用时返回 partial，简化预览带有说明。

[示例命令](examples/README.md) · [输入字段](SKILL.md) · [A/B 实测](docs/ab.md)


## 独立回读示例

在包根目录执行 `python -B examples/check_roundtrip.py ../local-check`，传入尚未创建的输出目录。脚本自行构造合成材料，运行正式入口并检查原始输入摘要、原生 PPTX 和实际导出 PDF。各子目录的 `checks.json` 保存逐项判定，`out/` 保留成品。需要可用的 PowerPoint 或 LibreOffice。仅供本地功能复测。

带表格、原生图表及来源脚注的四页迁移可用 `python -B examples/check_data_migration.py ../data-check` 独立复测。打开 `review/out/deck.pptx` 和 `review/out/deck.pdf`，对照 `review/checks.json` 核对工作簿读数、表格、注释链接和实际占位符。

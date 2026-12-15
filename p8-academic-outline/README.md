# 学术汇报内容组织

**仓库目录** [`p8-academic-outline/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p8-academic-outline)

**入口文件** [`p8-academic-outline/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p8-academic-outline/SKILL.md)

同时生成可讲的幻灯片和结构化提纲。备注逐页给出讲解目的与预计问题，备答单独保留引文和定位。

题目编号为 `challenge-20870c35`。运行需要 Python 3.10+、python-pptx、PyMuPDF、Pillow 和 lxml。

```bash
python src/reproduce.py --input /input --out /app/output --work /app/work
```

输入目录包含 `case.json`、`task.md`、引用材料。输出包括 `deck.pptx`、`outline.json`、逐页证据、讲稿与自检。另有可离线计时和查询引文的 `presenter.html`。带模板时由 PowerPoint 或 LibreOffice 导出实际 PDF 并生成逐页 PNG，缺渲染器时标为部分完成。

[示例命令](examples/README.md) · [输入字段](SKILL.md) · [A/B 实测](docs/ab.md)

## 计时

生成后执行 `python src/pacing.py /app/output/outline.json`，逐页按回车计时。将末行两个字段放入 constraints 再生成，详见 [排练与控时](SKILL.md)。未计时时只估算主张朗读与换页用时。


## 独立回读示例

在包根目录执行 `python -B examples/check_roundtrip.py ../local-check`，传入尚未创建的输出目录。脚本自行构造合成材料，运行正式入口并检查原始输入摘要、原生 PPTX 和实际导出 PDF。各子目录的 `checks.json` 保存逐项判定，`out/` 保留成品。需要可用的 PowerPoint 或 LibreOffice。仅供本地功能复测。

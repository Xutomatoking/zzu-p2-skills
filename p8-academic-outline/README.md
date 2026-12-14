# 学术汇报内容组织

**仓库目录** [`p8-academic-outline/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p8-academic-outline)

**入口文件** [`p8-academic-outline/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p8-academic-outline/SKILL.md)

同时生成可讲的幻灯片和结构化提纲。备注逐页给出讲解目的与预计问题，备答单独保留引文和定位。

题目编号为 `challenge-20870c35`。运行需要 Python 3.10+、python-pptx、PyMuPDF、Pillow 和 lxml。

```bash
python src/reproduce.py --input /input --out /app/output --work /app/work
```

输入目录包含 `case.json`、`task.md`、引用材料。输出包括 `deck.pptx`、`outline.json`、逐页证据、讲稿与自检。PDF 和逐页 PNG 由共享内核按页面坐标绘制。

[示例命令](examples/README.md) · [输入字段](SKILL.md) · [A/B 实测](docs/ab.md)

## 计时

生成后执行 `python src/pacing.py /app/output/outline.json`，逐页按回车计时。将末行两个字段放入 constraints 再生成，详见 [排练与控时](SKILL.md)。未计时时只估算主张朗读与换页用时。

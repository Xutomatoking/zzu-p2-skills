# 学术幻灯片增量编辑

**仓库目录** [`p7-academic-deck-edit/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p7-academic-deck-edit)

**入口文件** [`p7-academic-deck-edit/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p7-academic-deck-edit/SKILL.md)

交付修改后的原稿、原页 ID、操作记录与保存后重算的结构哈希。文本替换保留匹配区外的字体与样式，图片替换默认清除旧裁剪，等比居中装入原图框，并记录实际媒体摘要。

题目编号为 `ppt-6ad93034`。运行需要 Python 3.10+、python-pptx、PyMuPDF、Pillow 和 lxml。

```bash
python src/reproduce.py --input /input --out /app/output --work /app/work
```

输入目录包含 `case.json`、`task.md`、引用材料、PPTX 原件及工单指定的新图。输出包括 `deck.pptx`、`edit_log.json`、逐页证据、讲稿与自检。PDF 由已安装的 PowerPoint 或 LibreOffice 从最终 PPTX 导出，PNG 逐页来自该 PDF。查看 result.json 的 export_checks.pdf.renderer 和 fidelity 可确认实际引擎。两种引擎均不可用时返回 partial，简化预览带有说明。

[示例命令](examples/README.md) · [输入字段](SKILL.md) · [A/B 实测](docs/ab.md)


## 独立回读示例

在包根目录执行 `python -B examples/check_roundtrip.py ../local-check`，传入尚未创建的输出目录。脚本自行构造合成材料，运行正式入口并检查原始输入摘要、原生 PPTX 和实际导出 PDF。各子目录的 `checks.json` 保存逐项判定，`out/` 保留成品。需要可用的 PowerPoint 或 LibreOffice。仅供本地功能复测。

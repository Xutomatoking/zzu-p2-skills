# 学术幻灯片模板适配示例

示例模板为 4∶3，标题使用 Georgia，正文使用 Arial。两页使用 Research finding，末页 Discussion 使用带标题和两个正文占位符的版式。 所有材料均为自建示例。

在包根目录执行以下命令。

```bash
python -c "import shutil; shutil.copytree('examples', 'demo-input', dirs_exist_ok=True)"
python demo-input/make_input.py demo-input
python src/reproduce.py --input demo-input --out demo-output --work demo-work
```

`demo-output/template_report.json` 保存专项结果。用 `slide_evidence.json` 核对主张和材料定位，运行状态见 `result.json`。

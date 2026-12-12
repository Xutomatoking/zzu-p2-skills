# 学术幻灯片增量编辑示例

照明试点原稿有 4 页。示例包含标题压缩、图号更正、局部加粗和页序调整。 所有材料均为自建示例。

在包根目录执行以下命令。

```bash
python -c "import shutil; shutil.copytree('examples', 'demo-input', dirs_exist_ok=True)"
python demo-input/make_input.py demo-input
python src/reproduce.py --input demo-input --out demo-output --work demo-work
```

`demo-output/edit_log.json` 保存专项结果。用 `slide_evidence.json` 核对主张和材料定位，运行状态见 `result.json`。

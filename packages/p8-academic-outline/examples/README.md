# 学术汇报内容组织示例

为校图书馆管理委员会安排 7 分钟的 4 页汇报，并准备照明试点的备答材料。 所有材料均为自建示例。

在包根目录执行以下命令。

```bash
python -c "import shutil; shutil.copytree('examples', 'demo-input', dirs_exist_ok=True)"
python src/reproduce.py --input demo-input --out demo-output --work demo-work
```

`demo-output/outline.json` 保存专项结果。用 `slide_evidence.json` 核对主张和材料定位，运行状态见 `result.json`。

# 自建示例

本目录是三幕图形摘要的自建教学案例，非官方案例。`case.json` 声明输出字段，`task.md` 描述绘图要求，`abstract.csv` 提供证据。请从包根目录运行以下命令。

```bash
python src/reproduce.py --input examples --out output --work work
```

核对四个实体、两条比较分支和一项结果。读取 `result.json` 中 PNG 的 width、height，应分别为 1200 和 675。

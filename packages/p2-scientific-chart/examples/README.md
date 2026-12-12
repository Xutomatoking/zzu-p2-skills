# 自建示例

本目录是科研数据图表的自建教学案例，非官方案例。`case.json` 声明输出字段，`task.md` 描述绘图要求，`vegfa_ldha.csv` 提供证据。请从包根目录运行以下命令。

```bash
python src/reproduce.py --input examples --out output --work work
```

核对四根柱的高度、四条 SD 误差线及两处 P 值。`result.json` 的 `数据映射表` 逐行列出图元、绘制值和原始 CSV 引文。

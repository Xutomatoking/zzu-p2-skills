# 自建示例

本目录是实验装置与技术路线图的自建教学案例，非官方案例。`case.json` 声明输出字段，`task.md` 描述绘图要求，`route.csv` 提供证据。请从包根目录运行以下命令。

```bash
python src/reproduce.py --input examples --out output --work work
```

核对储液槽、流通池、探测器和记录器的顺序。第一条边传递物料，后两条边传递信号。

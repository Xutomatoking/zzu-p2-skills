# 自建示例

本目录是生物机制图的自建教学案例，非官方案例。`case.json` 声明输出字段，`task.md` 描述绘图要求，`material.md` 提供证据。请从包根目录运行以下命令。

```bash
python src/reproduce.py --input examples --out output --work work
```

核对两条抑制边、一条激活边和一条未定反馈。`elements.md` 可从每条边回查支持它的句子。

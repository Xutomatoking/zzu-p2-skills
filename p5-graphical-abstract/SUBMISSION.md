# 三幕图形摘要

**仓库目录** [`p5-graphical-abstract/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p5-graphical-abstract)

**入口文件** [`p5-graphical-abstract/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p5-graphical-abstract/SKILL.md)

## 好任务

为图形摘要、graphical abstract 或研究亮点图绘制问题、方法、结果三幕图，用一条来源明确的结论汇合比较分支，输出 1200 × 675 像素主图。 核对四个实体、两条比较分支和一项结果。读取 `result.json` 中 PNG 的 width、height，应分别为 1200 和 675。

## 好作品

画布为 16∶9，问题、方法和结果从左至右排列，同一幕内可以并列比较。在散热示例中，有翅片和光滑试块两条测量分支汇入同一个定性结论。 在包根目录运行 `python src/reproduce.py --input examples --out output --work work`，可重新生成图稿及证据表。

正文示例 `examples/prose` 使用纸梁模拟记录。编辑者标记问题、平条和折条试样及本次结果，映射工具把两段原文转成可校验的内容模型。成图在两条方法分支上标注 6 mm 和 2 mm，每个数值都指向单独的测量句。运行方式见 README 的三步命令。

## 好效果

在同一自建示例上，关闭部分功能的本地对照组与默认规则组的图元引文溯源率分别为 0.000 和 1.000。叙事连接召回率分别为 0.0 和 1.0。按规则计数的待复核项分别为 10 和 0。这些数字仅用于本地功能对照，未测人工工时或平台基础 Agent。[A/B 实测记录](docs/ab.md)


## 使用复核

可比的并行读数支持统一单位与原始精度并列、零基线条长或温度点位显示。README 提供重绘与结论冲突试验，可核对真实 SVG 和 PDF。

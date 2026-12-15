# 科研示意图生成与编辑：把「画得像」变成「查得清」

**仓库目录** [`p1-scientific-schematic/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p1-scientific-schematic)

**入口文件** [`p1-scientific-schematic/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p1-scientific-schematic/SKILL.md)

## 好任务：真实问题是什么

科研人员要的示意图，不是好看，是**审稿人挑不出错**：图上每个分子、每条箭头方向、每个浓度和
时间点，都得能回到原文；改一个标签不能整张重画；导出的 PDF/PNG 要能直接进投稿系统。
现有 Agent 的失败很集中：把机制图当配图，把抑制画成激活，编出材料里不存在的基因名，
图例和配色对不上数据，最后只给一张位图。

这个任务值得做，因为它的成功标准是可检验的：**可定位、可编辑、可导出**。

## 好作品：怎么用

一个内核 + 一份 profile。内核负责材料解析、内容模型（CIM）、布局、四端渲染（SVG/PDF/PNG/TIFF）、
导出检查与自检；profile 只描述这题该长什么样（180×120 mm、9/7.5/6.5 pt、Okabe-Ito 配色、
泳道布局、600 dpi）。换题只换 profile。

```bash
python3 /skills/weekly-skill/src/reproduce.py --stage prepare --input /input --out /app/output --work /app/work
# Agent 按 docs/method.md §3 写 /app/work/cim.json（实体/关系/数值/未确定连接）
python3 /skills/weekly-skill/src/reproduce.py --stage build --cim /app/work/cim.json \
    --input /input --out /app/output --work /app/work
cat /app/output/selfcheck.md
```

**关键流程**：材料 → 段落级 locator → CIM（Agent 写、脚本校验）→ 一次量字、一次布局 →
同一份坐标写 SVG / PDF / PNG / TIFF → 六块自检（契约、证据、模型、几何、导出）→ `result.json`。

**适用条件**：英文/中文论文 PDF、图注、Markdown 材料；≤14 实体、≤20 关系；双面板机制图。
**不适用**：统计数值计算、海报版式、插画美化。

**输入输出**：见 `README.md` 与 `schema/result.schema.json`；每个图元都在 `provenance.json`
里有 locator + 逐字引文 + 是否重切通过。

## 好效果

在同一自建示例上，关闭部分功能的本地对照组与默认规则组的图元引文溯源率分别为 0.000 和 1.000。金标准关系召回率分别为 0.0 和 1.0。按规则计数的待复核项分别为 15 和 0。这些数字仅用于本地功能对照，未测人工工时或平台基础 Agent。[A/B 实测记录](docs/ab.md)

## 自检与边界

- `selfcheck.json` 六块：契约覆盖、证据重切、模型完整性、几何（重叠/溢出/越界/交叉/最小字号）、
  导出合规、确定性（同输入重建坐标逐字节一致）。本次样例 6/6 PASS。
- 已知边界：语义抽取上限由 Agent 决定，脚本不代替领域判断；宿主没有中文字体时中文标签会降级，
  `fonts.json` 与 `uncertainty` 会写明；PDF 的 CMYK 未做真转换，需要时会标 `not_converted`。

**示例声明**：`examples/` 里的材料与 `cim.json` 是本作品自建的**同构示例**，用于演示接口与
完整流程，不是官方固定案例，也不是正式答案。


## 使用复核

带父标题的嵌套框区分包含和顺序。可按 README 的 check_modules.py 教学示例，核对两次更新的 SVG 差异与 PDF 读数。

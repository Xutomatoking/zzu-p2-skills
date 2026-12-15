# 实验装置与技术路线图

**仓库目录** [`p4-apparatus-route/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p4-apparatus-route)

**入口文件** [`p4-apparatus-route/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p4-apparatus-route/SKILL.md)

## 好任务

按实验记录生成实验装置图、技术路线图及设备连接流程图。连续步骤从左至右排列，实心实线箭头表示物料输送，开放虚线箭头表示信号传递。 核对储液槽、流通池、探测器和记录器的顺序。第一条边传递物料，后两条边传递信号。

## 好作品

从 1 起按步骤号排序并校验连续性。设备名称、前驱、传输类型和步骤编号共用该行证据。设备标签放在箭头之间，图下注明两种连线的含义。 在包根目录运行 `python src/reproduce.py --input examples --out output --work work`，可重新生成图稿及证据表。

第二份教学案例 `examples/branch` 有五台设备。两股水流汇入称重容器，记录器收取两路读数。其中一条跨列信号线绕过称重容器，图注逐条列出六条连接及各自的类型。

## 好效果

在同一自建示例上，关闭部分功能的本地对照组与默认规则组的图元引文溯源率分别为 0.000 和 1.000。路线连接召回率分别为 0.0 和 1.0。按规则计数的待复核项分别为 8 和 0。这些数字仅用于本地功能对照，未测人工工时或平台基础 Agent。[A/B 实测记录](docs/ab.md)


## 使用复核

并行分支依据连接布局。端口列表与真实进出线的上下顺序一致。README 提供可复跑的对换表格次序试验和端口冲突反例。

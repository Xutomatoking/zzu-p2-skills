# 生物机制图

**仓库目录** [`p3-biological-pathway/`](https://github.com/Xutomatoking/zzu-p2-skills/tree/main/p3-biological-pathway)

**入口文件** [`p3-biological-pathway/SKILL.md`](https://github.com/Xutomatoking/zzu-p2-skills/blob/main/p3-biological-pathway/SKILL.md)

## 好任务

从论文图注或通路说明绘制生物机制图和信号通路图，用区室横带、激活箭头、抑制横杠和未定反馈边表达有原文依据的分子关系。 在随包教学样例中核对两条抑制边、一条激活边和一条未定反馈。其他输入以实际材料为准。`elements.md` 可从每条边回查支持它的句子。

## 好作品

植物信号示例中，细胞质和细胞核各占一条横带。抑制用 T 形端点，激活用实心箭头。待确认的反馈用无向虚线和问号，并在结果的 uncertainty 中记录。 在包根目录运行 `python src/reproduce.py --input examples --out output --work work`，可重新生成图稿及证据表。

## 好效果

在同一自建示例上，关闭部分功能的本地对照组与默认规则组的图元引文溯源率分别为 0.000 和 1.000。金标准关系召回率分别为 0.0 和 1.0。按规则计数的待复核项分别为 5 和 0。这些数字仅用于本地功能对照，未测人工工时或平台基础 Agent。[A/B 实测记录](docs/ab.md)

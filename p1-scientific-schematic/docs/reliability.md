# 输入容错与失败分类

每次生成都写入 `result.json`。成功时 `status=success`，`reason_code=null`；部分交付和失败时，`reason` 用一句话说明结果，`uncertainty` 有一项记录相同的原因码。

| 原因码 | 含义 |
|---|---|
| `no_readable_material` | 未提供正文，或文件没有可引用的文本层 |
| `missing_input:<name>` | 缺少指定输入；能生成替代交付物时报 `partial` |
| `parse_error:<format>` | 提供的文件无法按指定格式解析 |
| `constraint_conflict` | 输入约束互相冲突，或交付物未通过必要检查 |
| `internal_error` | 内核产生意外异常；压力门禁始终判为问题 |

## 缺少正文时的复核

在本作品目录运行以下命令。输出位置请选包外尚未创建的目录。

```bash
python -B src/check_example.py --out ../check-p1
```

脚本将正常示例与仅有工单、没有材料的输入分开处理。查看 `negative/out/result.json` 的状态、原因码与待核查项。正常样例的原始文件摘要见 `report.json` 的 `inputs`，成品在 `SKILL/out/`。缺材料却报成功、内部异常或正常示例没有完成，脚本会以非零退出码结束。

# 合成示例对照（demo_case，非正式案例、非平台白板）

> 本文件仅用 `examples/demo_case/example_input.csv`（合成 5 行 3 列小表）说明本 Skill 与「通用脚本式基线做法」的差异。**它不是平台三个固定案例的结果，也不是任何正式 benchmark 分数**。平台正式对照由组织方固定运行并生成。

| 问题类别（demo 输入中构造） | 通用基线做法（典型） | 本 Skill 实际输出（见 `expected_output/`） |
|---|---|---|
| 缺失哨兵：`NA`、`-999`、`<LOD` 共 3 处 | 按列均值填补，把 `-999`/`<LOD` 当数值参与统计 | 分类标记 `not_measured` / `missing_entry` / `below_lod`，**0 处填补** |
| 异常值：`Hb=25` 低于 `qc_min=30` | 直接删除该行或盖帽改值 | `_outlier_flag=Hb:suspicious`，**原值保留、未改值** |
| 近似重复：`S01` 与 `s01` | 只删整行完全相同的记录，漏掉该重复 | 规范化主键后识别为 1 个重复组（2 行），保留决定交 Agent 并留证 |
| 乱码：`Â±0.5` | 原样保留或丢弃 | 还原为 `±0.5`，记录原值→新值 |
| 单位：`g/L`、`mg/L` 与带单位后缀 `5.2 mg/L` | 不换算或把单位后缀当非数值丢弃 | 按量纲换算并另存 `Hb_g/dL`、`CRP_mg/dL`，原始值保留，6 条转换记录 |
| 报告与结果一致性 | 自然语言描述，数字可能对不上表 | `consistency_check.json` 重读 `cleaned_table.csv` 逐项断言：`consistent: true` |
| 可复跑证据 | 直接覆盖原文件 | `raw_snapshot.csv` + `input_manifest.json`（SHA-256）+ `rules.json` + `change_log.json` + `run.log` |

上述为本 Skill 在合成示例上的确定性输出，可用 `expected_output/` 中的文件逐项核对；不构成对正式案例得分的声明。

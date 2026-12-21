# 合成示例对照（demo_case，非正式案例、非平台白板）

> 本文件仅用 `examples/demo_case/example_input.csv`（合成 5 行 3 列小表）说明本 Skill 与「通用脚本式 naive 基线」的差异。**它不是平台三个固定案例的结果，也不是任何正式 benchmark 分数**。平台正式对照由组织方固定运行并生成。可用 `scripts/compare_baseline.py` 重跑本对照，输出 `baseline_comparison.json/.md`。

实际运行的 naive 基线规则：对数值列做均值填补（把 `-999` 当数值、把带单位后缀/乱码当非数值）、只删整行完全相同的重复行、不修乱码、不做单位换算、无报告一致性断言。本 Skill 使用 `clean_tabular.py v1.5.0` 在同一输入/规则上运行。

| 指标 | naive 基线 | 本 Skill（`expected_output/`） |
|---|---|---|
| 数值列均值填补 | 5 个单元格（Hb 1 + CRP 4） | **0 个**（缺失只分类标记） |
| 缺失标记 | 未分类 | 3 处（`not_measured` / `missing_entry` / `below_lod`） |
| 近似重复 | 仅整行去重，0 行 | 1 组（2 行，规范化主键识别） |
| 乱码修复 | 0 处 | 1 处（`Â±0.5` → `±0.5`） |
| 单位换算 | 0 条 | 6 条（原始值保留、换算列另存） |
| 报告-表一致性 | 无 | `consistent: true` |
| 证据链 | 无 | 原始快照 + SHA-256 + 规则 + 变更记录 + 日志 + 校验报告 |

补充：`selftest.py` 的 11 项边界与确定性复跑测试全部通过；图表导出（89 mm、300 DPI、PNG/PDF/SVG、源数据、manifest）与 `check_figure_files.py` 在合成示例上通过。上述均为合成/演示证据，不构成对正式案例得分的声明。

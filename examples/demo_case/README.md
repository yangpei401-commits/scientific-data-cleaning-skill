# 最小调用示例（合成 demo，非正式案例结果）

本目录是**人为构造的合成示例**，用于说明 `scripts/clean_tabular.py` 的接口与输出，**不是**任何正式测试案例的答案。

## 调用

```bash
python scripts/clean_tabular.py \
  --data examples/demo_case/example_input.csv \
  --rules examples/demo_case/example_rules.json \
  --outdir work/demo_cleaned
```

## 示例中覆盖的情况

- 缺失值哨兵：`NA`（not_measured）、`-999`（missing_entry）、`<LOD`（below_lod），只标记不填补。
- 异常值：`Hb=25` 低于 `qc_min=30`，只标记 `suspicious`，不改值。
- 近似重复：`S01` 与 `s01` 经规范化（小写/去空格）归为同一重复组。
- 乱码修复：`Â±0.5` → `±0.5`。
- 单位换算：`Hb g/L → g/dL`（×0.1）、`CRP mg/L → mg/dL`（×0.1），原始值保留、换算值另存；带单位后缀的 `5.2 mg/L` 可解析为数值 5.2。
- 原始快照 `raw_snapshot.csv`、`input_manifest.json`（SHA-256）。
- 一致性自检 `consistency_check.json`：重读清洗表核对报告数字，`consistent: true`。

## 示意输出（`expected_output/`）

- `cleaned_table.csv`
- `quality_report.md`
- `change_log.json`
- `consistency_check.json`
- `summary.json`

以上输出由 `clean_tabular.py v1.2.0` 从本目录 `example_input.csv` + `example_rules.json` 生成，仅作接口示意。

# 最小调用示例（合成 demo，非正式案例结果）

本目录是**人为构造的合成示例**，用于说明 `clean_tabular.py` + `export_figures.py` / `check_figure_files.py` + `assemble_result.py` + `check_deliverables.py` 的接口与完整流程，**不是**任何正式测试案例的答案。PNG/PDF 为运行期二进制产物，不放进文本提交包；`expected_output/` 保存文本证据与示意 `result.json`。

## 调用

在 Skill 根目录（官方环境为 `/skills/weekly-skill`）执行：

```bash
python scripts/clean_tabular.py \
  --data examples/demo_case/example_input.csv \
  --rules examples/demo_case/example_rules.json \
  --outdir work/demo_cleaned

python scripts/export_figures.py \
  --spec examples/demo_case/figure_spec.json \
  --workdir work/demo_cleaned --outdir work/demo_figures

python scripts/check_figure_files.py \
  --figures-dir work/demo_figures --require-formats png,pdf,svg --min-dpi 300

python scripts/assemble_result.py \
  --case examples/demo_case/example_case.json \
  --workdir work/demo_cleaned --outdir work/demo_output \
  --figures-dir work/demo_figures

python scripts/check_deliverables.py \
  --case examples/demo_case/example_case.json --outdir work/demo_output \
  --skill-dir .
```

若 `case.json` 的 `output_contract` 含有清洗脚本无法自动推断的专用字段，把真实值写入 `contract_values.json`，再追加 `--extra contract_values.json` 重跑；脚本会复制证据文件、生成 `result.json` 并自动调用 `validate_result.py`。

## 示例中覆盖的情况

- 缺失值哨兵：`NA`（not_measured）、`-999`（missing_entry）、`<LOD`（below_lod），只标记不填补。
- 异常值：`Hb=25` 低于 `qc_min=30`，只标记 `suspicious`，不改值。
- 近似重复：`S01` 与 `s01` 经规范化归为同一重复组。
- 乱码修复：`Â±0.5` → `±0.5`。
- 单位换算：`g/L → g/dL`、`mg/L → mg/dL`（×0.1），原始值保留、换算值另存；带单位后缀 `5.2 mg/L` 可解析。
- 规范图：`figure_spec.json` 定义 89 mm、300 DPI、PNG/PDF/SVG、Okabe-Ito、轴标签带单位、caption、源数据 `sources/fig_hb_data.csv`、`figure_manifest.json`、`figure_check.json`。
- 原始快照、`input_manifest.json`（SHA-256）、一致性自检 `consistent: true`、辅助 3×IQR 分布诊断。
- `result.json` 契约覆盖、`validate_result.json` 与 `deliverables_check.json` 通过。

## 示意输出

- `expected_output/`：由 `clean_tabular.py v1.5.0` + `assemble_result.py` 从本目录输入生成（文本证据 + `result.json`；图文件运行后生成）。
- `baseline_comparison.md`：naive 基线与 Skill 的合成示例对照（明确非平台分数）。

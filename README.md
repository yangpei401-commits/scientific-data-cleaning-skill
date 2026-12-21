# 科研数据清洗、规范绘图与可核验交付 Skill（v1.6）

A loadable Agent Skill for cleaning, auditing and delivering scientific tabular data: read the data dictionary and workorder first, then handle missing values, outliers, duplicate records, format/unit/date conversion, field-level quality reports, multi-table key reconciliation, PDF table extraction, publication-style figure export/checks, and reproducible evidence packaging. **No imputation, no invented data, no silent modifications.**

## English Quick Start

```bash
export SKILL_DIR=/skills/weekly-skill
python $SKILL_DIR/scripts/run_case.py --case /input/case.json --input-dir /input \
  --workdir /app/work --outdir /app/output --rules rules.json \
  [--figure-spec figure_spec.json] [--extra contract_values.json]
```

`run_case.py` discovers inputs/dictionary/workorder/PDFs, cleans every table, reconciles multiple tables, exports/checks figures, assembles `result.json`, and runs the final deliverables gate. Use the individual scripts (below) when precise control is needed. Key red lines: never mean-impute missing/invalid source values, never infer population statistics from aggregate tables, never overwrite raw files, never fabricate figures/results. Scripts require Python 3.10+; only `export_figures.py` needs matplotlib. See `SKILL.md`, `references/figure_standards.md`, `references/advanced_workflows.md`, `references/troubleshooting.md`.

## 目录结构

```
submission/
├── SKILL.md                        Skill 本体（v1.6 执行流程与红线）
├── SUBMISSION.md                   提交说明（好任务 / 好作品 / 好效果）
├── README.md / CHANGELOG.md / LICENSE
├── GITHUB_URL.txt                  作品公开仓库链接
├── skill_manifest.json             Skill 文本资源哈希清单
├── scripts/
│   ├── run_case.py                 一键总编排（发现→清洗→对齐→绘图→组装→门禁）
│   ├── clean_tabular.py            v1.6.0 确定性清洗（标准库）
│   ├── parse_dictionary.py         字典/工作单 → rules 草稿 + requirements checklist
│   ├── reconcile_tables.py         多表主键对齐（--key-map/--prefer-table）
│   ├── extract_pdf_tables.py       PDF 表格提取（pdfplumber / pdftotext 降级）
│   ├── export_figures.py           科研绘图规范导出（matplotlib）
│   ├── check_figure_files.py       图文件检查（标准库）
│   ├── apply_actions.py            工作单显式剔除/盖帽/合并（逐行审计）
│   ├── assemble_result.py          证据/图/result.json 组装
│   ├── validate_result.py          严格契约校验（含嵌套 schema）
│   ├── check_deliverables.py       最终门禁 + output_manifest + manifest 校验
│   ├── compare_baseline.py         合成示例基线对照
│   ├── repro_check.py              实际输入复跑哈希
│   └── selftest.py                 23 项边界与确定性自测
├── templates/{rules_config.json,rules_schema.json,quality_report.md,data_dictionary.md,figure_spec.example.json}
├── references/{figure_standards.md,advanced_workflows.md,troubleshooting.md}
└── examples/demo_case/             合成最小调用示例（非正式案例结果）
```

## 调用方式

1. 读 `/input/case.json`、`task.md`、数据字典、工作单，提取字段语义、单位、QC 上下限、缺失哨兵、主键，整理成 `rules.json`（`parse_dictionary.py` 可生成草稿，须人工核对；模板 `templates/rules_config.json` / schema `rules_schema.json`）。
2. 对原始输入做只读快照并计算 SHA-256（`clean_tabular.py` 自动完成）。
3. 机械清洗：

```bash
python /skills/weekly-skill/scripts/clean_tabular.py --data <数据文件> --rules rules.json --outdir work/cleaned
```

4. Agent 逐字段核对输出（歧义/量纲/日期/缺失/异常），主观决定追加变更记录。
5. 多表：每表清洗后运行 `reconcile_tables.py`；PDF：运行 `extract_pdf_tables.py` 并核对页面文本。
6. 核对 `quality_report.md`、`consistency_check.json`；`repro_check.py` 可复核核心产物哈希。
7. 工作单要求图表时写 `figure_spec.json`，运行 `export_figures.py` + `check_figure_files.py`。
8. `assemble_result.py --case /input/case.json --workdir <cleaned> --outdir /app/output [--figures-dir <figures>] [--extra contract_values.json]`。
9. `check_deliverables.py --case /input/case.json --outdir /app/output --skill-dir /skills/weekly-skill`。
10. 如工作单明确要求剔除/盖帽/合并，用 `apply_actions.py`（默认 `flag/group`），逐行审计、不覆盖原表。

## 输入输出

- **输入**：数据（CSV/TSV/Markdown/xlsx/JSON 对象列表，或 PDF 提取表）+ `rules.json` + 可选 `figure_spec.json` + 工作单。
- **清洗输出（`--outdir`）**：`raw_snapshot.*`、`input_manifest.json`、`cleaned_table.csv`（`_missing_type`/`_outlier_flag`/`_duplicate_group`、换算列、`_iso` 列）、`change_log.json`、`rules_used.json`、`rules_validation.json`、`encoding_report.json`（文本输入）、`quality_report.md`、`consistency_check.json`、`summary.json`、`run.log`。
- **图输出**：PNG（300/600 DPI）+ PDF + SVG、`sources/<id>_data.csv`、`figure_manifest.json`、`figure_check.json`、`figure_spec_used.json`。
- **最终输出（`/app/output`）**：上述证据 + `result.json`、`rules.json`、`validate_result.json`、`deliverables_check.json`、`output_manifest.json`；图放 `figures/`；`run_case.py` 另写 `run_plan.json`、`run_summary.json`、`environment_report.json`。

## 关键方法

- **清洗 v1.6.0**：多编码探测 + 通用乱码往返修复 + `encoding_report.json` 候选可读性分数；CSV/TSV/Markdown/xlsx（标准库 zip/XML，`sheet`）/JSON 对象列表；`skip_rows`/`skip_footer_rows`/`header_rows`；字段级缺失哨兵；`10-20`/`5±0.4`/`>100` 不当单值数值；小数逗号 `5,2` 与千分位兼容；单位换算/量纲告警；`sig_figs` 保留未舍入值；日期（含 Excel 序列、时区）`_iso`；字段匹配歧义告警；规则 JSON 结构校验；重复分组；质检报告重读一致性断言；3×IQR 辅助诊断（不改值）。
- **多表**：主键规范化、`--key-map`/`--prefer-table`、跨表重叠/冲突/表内重复报告与源行溯源合并表。
- **PDF**：`pdfplumber` 优先，否则 `pdftotext -layout` 启发式 + 每页文本；所有输出带页码/表号/引擎/哈希，提示人工核对。
- **绘图规范**：89/183 mm、300/600 DPI、PNG+PDF+SVG、Okabe-Ito、轴标签带单位、panel label/caption、源数据 CSV、manifest（含输入表哈希、字体、matplotlib 版本）；CJK 字体缺失告警；文件检查含签名/尺寸/DPI/MediaBox/viewBox/字体嵌入/栅格对象/SVG 外链与 script/哈希/源数据/物理宽度偏差。
- **契约/门禁**：`validate_result.py` 支持嵌套 JSON-Schema `properties/required` 类型校验；`assemble_result.py` 组装并复制图/证据；`check_deliverables.py` 检查必交文件、UTF-8、JSON、契约、一致性、图、凭证、绝对路径告警、Skill 资源限制、`skill_manifest.json` 过期；生成 `output_manifest.json`。
- **动作审计**：`apply_actions.py` 显式处理异常/重复，逐行记录，不覆盖原表。
- **可复现**：`selftest.py` 23 项测试；`repro_check.py` 对实际输入重复运行比较哈希（排除 `run.log` 时间戳）。

## 适用场景与限制

- 适用：科研汇总/转录表清洗、数据字典/QC 规则、质量报告、多表主键对齐、PDF 表格转录、bar/barh/line/scatter/box/hist 规范图、可核验交付。
- 不适用：统计建模/假设检验、复杂出版图（热图/生存曲线/森林图等）、数据库运维、实验设计、论文写作。
- 缺失只分类标记不填补；范围/±/比较符不解析为单值；空表/坏 xlsx/编码不确定/主键冲突/matplotlib 或 PDF 引擎缺失均明确标注，不伪装成功。
- 提交包保持文本文件；PNG/PDF 为运行期产物，不放 Skill 提交目录。

## 最小示例与对照

`examples/demo_case/` 为合成示例：`example_input.csv`、`example_rules.json`、`example_case.json`、`figure_spec.json`、`expected_output/`、`baseline_comparison.md`。`compare_baseline.py` 实际运行 naive 基线（均值填补/整行去重/无编码修复）并与 Skill 输出对比，明确标注为合成演示、非官方 benchmark。

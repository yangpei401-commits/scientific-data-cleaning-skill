# 高级工作流（reference）

## 1. 多表与跨表主键对齐

当案例包含多个数据表（例如同一批样品分表转录、或同一指标在不同单位下重复出现）时：

1. 对每个表分别运行 `clean_tabular.py`（相同 `rules.json` 可复用；表头/分隔符/编码可按表覆盖），得到各自的 `cleaned_table.csv` 与审计文件。
2. 运行跨表对齐：

```bash
python $SKILL_DIR/scripts/reconcile_tables.py --outdir /app/work/reconciled \
  --table t1=/app/work/t1/cleaned_table.csv \
  --table t2=/app/work/t2/cleaned_table.csv \
  --key sample_id --merged
```

3. 检查 `cross_table_report.json`：`keys_in_all_tables`、`keys_in_multiple_tables`、`keys_with_conflicts`、`within_table_duplicates`；冲突字段在 `reconciled_table.csv` 中标记 `_conflict=true` 与 `_conflict_fields`，同时保留 `_source_tables` / `_source_rows` 溯源。
4. **不得静默覆盖**：冲突值保留在报告中，由 Agent 依据字典/工作单决定保留哪条并写入 `change_log.json` 补充说明；最终 `result.json` 的 `anomalies.unexplained` / `uncertainty` 写明未解决冲突。

## 2. 字典/工作单自动解析（仅草稿）

```bash
python $SKILL_DIR/scripts/parse_dictionary.py --dictionary /input/dictionary.md \
  --out /app/work/rules_draft.json --workorder /input/task.md
```

- 支持 JSON、CSV/TSV、Markdown 表与简单 `字段: unit=..., qc_min=...` 文本；输出 `dictionary_parse_report.json`，列出解析字段数与未解析行。
- `rules_draft.json` 只是草稿，必须与原文逐字段核对（尤其别名、单位、QC 上下限、缺失哨兵、主键），然后改名为 `rules.json` 使用；`--workorder` 扫描到的 `mentioned_files` 与 `requirement_signals` 是提示，不是完成标准。

## 3. 清洗脚本高级选项

- **xlsx**：`--data input.xlsx` 可直接读取（标准库 zip/XML），用 `"sheet": "Sheet1"` 或 1 起始索引选择工作表；公式单元格读取缓存值，复杂合并单元格/图表请人工核对。
- **表头/注释/脚注**：`rules.json` 支持 `skip_rows`（整数或行号列表）、`skip_footer_rows`、`header_rows`（合并多行表头，如 `Value Hb`、`Sample ID`）。
- **缺失哨兵**：内置大小写不敏感匹配与常见变体（`NA`、`N/A`、`-999`、`#N/A`、`<LOD`、`≤LOD`、`未检出`、`—` 等）；自定义写法放 `missing_types`。
- **日期/时区**：字段加 `"type": "date"`、`"date_formats"`、`"source_timezone"`、`"to_timezone"`；原值保留，另存 `<字段>_iso` 列，无法解析的写入 `change_log` 的 `date_invalid`。
- **有效数字**：`sig_figs` 仅作用于换算列，换算值按有效数字格式化，保留 `value_unrounded` 在变更记录中，不静默截断。
- **单位量纲校验**：常见单位对（`g/L↔mg/L`、`g/L↔g/dL`、`mg/L↔mg/dL`、`mg/L↔μg/mL`）因子不符时写入 `quality_report.md` 的「规则告警」与 `summary.unit_warnings`，不自动改因子。
- **重复组**：`dedup_keys` + `normalize_keys`（`lower`、`strip`、`unicode_nfkc`、`collapse_space`、`drop_unit`）；只分组，保留/删除决定由 Agent 写进变更记录。

## 4. 基线对照（合成/演示）

```bash
python $SKILL_DIR/scripts/compare_baseline.py \
  --input examples/demo_case/example_input.csv \
  --rules examples/demo_case/example_rules.json --outdir /tmp/comparison
```

输出 `baseline_comparison.json/.md` 与 `baseline_cleaned.csv`：naive 基线实际执行均值填补、整行去重、不修编码/不换算，Skill 用同一输入/规则运行清洗脚本；指标为客观计数，**不是官方 benchmark 分数，也不代表隐藏案例表现**。

## 5. 自测与复跑

```bash
python $SKILL_DIR/scripts/selftest.py --outdir /tmp/weekly_skill_selftest
```

23 项覆盖：GBK、无 BOM UTF-16、Markdown 管道表、表头单位注记、Excel 包装、NUL 控制字符、多行表头/脚注、日期/有效数字/量纲告警、xlsx 标准库读取、空表、确定性复跑、图导出/检查与损坏图检测、字段级缺失哨兵、范围/±/小数逗号、字段歧义告警、多表 key-map 冲突、字典/工作单 checklist、动作审计、复跑哈希、嵌套 schema、交付门禁失败、PDF 提取降级、非法规则拒绝与 `run_case.py` 端到端编排。运行后检查 `selftest_report.json` 的 `failed` 应为 0。

## 6. 总编排、PDF、显式动作与复跑

- `run_case.py --case ... --input-dir ... --workdir ... --outdir ... [--rules ...] [--figure-spec ...] [--extra ...]`：自动发现输入并串起清洗/多表对齐/图/组装/门禁；无规则时用字典草稿并提示人工核对；写出 `environment_report.json`、`run_plan.json`、`run_summary.json`。
- `extract_pdf_tables.py --pdf <pdf> --outdir <dir>`：PDF 表格提取；优先 `pdfplumber`，否则 `pdftotext -layout`，输出 `pageN_tableM.csv`、`pageN_text.txt` 与 `pdf_extract_manifest.json`（页码/表号/引擎/哈希）；启发式提取必须对照页面文本。
- `apply_actions.py --cleaned <cleaned_table.csv> --outdir <dir> --outlier-action flag|exclude_rows|winsorize --duplicate-action group|drop_duplicates_keep_first|drop_duplicates_keep_last --winsorize "Hb:30:200"`：仅在工作单明确要求时使用，写 `actions_table.csv`/`action_log.json`/`actions_summary.json`，不覆盖原表；需更新结果/报告引用。
- `repro_check.py --data ... --rules ... --outdir ...`：重复运行清洗并比较核心产物哈希（排除 `run.log` 时间戳），输出 `reproducibility.json`。
- `validate_result.py` 支持嵌套 JSON Schema 的 `properties/required/type` 检查；`check_deliverables.py` 生成 `output_manifest.json` 并核对 `skill_manifest.json` 是否过期；错误处理见 `references/troubleshooting.md`。

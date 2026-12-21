---
name: weekly-skill
description: 科研数据清洗、规范绘图与可核验交付。用于清洗、核对和交付科研汇总/转录表（含编码或存储故障、数据字典、每指标单位/QC 规则、清洗工作单），覆盖缺失值、异常值、重复记录、格式/单位/日期转换、质量报告、多表主键对齐、PDF 表格提取、规范图表导出与文件检查。适用于需要“先读字典→清洗→保留证据→可复核交付”的 Agent 任务。
---

# 科研数据清洗、规范绘图与可核验交付（v1.6）

先读数据字典与工作单，再逐字段、逐记录处理，**不填补、不臆造、不静默改值**。所有脚本位于 `$SKILL_DIR/scripts/`（`$SKILL_DIR` = 包含本 `SKILL.md` 的目录，官方环境通常为 `/skills/weekly-skill`）；当前工作目录不同时用绝对路径调用，例如 `python /skills/weekly-skill/scripts/clean_tabular.py ...`。

## 快速执行

**首选：一键编排**（自动发现输入/字典/工作单/PDF、清洗、对齐、绘图、组装、门禁）：

```bash
python $SKILL_DIR/scripts/run_case.py --case /input/case.json --input-dir /input \
  --workdir /app/work --outdir /app/output --rules /app/work/rules.json \
  [--figure-spec /app/work/figure_spec.json] [--extra /app/work/contract_values.json]
```

- 没有 `--rules` 时，`run_case.py` 尝试用 `parse_dictionary.py` 生成 `rules_draft.json` 并运行，但**草稿必须人工核对**再作为正式规则。
- `run_case.py` 在 `/app/output` 写出 `run_plan.json`、`run_summary.json`、`environment_report.json`；失败时读这些文件与 `scripts/troubleshooting.md`（见 `references/troubleshooting.md`）。

**需要精细控制时按 10 步手工执行**：

1. 读 `/input/case.json`、`task.md`、数据文件、字典、工作单、`environment/resources.yaml`；不要凭文件名猜测内容；多表/PDF 分别登记。
2. 字典草稿：`python $SKILL_DIR/scripts/parse_dictionary.py --dictionary <字典> --out /app/work/rules_draft.json --workorder /input/task.md`（输出 `requirements_checklist.json`），对照原文核对后写 `rules.json`（模板 `templates/rules_config.json`、schema `templates/rules_schema.json`）。
3. 单表清洗：`python $SKILL_DIR/scripts/clean_tabular.py --data <数据> --rules rules.json --outdir /app/work/cleaned`（自动写 `rules_validation.json` 与 `encoding_report.json`；规则非法时退出 1）。
4. 核对字段语义/量纲/缺失/异常/单位/有效数字/日期；看 `field_warnings`（多列歧义）、`unit_warnings`、`date_invalid`，主观判断写理由并追加变更记录。
5. 多表：每表清洗到独立目录，再 `python $SKILL_DIR/scripts/reconcile_tables.py --outdir /app/work/reconciled --table t1=<cleaned.csv> --table t2=<cleaned.csv> --key <主键> [--key-map "t1=id;t2=sample_id"] --merged`，检查 `cross_table_report.json` 冲突，不静默覆盖。
6. 若输入含 PDF：`python $SKILL_DIR/scripts/extract_pdf_tables.py --pdf <pdf> --outdir /app/work/pdf_tables`；优先 `pdfplumber`，否则 `pdftotext -layout` 并保留每页文本；提取结果须对照原文核对。
7. 核对 `quality_report.md` 与 `cleaned_table.csv`；脚本已生成 `consistency_check.json` 与辅助 3×IQR 分布诊断（不改值）。
8. 图表（工作单要求时）：写 `figure_spec.json`（模板 `templates/figure_spec.example.json`），运行 `export_figures.py` 与 `check_figure_files.py`；详见 `references/figure_standards.md`。
9. 如工作单明确要求剔除/盖帽/合并重复，使用 `apply_actions.py`（默认仍是 `flag/group`）：输出 `actions_table.csv`、`action_log.json`、`actions_summary.json`，不覆盖原表；若无需动作可跳过。
10. 交付：`assemble_result.py --case /input/case.json --workdir <main cleaned dir> --outdir /app/output [--figures-dir /app/work/figures] [--extra contract_values.json]`，再 `check_deliverables.py --case /input/case.json --outdir /app/output --skill-dir $SKILL_DIR`（生成 `output_manifest.json`）；可选 `repro_check.py` 复核确定性。

**红线**：不得用均值/中位数/模型预测填补缺失或无效源值；不得从汇总表反推总体统计；不得静默改值或覆盖原始文件；不得伪造图表/结果或把未完成说成成功；范围/±/比较符（`10-20`、`5±0.4`、`>100`）不会被当成单值数值。

## 硬性原则

1. **先读再动**：记录字段语义、字典、单位/QC 规则与工作单要求；读实际文件而非标签。
2. **不填补、不猜测源值**：缺失/无效值只分类标记 + 理由；禁止从汇总表反推总体/样本统计。
3. **标记优先于删除**：异常/疑似重复默认保留并标记；仅在工作单明确要求且理由充分时用 `apply_actions.py` 剔除/盖帽/合并，并逐行记录。
4. **原始值永不覆盖**：先做字节级快照 + SHA-256；改动写入变更记录（原值→新值→规则→理由→行/列）。
5. **转换可逆、不丢精度**：单位/编码/日期留映射、因子、时区；`sig_figs` 保留 `value_unrounded`；不静默截断。
6. **报告与结果一致**：缺失率/异常条数/重复组/转换条数由清洗表程序化统计；图示数值来自清洗表并可追溯。
7. **诚实状态**：成功/部分/失败/无法解释明确区分；失败/缺失/需人工确认项不得伪装。

## 何时使用 / 不使用

**使用**：科研汇总/转录表清洗、质量报告、工作单要求的规范图表、多表主键对齐、PDF 表格转录、可复跑交付。
**不使用**：统计建模/假设检验、数据库运维、实验方案设计、论文写作；超出 `bar/barh/line/scatter/box/hist` 的复杂图（热图/生存曲线/森林图等）应转交或标注不适用。

## 清洗规则要点

- **缺失四分类**（全局 `missing_types` + 字段级 `missing_types`，大小写不敏感，支持常见变体 `NA/N/A/-999/#N/A/<LOD/≤LOD/未检出/—`）：
  `not_measured`（未检测/未测定）、`below_lod`（低于检出限）、`missing_entry`（录入缺失）、真值 `0` 保留不视为缺失。只标记不填补；缺失率 = 哨兵行数 / 字段总行数。
- **异常**：QC 上下限（按原始单位）优先、物理非负辅助；3×IQR 仅辅助记录，不改值/不覆盖 QC 标记；默认只标 `_outlier_flag`，可疑值交人工。
- **重复**：按字典主键 + `normalize_keys`（`lower`/`strip`/`unicode_nfkc`/`collapse_space`/`drop_unit`）分组，输出 `_duplicate_group`；保留/删除依据需写明。
- **格式/单位/日期**：CSV/TSV/Markdown 管道表/xlsx（标准库 zip/XML，`sheet` 选择）/JSON 对象列表；`skip_rows`/`skip_footer_rows`/`header_rows`；字段名支持 `Hb (g/L)`/`CRP [mg/L]`/`Hb_g/L` 注记并有歧义告警；单位换算保留原值+换算列，常见单位对因子异常告警；`sig_figs` 仅作用于换算列并记录未舍入值；日期支持 `type=date`、`date_formats`、`source_timezone`/`to_timezone`、Excel 序列日期，原值保留并另存 `_iso` 列。
- **质量报告**：`quality_report.md` 含字段级清单、重复组、分布诊断、动作与影响、规则/字段匹配告警、限制、一致性声明；数字由脚本统计并重读断言。
- **编码**：BOM/UTF-8/无 BOM UTF-16/GB18030/Big5/Windows-1252/Latin-1 探测；通用 UTF-8↔Latin-1/1252 乱码往返修复（最多 2 轮）；`encoding_report.json` 记录候选编码可读性分数；无法确定保留字节 hex 并写 partial。

## 多表、PDF 与显式动作

- **多表主键对齐**：`reconcile_tables.py` 支持 `--key-map`、`--prefer-table`；报告 `keys_in_all_tables`、`keys_in_multiple_tables`、`keys_with_conflicts`、表内重复；合并表带 `_source_tables`/`_source_rows`/`_conflict`/`_conflict_fields`；冲突不静默覆盖，未解决项写入 `anomalies.unexplained`/`uncertainty`。
- **PDF 表格**：`extract_pdf_tables.py` 输出每表 CSV + `pdf_extract_manifest.json`（页码、表号、引擎、哈希、bbox/文本页）；启发式提取结果必须对照页面文本核对，不得编造。
- **显式动作**：`apply_actions.py` 支持 `flag/exclude_rows/winsorize` 与 `group/drop_duplicates_keep_first/last`，逐行写 `action_log.json`；执行后更新 `result.json`/质量报告引用并写明理由。

## 统计与科研绘图规范

- 统计仅基于清洗表：连续变量均值±SD 或中位数±IQR（视分布）、分类 n(%)；不做超出表范围的总体推断，不填补后统计。
- 绘图：`export_figures.py` 默认 89/183 mm 单双栏、≥300/600 DPI、PNG+PDF+SVG、Okabe-Ito 色盲友好、无衬线字体（含 CJK 字体回退检测与告警）、轴标签带单位、panel label、caption/source_note、源数据 CSV、`figure_manifest.json`；重复 x 必须显式 `agg`；无 matplotlib 写 `blocked_missing_dependency` 并退出 2，不伪造图。
- 图检查：`check_figure_files.py` 纯标准库校验 PNG/JPEG/PDF/SVG 签名、像素/尺寸、DPI、MediaBox/viewBox、PDF 字体嵌入/栅格对象、SVG 外链/script、源数据/文件/源数据哈希与声明格式，PNG 物理宽度偏差 >20% 报错、>5% 警告；输出 `figure_check.json`。
- 详见 `references/figure_standards.md`。

## 结果契约与交付

`/app/output/result.json` 必须含 `case_id` 与 `case.json` 的 `output_contract` 全部字段（嵌套 schema 的 required/type 也会校验），再叠加：

```json
{
  "case_id": "<来自输入>",
  "status": "ok | partial | failed",
  "input": {"files": [...], "sha256": {...}, "version": "..."},
  "cleaned_table": "cleaned_table.csv",
  "results": {"rows": 0, "columns": 0, "field_stats": [...], "distribution_check": {...}},
  "quality_report": "quality_report.md",
  "consistency_check": "consistency_check.json",
  "changes": {"count": 0, "log": "change_log.json"},
  "anomalies": {"missing": {...}, "outliers": [...], "duplicates": {...}, "unexplained": [...]},
  "rules": "rules.json",
  "figures": {"directory": "figures", "manifest": "figures/figure_manifest.json", "check": "figures/figure_check.json"},
  "sources": ["<证据/来源定位>"],
  "uncertainty": "<限制、无法核验项、可接受范围>"
}
```

- 契约冲突以 `task.md` / `case.json` 为准；`task.md` 另列必交文件/字段也要覆盖。
- `assemble_result.py` 复制证据/图文件、合并 `--extra`、写 `result.json` 并调用 `validate_result.py`；无法自动推断的契约字段列在 `contract_fill_required`，必须用 `--extra` 填真实值，**不留 null、不编造**。
- 交付清单：`result.json`、`cleaned_table.csv`、`quality_report.md`、`change_log.json`、`rules.json`、`rules_validation.json`、`encoding_report.json`（文本输入时）、`raw_snapshot.*`、`input_manifest.json`、`consistency_check.json`、`run.log`、`validate_result.json`、`deliverables_check.json`、`output_manifest.json`；图放 `figures/`（含 manifest/check/sources）；工作单要求的其它统计/代码/文件一并放入并在 `result.json` 声明路径。`check_deliverables.py` 检查必交文件、UTF-8、JSON、契约、一致性、图、凭证、绝对路径告警、Skill 资源限制与 `skill_manifest.json` 是否过期。

## 脚本速查

| 脚本 | 用途 |
|---|---|
| `run_case.py` | 一键编排：发现输入/字典/工作单/PDF → 清洗/对齐/绘图 → 组装/门禁，写 `environment_report.json`、`run_plan.json`、`run_summary.json` |
| `clean_tabular.py` v1.6.0 | 清洗：编码/乱码、CSV/TSV/Markdown/xlsx/JSON、表头/跳过行、字段级缺失哨兵、异常标记、单位/量纲告警、`sig_figs`、日期（含 Excel 序列）、重复分组、质检报告、一致性断言、3×IQR 辅助诊断、规则校验与歧义告警 |
| `parse_dictionary.py` | 字典（JSON/CSV/Markdown/文本）→ `rules_draft.json` + 工作单 `requirements_checklist.json`（须人工核对） |
| `reconcile_tables.py` | 多表键对齐（`--key-map`/`--prefer-table`）、冲突/重复/合并表 |
| `extract_pdf_tables.py` | PDF 表格提取（pdfplumber → pdftotext -layout 降级，含页码/哈希/文本页） |
| `export_figures.py` / `check_figure_files.py` | 规范绘图导出（matplotlib）与纯标准库图文件检查 |
| `apply_actions.py` | 工作单显式剔除/盖帽/合并重复（逐行审计，不覆盖原表） |
| `assemble_result.py` / `validate_result.py` | 组装 `result.json` + 严格契约（含嵌套 schema）校验 |
| `check_deliverables.py` | 最终门禁 + `output_manifest.json` + `skill_manifest.json` 过期检查 |
| `compare_baseline.py` / `repro_check.py` / `selftest.py` | 合成示例基线对照 / 实际输入复跑哈希 / 23 项边界自测 |

`rules.json` 示例（`factor`：原值 × factor = 目标单位值；`qc_min/qc_max` 针对原始单位）：

```json
{
  "encoding": "auto", "delimiter": "auto", "sheet": 1,
  "skip_rows": 0, "skip_footer_rows": 0, "header_rows": 1,
  "missing_types": {"NA": "not_measured", "-999": "missing_entry", "<LOD": "below_lod"},
  "fields": [
    {"name": "hemoglobin", "alias": ["Hb", "血红蛋白"], "unit": "g/L", "to_unit": "g/dL",
     "factor": 0.1, "qc_min": 30, "qc_max": 200, "nonnegative": true, "sig_figs": 2},
    {"name": "visit_date", "type": "date", "date_formats": ["%Y-%m-%d", "%Y/%m/%d"]}
  ],
  "dedup_keys": ["sample_id"],
  "normalize_keys": ["lower", "strip", "unicode_nfkc", "collapse_space"]
}
```

## 示例与故障排查

- `examples/demo_case/` 是**合成示例**（非正式案例结果）：输入、规则、`example_case.json`、`expected_output/`、`figure_spec.json`、`baseline_comparison.md`。
- 最小命令：`python $SKILL_DIR/scripts/run_case.py --case examples/demo_case/example_case.json --input-dir examples/demo_case --workdir work/demo --outdir work/demo_out --rules examples/demo_case/example_rules.json --figure-spec examples/demo_case/figure_spec.json`。
- 退出码：`0` 成功；`1` 数据/规则/校验问题；`2` 依赖缺失或需人工补契约（见 `references/troubleshooting.md`）；`references/advanced_workflows.md` 补充多表/xlsx/日期/动作/复跑细节。

## 异常与边界

- 空表/全列缺失 → `empty_or_unreadable`，`status=partial`，不伪装成功。
- xlsx 损坏/未知 sheet → `xlsx_read_error`；保留原始快照，不假装读到数据。
- 编码不确定 → 保留原始字节 hex + `encoding_report.json`，不强解。
- 单位不明/主键冲突/多表冲突/权限不足 → 单独列出“需人工确认”，不静默跳过。
- matplotlib/PDF 引擎缺失 → 明确 `blocked_missing_dependency` 或 `text_only` 限制，不伪造图/表格。
- 复跑性：相同输入 + 规则 + 版本 → 输出一致；`repro_check.py` 哈希验证（`run.log` 时间戳不参与）。

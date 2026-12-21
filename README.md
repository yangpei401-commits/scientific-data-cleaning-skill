# 科研数据清洗、绘图规范与结果交付 Skill

一个可被 Agent 调用的科研表格数据清洗与交付 Skill：先读数据字典与工作单，再做缺失值、异常值、重复记录、格式/单位转换、数据质量报告五类处理，按需完成多表主键对齐、科研绘图规范导出与文件检查，输出可复跑、可逐字段核对的结果，且**不臆造、不填补、不静默改动**。

## 目录结构

```
submission/
├── SKILL.md                       Skill 本体（frontmatter + 完整可执行流程）
├── SUBMISSION.md                  提交说明（好任务 / 好作品 / 好效果）
├── README.md                      本文档
├── CHANGELOG.md / LICENSE        版本记录与许可
├── GITHUB_URL.txt                 作品公开仓库链接
├── skill_manifest.json            Skill 文本资源哈希清单
├── scripts/
│   ├── clean_tabular.py           确定性清洗（v1.5.0，标准库）
│   ├── parse_dictionary.py        字典/工作单 → rules 草稿
│   ├── reconcile_tables.py        多表主键对齐/冲突报告
│   ├── export_figures.py          科研绘图规范导出（matplotlib）
│   ├── check_figure_files.py      图文件检查（标准库）
│   ├── assemble_result.py         证据/result.json 组装
│   ├── validate_result.py         严格契约校验
│   ├── check_deliverables.py      最终交付门禁
│   ├── compare_baseline.py        合成示例基线对照
│   └── selftest.py                边界自测与确定性复跑
├── templates/
│   ├── rules_config.json          字段级规则模板
│   ├── rules_schema.json          rules.json JSON Schema
│   ├── quality_report.md          质量报告模板
│   ├── data_dictionary.md         数据字典模板
│   └── figure_spec.example.json   图规范示例
├── references/
│   ├── figure_standards.md        绘图规范与文件检查细则
│   └── advanced_workflows.md      多表/xlsx/日期/自测/基线说明
└── examples/demo_case/            合成最小调用示例（非正式案例结果）
```

## 调用方式

1. 读 `/input/case.json`、`task.md`、数据字典、工作单，提取字段语义、单位、QC 上下限、缺失哨兵、主键，整理成 `rules.json`（可用 `parse_dictionary.py` 生成草稿后人工核对；模板 `templates/rules_config.json`）。
2. 对原始输入做只读快照并计算 SHA-256（`clean_tabular.py` 自动完成）。
3. 机械清洗（若 cwd 不是 Skill 根目录用绝对路径）：

```bash
python /skills/weekly-skill/scripts/clean_tabular.py --data <数据文件> --rules rules.json --outdir work/cleaned
```

4. Agent 逐字段核对输出，处理脚本无法判断的主观项（异常值是否剔除、近似重复是否同批），追加变更记录。
5. 核对 `quality_report.md` 与 `cleaned_table.csv`；`consistency_check.json` 自动断言一致。
6. 多表时每表清洗后运行 `reconcile_tables.py`（见 `references/advanced_workflows.md`）。
7. 工作单要求图表时写 `figure_spec.json`，运行 `export_figures.py` 与 `check_figure_files.py`。
8. 用 `assemble_result.py` 组装 `/app/output` 并严格校验：

```bash
python /skills/weekly-skill/scripts/assemble_result.py --case /input/case.json \
  --workdir /app/work/cleaned --outdir /app/output [--figures-dir /app/work/figures] \
  [--extra /app/work/contract_values.json]
```

9. 运行 `check_deliverables.py --case /input/case.json --outdir /app/output --skill-dir /skills/weekly-skill` 做最终门禁。

## 输入输出

- **输入**：原始数据（CSV/TSV/Markdown 管道表/xlsx）+ `rules.json` + 可选 `figure_spec.json`。
- **清洗输出（`--outdir`）**：`raw_snapshot.*`、`input_manifest.json`（SHA-256）、`cleaned_table.csv`（附加 `_missing_type`/`_outlier_flag`/`_duplicate_group`、单位换算列、日期 `_iso` 列）、`change_log.json`、`rules_used.json`、`quality_report.md`、`consistency_check.json`、`summary.json`、`run.log`。
- **图输出（`--outdir`）**：PNG（300/600 DPI）+ PDF + SVG、`sources/<id>_data.csv`、`figure_manifest.json`、`figure_check.json`、`figure_spec_used.json`。
- **最终输出（`/app/output`）**：以上证据 + `result.json`、`rules.json`、`validate_result.json`、`deliverables_check.json`；图放 `figures/`。

## 关键方法

- **编码与乱码修复**：BOM/UTF-8/UTF-16（含无 BOM 启发式）/GB18030/Big5/Windows-1252/Latin-1 探测；通用往返还原 UTF-8 被按 Latin-1/1252 读的乱码，表头与单元格都修复。
- **表格形态鲁棒**：CSV/TSV/分号/竖线/Markdown 管道表、xlsx（标准库 zip/XML，选 sheet）、`skip_rows`/`skip_footer_rows`/`header_rows` 合并表头；字段名支持 `Hb (g/L)`、`CRP [mg/L]`、`Hb_g/L` 注记；清理 NUL 控制字符与 Excel `="120"` 包装。
- **缺失值四分类**：未检测 / 低于检出限 / 录入缺失 / 真值 0，只标记不填补；哨兵大小写不敏感与常见变体。
- **异常值标记**：QC 上下限优先、物理边界（非负）辅助，只标记不改值；3×IQR 分布诊断仅辅助记录；支持带单位后缀数值解析。
- **重复与多表**：主键规范化分组（大小写/空格/单位/全角/NFKC），多表键对齐标记冲突与来源，不静默覆盖。
- **无损单位/日期/精度**：原始值与换算值并存，量纲异常告警；日期 `_iso` 与时区记录；`sig_figs` 保留未舍入值；变更记录逐条可溯源。
- **绘图规范**：单/双栏 89/183 mm、≥300 DPI、PNG+PDF+SVG、Okabe-Ito 色盲友好、字体/轴标签/panel label/caption、源数据 CSV 与 manifest；无 matplotlib 明确降级，不伪造图。
- **契约闭环**：`assemble_result.py` + 严格 `validate_result.py` + `check_deliverables.py`。

## 最小调用示例与对照

`examples/demo_case/` 是**合成示例**（非正式案例结果）：`example_input.csv` + `example_rules.json` + `example_case.json` + `expected_output/` + `figure_spec.json`；`baseline_comparison.md` 及 `compare_baseline.py` 给出 naive 基线（均值填补/整行去重/不修编码）与本 Skill 的客观差异，明确标注为合成演示、非官方 benchmark。

## 适用场景与限制

- 适用：已发表汇总表/转录表清洗（编码/存储故障、数据字典、每指标单位/QC 规则、清洗工作单）、工作单要求的规范图表、多表主键对齐。
- 不适用：原始实验数据的统计建模与假设检验、超出 bar/barh/line/scatter/box/hist 的复杂出版图、数据库运维与权限治理、实验方案设计、论文写作。

## 失败处理与自查

- 空表/全列缺失输出 `empty_or_unreadable`；xlsx 损坏输出 `xlsx_read_error`；不伪装成功。
- 编码无法确定保留原始字节 hex + 说明；单位不明/主键冲突/多表冲突/权限不足单独列出"需人工确认"。
- matplotlib 缺失：写 `blocked_missing_dependency` 并退出 2，不伪造图。
- 自查：`consistency_check.json`、`validate_result.json`、`check_figure_files.py`、`check_deliverables.py`、`selftest.py`；相同输入+规则+版本输出一致（`summary.json`/`cleaned_table.csv` 哈希复跑验证）。

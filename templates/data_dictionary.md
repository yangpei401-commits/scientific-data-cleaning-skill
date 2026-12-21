# 数据字典模板（Data Dictionary）

> 用法：复制本文件，按输入数据字典/工作单原文逐字段填写；`scripts/parse_dictionary.py` 可把 JSON / CSV / Markdown 表格式字典解析成 `rules_draft.json` 草稿，但**必须人工核对原文**后再使用。

| 字段名（name） | 别名（alias） | 语义/说明 | 类型（type） | 原始单位（unit） | 目标单位（to_unit） | 换算因子（factor） | 下限（qc_min） | 上限（qc_max） | 有效数字（sig_figs） | 缺失哨兵/说明 |
|---|---|---|---|---|---|---|---|---|---|---|
| sample_id | 样品编号, ID | 受试者/样品唯一标识（主键候选） | string | — | — | — | — | — | — | 空/NA |
| Hb | 血红蛋白, hemoglobin | 血红蛋白浓度 | number | g/L | g/dL | 0.1 | 30 | 200 | 2 | NA, -999 |
| CRP | C反应蛋白 | C 反应蛋白浓度 | number | mg/L | mg/dL | 0.1 | 0 | 500 | 2 | `<LOD`=低于检出限 |
| visit_date | 随访日期 | 采样/检测日期 | date | — | — | — | — | — | — | 空/无法解析需标记 |

## 填写约定

- **主键**：`dedup_keys` 写明真正主键（样品编号、时间戳、受试者标识等），不用行号或整行相等代替。
- **缺失**：列出原文中的全部哨兵写法与语义（`not_measured` / `below_lod` / `missing_entry`；真值 `0` 不是缺失）。
- **单位**：`factor` 表示「原值 × factor = 目标单位值」；换算前核对量纲，保留原值与换算值；`mg/L` 与 `μg/mL` 数值等价、因子为 1。
- **异常**：QC 上下限按原始单位给出；分布诊断（3×IQR）只作辅助记录，不覆盖 QC 判据或静默改值。
- **日期**：`type=date`，必要时提供 `date_formats`、`source_timezone`、`to_timezone`；原值保留，另存 `_iso` 列。
- **图表（若工作单要求）**：另写 `figure_spec.json`（见 `templates/figure_spec.example.json`），图中所有数值必须来自清洗后表，注明使用的列、过滤条件、聚合方式与样本量。
- **不得**从汇总表反推总体统计、不得用均值/中位数填补缺失或无效源值。

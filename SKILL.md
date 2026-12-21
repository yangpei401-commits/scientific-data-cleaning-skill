---
name: weekly-skill
description: 科研数据清洗、绘图规范与结果交付。用于清洗、核对和交付科研表格数据（尤其是已发表汇总表转录、含编码/存储故障、数据字典与每指标单位/QC 规则、清洗工作单的场景）。覆盖缺失值、异常值、重复记录、格式与单位转换、字段级质量报告，以及多表主键对齐、规范化科研绘图导出与文件检查。适用于 Agent 被要求"读数据字典→按工作单清洗→保留原始值与规则→出质量报告/图表→可复核交付"的任务。
---

# 科研数据清洗、绘图规范与结果交付

本 Skill 让 Agent 在**不臆造数据、不静默改动**的前提下，对科研表格做可复核、可复跑的清洗，并在工作单需要时导出规范图表、完成文件检查。核心是**先读懂数据字典与工作单，再逐字段、逐记录处理，每一步可溯源**。

## 快速执行清单（时间紧就照这 10 步做）

**路径约定**：本 Skill 安装目录记为 `$SKILL_DIR`（包含本 `SKILL.md` 的目录；官方环境通常为 `/skills/weekly-skill`）。若当前工作目录不是 Skill 根目录，一律用绝对路径，例如 `python /skills/weekly-skill/scripts/clean_tabular.py ...`；不确定先 `ls /skills/weekly-skill/scripts` 或查找脚本确认。

1. 读 `/input/case.json`、`task.md`、数据文件、数据字典、工作单、单位/QC 规则；**不要凭文件名或标签猜测内容**。多表分别登记路径；`.xlsx` 可直接交给清洗脚本（`sheet` 选表）。
2. 可选：`python $SKILL_DIR/scripts/parse_dictionary.py --dictionary <字典> --out /app/work/rules_draft.json --workorder /input/task.md` 生成草稿，**逐字段对照原文核对**后写成 `rules.json`（模板 `$SKILL_DIR/templates/rules_config.json`，schema `templates/rules_schema.json`）。
3. 单表清洗：`python $SKILL_DIR/scripts/clean_tabular.py --data <数据> --rules rules.json --outdir /app/work/cleaned`。脚本保留 `raw_snapshot.*` 与 `input_manifest.json`，不改原文件。
4. 逐字段复核：编码乱码、缺失四分类、异常只标不改、单位因子、有效数字、日期时区；脚本不能判断的主观项由 Agent 写明理由并追加变更记录。
5. 重复记录按字典主键 + 规范化分组，明确保留哪条及依据。**多表**时每表单独清洗后用 `python $SKILL_DIR/scripts/reconcile_tables.py --outdir /app/work/reconciled --table t1=<cleaned.csv> --table t2=<cleaned.csv> --key <主键> --merged` 对齐并检查冲突。
6. 核对 `quality_report.md` 与 `cleaned_table.csv`；脚本重读表做一致性断言并生成 `consistency_check.json`，并给出辅助 3×IQR 分布诊断（不改值）。
7. 若工作单要求图表：写 `figure_spec.json`（模板 `templates/figure_spec.example.json`），运行 `python $SKILL_DIR/scripts/export_figures.py --spec figure_spec.json --workdir /app/work/cleaned --outdir /app/work/figures`，再运行 `python $SKILL_DIR/scripts/check_figure_files.py --figures-dir /app/work/figures --require-formats png,pdf,svg --min-dpi 300`。详见 `references/figure_standards.md`。
8. 运行 `python $SKILL_DIR/scripts/assemble_result.py --case /input/case.json --workdir /app/work/cleaned --outdir /app/output --figures-dir /app/work/figures --extra /app/work/contract_values.json`（无图/无专用字段可省略对应参数）：复制证据与图文件、生成 `result.json` 并自动调用 `validate_result.py` 严格校验。若 `contract_fill_required` 非空，把契约字段真实值写入 `contract_values.json` 后重跑；**不要留 null，不要编造**。
9. 运行 `python $SKILL_DIR/scripts/check_deliverables.py --case /input/case.json --outdir /app/output --skill-dir $SKILL_DIR` 做最终门禁（必交文件、UTF-8、JSON、契约、一致性、图文件、凭证扫描）。
10. 交付前确认：`result.json` 含 `case_id` 与 `output_contract` 全部字段；所有证据文件在 `/app/output`；部分结果明确限制，不伪造成功。

**红线**：不得用均值/中位数/模型预测填补缺失或无效源值；不得从汇总表反推总体统计；不得静默改值或覆盖原始文件；不得伪造图表、结果或把未完成说成成功；图表不得靠截图或手工另存丢失 DPI/数据溯源。

## 0. 硬性原则（违反任意一条即算失败）

1. **先读再动**：动手前读完并记录字段语义、数据字典、单位规则、QC 规则和工作单要求。
2. **不填补、不猜测源值**：缺失或无效源值**禁止用均值/中位数/众数/模型预测填充**，也**禁止从汇总表反推总体或样本统计**；缺失只做分类标记 + 理由，保留原样。
3. **标记优先于删除**：异常值、疑似重复、可疑记录默认保留并加标记/状态列；只有工作单明确要求且理由充分时才剔除，并记录被剔除的每一行及依据。
4. **原始值永不覆盖**：先复制原始输入做快照；清洗只写新文件；所有改动写入变更记录（原值→新值→规则→理由→行/列定位）。
5. **转换可逆、不丢精度**：单位换算、编码/格式/日期转换留下映射表、换算因子与时区偏移；`sig_figs` 舍入保留未舍入值；不静默截断。
6. **报告与结果一致**：报告中每个数字（缺失率、异常条数、重复组数、转换条数）必须由清洗后表格程序化统计；图表源数据必须可追溯。
7. **诚实状态**：区分成功/部分成功/失败/无法解释，写清不确定性、来源和限制；失败与缺失单独说明。

## 1. 何时使用 / 何时不使用

**使用**：任务要求对科研表格做数据清洗、缺失/异常/重复/单位格式/质量报告中的任意几项，需要可复核、可复跑交付；需要按工作单做规范图表导出与文件检查；需要多表主键对齐时。
**不使用**：统计建模与假设检验、数据库运维与权限治理、实验方案设计、论文写作；超出 `bar/barh/line/scatter/box/hist` 的复杂出版图（热图、生存曲线、森林图等）应转交或明确标注不适用。

## 2. 标准工作流（每步产出落盘，可中途保存）

### 步骤 1：盘点与快照
- 列出 `/input/case.json`、`task.md`、数据文件、字典、工作单、`environment/resources.yaml`；记录文件名、大小、修改时间。
- 读 `/input/case.json` 实际内容，找到数据文件、字典、单位/QC 规则、工作单、`output_contract`（若有）、数据表路径（可能多个）。
- 复制原始输入到工作目录做只读快照并算 SHA-256；之后清洗不动快照。PDF 用实际解析工具读原文，不依赖"答案层"。

### 步骤 2：读字典与工作单，外置规则
- 从字典逐字段提取：字段名/别名、语义、类型、单位、范围/QC 上下限、检出限、缺失哨兵、主键；从工作单提取必须完成的清洗步骤、输出文件/字段、画图要求、完成标准。
- 写成 `rules.json`；支持 `skip_rows`、`skip_footer_rows`、`header_rows`（合并多行表头）、`sheet`（xlsx）、`sig_figs`、日期字段 `type=date` 等（见 `templates/rules_schema.json`）。

### 步骤 3：机械清洗（`scripts/clean_tabular.py`）
```
python /skills/weekly-skill/scripts/clean_tabular.py --data <数据文件> --rules rules.json --outdir work/cleaned
```
脚本做确定性、可逆、可审计的机械变换，不填补、不主观剔除。详见第 7 节与 `references/advanced_workflows.md`。

### 步骤 4：语义核对（Agent 判断）
- 逐字段核对输出是否符合字典语义与量纲；主观项（真实高值 vs 加样失误、近似重复是否同批）给出保留/剔除/盖帽决定与理由并追加变更记录。
- 核对单位方向/因子/有效数字/日期时区；核对重复主键与多表对齐冲突。

### 步骤 5：质量报告 + 一致性自检
- 生成字段级问题清单（缺失率、异常条数、重复组数、转换条数、受影响行数）与动作/限制。
- 脚本自动重读 `cleaned_table.csv` 逐项断言报告数字与表一致（`consistency_check.json`）；不一致必须修正后再交付。

### 步骤 6：多表对齐（如有）
- 每表用同一/各自规则清洗到独立目录；再运行 `scripts/reconcile_tables.py`（见 `references/advanced_workflows.md`）。
- 冲突值不得静默覆盖：记录 `_conflict`、`_conflict_fields`、`_source_tables`，未解决项写入 `anomalies.unexplained` / `uncertainty`。

### 步骤 7：规范图表导出与文件检查（工作单要求时）
- 写 `figure_spec.json`：每图声明 `kind/x/y/hue/error/agg`、`ylabel`（带单位）、`caption`、`source_note`、`panel_label`、`width_mm`、`dpi`、`formats`；柱/线重复 x 必须显式 `agg`，不得默认造统计。
- `export_figures.py` 输出 PNG（300/600 dpi）、PDF、SVG、`sources/<id>_data.csv`、`figure_manifest.json`；无 matplotlib 时写出 `blocked_missing_dependency` 并退出 2，不伪造图。
- `check_figure_files.py` 校验签名、尺寸、DPI、`viewBox`/MediaBox、哈希、源数据与声明格式，写 `figure_check.json`；不通过须修复或明确限制。

### 步骤 8：交付与门禁
- `assemble_result.py` 复制证据/图文件到 `/app/output`、组装 `result.json`、严格校验契约；`check_deliverables.py` 做最终检查。

## 3. 五类处理规则

### 3.1 缺失值（只分类标记，不填补）
先识别哨兵写法（大小写不敏感、常见变体），再按语义分类写入 `_missing_type` 列：

| 类型 | 哨兵示例 | 含义 | 处理 |
|---|---|---|---|
| `not_measured` | 空、`NA`、`N/A`、`null`、`未检测`、`ND` | 未测定 | 保留空，标记 |
| `below_lod` | `<LOD`、`≤LOD`、`<0.01`、`低于检出限`、`未检出` | 低于检出限 | 保留原哨兵，标记并记录 LOD |
| `missing_entry` | `-999`、`-9999`、`#N/A`、`.`、`—` | 录入缺失 | 置缺失标记，不填值 |
| `zero` | `0`、`0.0` | 真值 0 | 保留，绝不与缺失混同 |

**禁止**把 `0` 当缺失、把 `未检测` 当 `0`、用列均值填充。缺失率 = 哨兵行数 / 该字段总行数。

### 3.2 异常值（判定 + 标记，不擅自改值）
判定优先级：1) 字典/QC 物理上下限；2) 量纲与单位（先核对单位再判，伪异常）；3) 分布诊断（3×IQR，仅辅助）。结果写入 `_outlier_flag`（`suspicious`/`physically_impossible`）与理由；物理不可能值按工作单处理，可疑值默认保留交人工。**不得用盖帽/替换偷偷改值**。

### 3.3 重复记录（真主键 + 近似重复）
- 主键来自字典/工作单（样品编号、时间戳、受试者标识等），不用行号或整行相等代替。
- 比较前规范化主键（去空格、统一大小写、单位写法、全角/半角、NFKC），输出 `_duplicate_group` 与 `keep_reason`，明确保留/删除/合并依据；重复组数进报告。

### 3.4 格式、单位、日期与精度
- 编码见第 4 节；分隔符自动识别（逗号/分号/制表符/竖线/Markdown 管道表）；数值统一千分位/科学计数法/全角数字/`−` 连字符，保留原始字符串与解析值。
- 单位：按规则换算前核对量纲；`g/L → mg/L` ×1000；`mg/L` 与 `μg/mL` **数值等价、因子 1**；保留原值/原单位，另存换算列，因子与 `sig_figs` 写入变更记录（含未舍入值）。脚本对常见单位对因子异常给出告警，不自动改因子。
- 日期/时区：`type=date` + `date_formats`/`source_timezone`/`to_timezone`；原值保留，另存 `<字段>_iso` 列，无法解析标记 `date_invalid`。

### 3.5 数据质量报告（字段级 + 数字可核对）
报告结构（模板 `templates/quality_report.md`）：概览（输入/版本/行数/列数/编码）、字段级清单（缺失数/缺失率/异常数）、重复组明细、分布诊断（辅助）、动作与影响（各规则执行条数）、规则告警、异常与限制、一致性声明。**所有数字由脚本从结果表统计生成**。

## 4. 编码与乱码修复（高频故障，优先处理）

- 先检查 BOM（UTF-8/UTF-16），再按顺序尝试 UTF-8 → UTF-8-SIG → GB18030/GBK → Big5 → Windows-1252 → Latin-1，用可读字符占比选最优；无 BOM UTF-16 用 NUL 比例启发式。
- 常见 UTF-8 被按 Latin-1/1252 读的乱码可逆修复：`Â±`→`±`、`âˆ’`→`−`、`Â°C`→`°C`、`Î¼`→`μ`、`Ã—`→`×`、`â‰¤`→`≤`、`â‰¥`→`≥`、`Â²`→`²`、`Ã©`→`é`、`Âµ`→`µ`、`â€“`→`—` 等；通用修复为按 Latin-1 编码回字节再按 UTF-8 解码（最多 2 轮，仅在可读性不下降时采用）。
- 中文乱码检测 `锟斤拷`/`烫烫烫`/`�`，用 GB18030↔UTF-8 往返尝试；记录每条修复的字段/原串/修复串。
- 编码无法确定：保留原始字节 hex 转储与说明，不强行乱解。

## 5. 统计假设与图表规范

- 工作单要求统计时：连续变量报均值±SD（或中位数±IQR，视分布），分类变量报 n(%)；**只基于清洗后表格计算，不做超出汇总表范围的总体推断**，不把缺失填补后再统计。
- 工作单要求图表时：按变量类型选图（连续→分布/箱线/散点，分类→频数/条形），遵守 89/183 mm 单双栏、300/600 DPI、色盲友好 Okabe-Ito、轴标签带单位、panel label、caption/源数据、PNG+PDF+SVG 导出；由 `export_figures.py` 生成、`check_figure_files.py` 检查。详见 `references/figure_standards.md`。
- 图数据必须来自清洗表且可追溯（`source_data`），缺失行按 `_missing_type` 排除而非填补；重复 x 的聚合必须显式声明 `agg` 与误差类型。

## 6. 输出契约（result.json）与交付清单

运行时读 `/input/case.json` 的 `output_contract` 并包含全部字段，再叠加下列字段；`case_id` 必须来自输入。`result.json` 写到 `/app/output/result.json`：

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
  "figures": {"directory": "figures", "manifest": "figures/figure_manifest.json", "check": "figures/figure_check.json"}
  ,"sources": ["<证据/来源定位>"],
  "uncertainty": "<限制、无法核验项、可接受范围>"
}
```

- 若 `output_contract` 与上述冲突，**以题面/契约定义为准**（字段名、层级、类型照契约；`task.md` 另列的必交文件/字段也覆盖）。
- `validate_result.py` 严格检查：`case_id` 一致、契约字段齐全非空、声明类型、状态枚举、引用路径；`assemble_result.py` 自动生成并调用它。
- **`/app/output` 交付清单（缺一不可）**：`result.json`、`cleaned_table.csv`、`quality_report.md`、`change_log.json`、`rules.json`、`raw_snapshot.*`、`input_manifest.json`、`consistency_check.json`、`run.log`、`validate_result.json`、`deliverables_check.json`；工作单要求的图文件/统计表/代码及其他产物也放入 `/app/output` 并在 `result.json` 声明路径（图放 `figures/` 并带 manifest/check/source_data）。

## 7. 脚本使用

全部脚本位于 `$SKILL_DIR/scripts/`，除 `export_figures.py` 需要 matplotlib 外，其余为 Python 3 标准库；均输出 JSON 报告、失败时非零退出。

| 脚本 | 用途 |
|---|---|
| `clean_tabular.py` | 确定性清洗（v1.5.0）：编码/乱码、CSV/TSV/Markdown/xlsx、表头行/跳过行、缺失分类、异常标记、单位换算/量纲告警、`sig_figs`、日期标准化、重复分组、字段级报告、一致性断言、3×IQR 辅助诊断；输出 `cleaned_table.csv`、`raw_snapshot.*`、`input_manifest.json`、`change_log.json`、`rules_used.json`、`quality_report.md`、`consistency_check.json`、`summary.json`、`run.log` |
| `parse_dictionary.py` | 字典（JSON/CSV/Markdown/文本）→ `rules_draft.json` 草稿 + 工作单提示；必须人工核对 |
| `reconcile_tables.py` | 多表主键规范化、跨表重叠/冲突/表内重复报告与可溯源合并表 |
| `export_figures.py` | 规范绘图导出（bar/barh/line/scatter/box/hist；PNG/PDF/SVG；源数据 + manifest） |
| `check_figure_files.py` | 图文件校验（签名、像素/尺寸、DPI、MediaBox/viewBox、哈希、源数据）→ `figure_check.json` |
| `assemble_result.py` | 复制证据/图文件、组装 `result.json`、合并 `--extra`、严格契约校验 |
| `validate_result.py` | 严格契约校验（字段/类型/空值/case_id/引用路径）→ `validate_result.json` |
| `check_deliverables.py` | 最终交付门禁（必交文件、UTF-8、JSON、契约、一致性、图、凭证、Skill 资源限制） |
| `compare_baseline.py` | 合成/演示用 naive 基线对照（非官方 benchmark） |
| `selftest.py` | 11 项边界自测与确定性复跑；输出 `selftest_report.json` |

`rules.json` 结构（模板 `templates/rules_config.json`，schema `templates/rules_schema.json`；`factor` 表示「原值 × factor = 目标单位值」）：
```json
{
  "encoding": "auto", "delimiter": "auto", "sheet": 1,
  "skip_rows": 0, "skip_footer_rows": 0, "header_rows": 1,
  "missing_types": {"NA": "not_measured", "-999": "missing_entry", "<LOD": "below_lod"},
  "fields": [
    {"name": "hemoglobin", "alias": ["Hb", "血红蛋白"], "unit": "g/L", "to_unit": "g/dL",
     "factor": 0.1, "qc_min": 30, "qc_max": 200, "nonnegative": true, "sig_figs": 2},
    {"name": "visit_date", "alias": ["日期"], "type": "date", "date_formats": ["%Y-%m-%d"]}
  ],
  "dedup_keys": ["sample_id"],
  "normalize_keys": ["lower", "strip", "unicode_nfkc", "collapse_space"]
}
```
`qc_min`/`qc_max` 针对**原始单位**；换算列另存，不覆盖原始值；字段规则支持别名 `min`/`max`/`target_unit`/`conversion_factor`。脚本只做机械步骤，主观判断由 Agent 在步骤 4 完成并追加变更记录。

## 8. 最小调用示例（合成示例，非正式案例结果）

完整样例见 `examples/demo_case/`（输入、规则、`example_case.json`、`expected_output/`、`baseline_comparison.md`、`figure_spec.json`）：

```bash
python $SKILL_DIR/scripts/clean_tabular.py --data examples/demo_case/example_input.csv \
  --rules examples/demo_case/example_rules.json --outdir work/demo_cleaned
python $SKILL_DIR/scripts/export_figures.py --spec examples/demo_case/figure_spec.json \
  --workdir work/demo_cleaned --outdir work/demo_figures
python $SKILL_DIR/scripts/check_figure_files.py --figures-dir work/demo_figures
python $SKILL_DIR/scripts/assemble_result.py --case examples/demo_case/example_case.json \
  --workdir work/demo_cleaned --outdir work/demo_output --figures-dir work/demo_figures
```

示意输出（文本证据在 `expected_output/`；PNG/PDF 为运行期二进制产物，不放进文本提交包）：
```
work/demo_cleaned/raw_snapshot.csv         # 原始输入只读快照
work/demo_cleaned/input_manifest.json      # 输入文件名/大小/SHA-256
work/demo_cleaned/cleaned_table.csv        # 清洗表（含 _missing_type/_outlier_flag/_duplicate_group 及换算列）
work/demo_cleaned/change_log.json          # 每条改动：字段/行/原值/新值/规则/理由
work/demo_cleaned/quality_report.md        # 字段级清单、分布诊断、一致性声明
work/demo_cleaned/consistency_check.json   # 重读清洗表断言结果
work/demo_cleaned/summary.json / run.log
work/demo_figures/fig_hb.png/.pdf/.svg     # 300/600 dpi PNG + 矢量 + 源数据 + manifest + check
work/demo_output/result.json / validate_result.json / deliverables_check.json
```

## 9. 异常与边界

- **空表/全列缺失**：报告 `empty_or_unreadable`，不伪装成功；result `status=partial`。
- **xlsx 损坏/未知 sheet**：报告 `xlsx_read_error`，保留原文件快照，不假装读到数据。
- **编码无法确定**：保留原始字节 hex + 说明，不强行乱解。
- **单位不明/主键冲突/多表冲突/文件损坏/权限不足**：单独列出，写明"需人工确认"，不静默跳过。
- **matplotlib 缺失/图检查失败**：写明 `blocked_missing_dependency` 或失败项与未完成范围，不伪造图。
- **超出范围**：统计建模、数据库运维、论文写作、复杂出版级图，明确转交或标注不适用。
- **复跑性**：同一输入 + 同一 rules + 同一脚本版本 → 输出一致（固定种子、稳定排序）；`selftest.py` 含确定性哈希复跑验证。

---
name: weekly-skill
description: 科研数据清洗与处理。用于清洗、核对和交付科研表格数据（尤其是已发表汇总表转录、含编码/存储故障、含数据字典与每指标单位/QC 规则、含清洗工作单的场景）。覆盖缺失值、异常值、重复记录、格式与单位转换、字段级数据质量报告五类处理，输出可复跑、可逐字段核对的结果。适用于 Agent 被要求"读数据字典→按工作单清洗→保留原始值与规则→出质量报告"的任务。
---

# 科研数据清洗与处理

本 Skill 让 Agent 在**不臆造数据、不静默改动**的前提下，对科研表格数据做一次可复核、可复跑的清洗。核心不是"多写几行通用脚本"，而是**先读懂数据字典与工作单，再逐字段、逐记录地处理，并让每一步都能溯源**。

## 快速执行清单（时间紧就照这 7 步做）

**路径约定**：本 Skill 的安装目录（下称 `$SKILL_DIR`，即包含本 `SKILL.md` 的目录，官方运行环境中通常为 `/skills/weekly-skill`）下的 `scripts/`、`templates/` 才是随附资源。若当前工作目录不是 Skill 根目录，**请使用 Skill 的绝对路径**，例如 `python /skills/weekly-skill/scripts/clean_tabular.py ...`；不确定时先 `ls /skills/weekly-skill/scripts` 或查找 `clean_tabular.py` 确认路径。

1. 读 `/input/case.json`、`task.md` 及其中指向的数据文件/字典/工作单/单位与 QC 规则；**不要凭文件名或标签猜测内容**。若数据是 `.xlsx`/`.json`/多工作表，用环境已有库（如 pandas/openpyxl）只读转成 CSV（每表一个文件，保留原始单元格字符串），不要跳过原始快照。
2. 从字典和工作单提取字段语义、别名、单位、QC 上下限、缺失哨兵、主键，写成 `rules.json`（模板 `$SKILL_DIR/templates/rules_config.json`）。
3. 运行 `python $SKILL_DIR/scripts/clean_tabular.py --data <数据文件> --rules rules.json --outdir /app/work/cleaned`（脚本自动保留 `raw_snapshot.*` 与 `input_manifest.json`，不改原文件）。
4. 逐字段复核脚本输出：编码乱码是否还原、缺失四分类是否正确、异常值只标不改、单位因子与有效位是否正确；无法由脚本判断的主观项由 Agent 写明理由并追加进变更记录。
5. 重复记录按字典主键 + 规范化（大小写/空格/全角/单位写法）分组，明确保留哪条、依据是什么。
6. 核对 `quality_report.md` 与 `cleaned_table.csv`；脚本会自动重读写出的表做一致性断言并生成 `consistency_check.json`，并给出辅助分布诊断（不改值）。
7. 运行 `python $SKILL_DIR/scripts/assemble_result.py --case /input/case.json --workdir /app/work/cleaned --outdir /app/output --extra /app/work/contract_values.json`（无契约专用字段时可省略 `--extra`）：脚本把清洗表、报告、变更记录、规则、原始快照、日志、一致性检查复制到 `/app/output`，生成 `result.json` 并调用 `validate_result.py` 自检。若报告 `contract_fill_required` 非空，把 `case.json` / 工作单要求的这些契约字段真实值写入 `contract_values.json` 后重跑；**不要留 null，也不要编造值**。

**红线**：不得用均值/中位数/模型预测填补缺失或无效源值；不得从汇总表反推总体统计；不得静默改值或覆盖原始文件；不得伪造结果或把未完成说成成功。

## 0. 硬性原则（违反任意一条即算失败）

1. **先读再动**：动手前必须读完并记录输入文件的字段语义、数据字典、单位规则、QC 规则和工作单要求。不读字典就清洗 = 直接出错。
2. **不填补、不猜测源值**：缺失或无效的源值**禁止用均值/中位数/众数/模型预测去填充**，也**禁止从汇总表反推总体或样本统计**。缺失只做"分类标记 + 说明理由"，保留原样。
3. **标记优先于删除**：异常值、疑似重复、可疑记录默认**保留并加标记/状态列**，只有在工作单明确要求且理由充分时才剔除，并记录被剔除的每一行及依据。
4. **原始值永不覆盖**：先复制原始输入做快照，清洗只写新文件；所有改动写入变更记录（原始值 → 新值 → 规则 → 理由 → 行/列定位）。
5. **转换可逆、不丢精度**：单位换算、编码转换、格式转换必须留下映射表与换算因子；科学计数法、有效数字、日期/时区不静默截断。
6. **报告与结果一致**：数据质量报告里的每个数字（缺失率、异常条数、重复组数、转换条数）必须由清洗后表格**程序化地统计**得到，不允许手写一个对不上的数。
7. **诚实状态**：区分"成功 / 部分成功 / 失败 / 无法解释"，写清不确定性、来源和限制；失败与缺失要单独说明，不得伪装成功。

## 1. 何时使用 / 何时不使用

**使用**：任务要求对科研表格做数据清洗、缺失值/异常值/重复/单位格式/质量报告中的任意几项，且要求"结果可复核、可复跑"。

**不使用**：统计建模与假设检验、出版级图表美化、数据库运维与权限治理、实验方案设计、论文写作。本 Skill 不越界做这些。

## 2. 标准工作流（每步产出落盘，可中途保存）

按顺序执行，每步都把中间产物写到工作目录；任何一步失败都要记录并继续完成能完成的部分。

### 步骤 1：盘点与快照
- 列出所有输入文件（`/input/case.json`、`task.md`、数据文件、数据字典、工作单、`environment/resources.yaml` 等），记录文件名、大小、修改时间。
- 读 `/input/case.json` 的实际内容，不要凭文件名/标签臆断。找到：数据文件路径、数据字典、单位/QC 规则、清洗工作单、以及 **`output_contract`（输出契约，若有）**。
- 复制原始输入到工作目录做**只读快照**，并计算每个文件的 SHA-256。之后所有清洗都不动快照。
- 若存在 PDF，用 PDF 解析工具读原文；不要依赖任何"预先提取的答案层"。

### 步骤 2：读字典与工作单，外置规则
- 从数据字典逐字段提取：字段名（含缩写/别名）、语义、数据类型、单位、允许范围/QC 上下限、检出限、缺失值哨兵写法（如空、`-999`、`NA`、`ND`、`<LOD`、"未检测"）、主键定义。
- 从工作单提取：要求完成的清洗步骤、输出格式、完成标准。
- 把这些整理成一份规则文件 `rules.json`（字段 → 处理规则），供脚本复用；**规则要可读、可改**。

### 步骤 3：机械清洗（交给 `scripts/clean_tabular.py`）
把"编码、分隔符、空白、数值格式、缺失哨兵、单位换算、重复分组、报告统计"这些**易错且可确定性复现**的部分交给脚本（用 Skill 的绝对路径，避免 cwd 不在 Skill 根目录时找不到脚本）：
```
python /skills/weekly-skill/scripts/clean_tabular.py --data <数据文件> --rules rules.json --outdir work/cleaned
```
（若 Skill 安装在其它目录，把 `/skills/weekly-skill` 换成实际的 `$SKILL_DIR`。）
脚本只做可逆/可溯源的机械变换，不做任何填补和主观剔除。详见第 7 节。

### 步骤 4：语义核对（Agent 人工判断，脚本做不了的）
- 逐字段核对脚本输出是否符合字典语义与量纲；脚本无法判断的主观项（如"某异常值是真实高值还是加样失误"）在此处理，给出**保留/剔除/盖帽的决定与理由**。
- 核对单位换算方向与因子、有效数字、日期/时区。
- 核对近似重复是否真的是同一样品/同一批次（大小写、空格、单位写法差异），明确保留哪一条及依据。

### 步骤 5：质量报告 + 一致性自检
- 生成字段级问题清单：缺失率、异常条数、重复组数、转换条数、受影响行数。
- 运行脚本自检，**逐项断言报告数字 == 清洗后表格统计数字**，不一致就修正，直到一致。

### 步骤 6：产出交付物
在 `/app/output`（或题面指定目录）产出：
- 清洗后数据表（保留原格式的 CSV/TSV）
- 数据质量报告（Markdown）
- 变更记录（JSON，逐条可溯源）
- 规则文件与运行日志（含输入版本、SHA-256、脚本版本、随机种子）
- `result.json`（见第 6 节）

## 3. 五类处理的具体规则

### 3.1 缺失值（只分类标记，不填补）
先识别哨兵写法，再按语义分四类，写入 `missing_type` 列：
| 类型 | 哨兵示例 | 含义 | 处理 |
|---|---|---|---|
| `not_measured` | 空、`NA`、`null`、`未检测`、`ND` | 未测定 | 保留空，标记 |
| `below_lod` | `<LOD`、`低于检出限`、`<0.01` | 低于检出限 | 保留原哨兵，标记并记录 LOD |
| `missing_entry` | `-999`、`-9999`、`#N/A`、`.` | 录入缺失 | 置为缺失标记，不填值 |
| `zero` | `0`、`0.0` | 真值 0 | 保留，绝不与缺失混同 |

**禁止**把 `0` 当缺失、把 `未检测` 当 `0`、用列均值填充。缺失率按"哨兵行数 / 该字段总行数"计算并写进报告。

### 3.2 异常值（判定 + 标记，不擅自改值）
判定依据按优先级：
1. 字典/QC 规则里的物理上下限（如浓度不能为负、百分比 0–100、体温范围等）；
2. 字段量纲与单位（不同单位可能造成"伪异常"，先统一单位再判）；
3. 分布诊断（IQR/极值），仅作**辅助**，不作为唯一依据。

结果写入 `outlier_flag`（`normal`/`suspicious`/`physically_impossible`）与理由。物理不可能值按工作单处理（标记或剔除）；可疑值默认保留，交人工确认。**不得用盖帽/替换偷偷改掉异常值**。

### 3.3 重复记录（真主键 + 近似重复）
- 主键来自字典/工作单（样品编号、时间戳、受试者标识等），不用行号或整行相等代替。
- 近似重复：比较前对主键做规范化（去首尾空格、统一大小写、统一单位写法、全角/半角、全角数字），再判同。
- 输出 `duplicate_group` 与 `keep_reason`，明确保留哪条、删除/合并哪条及依据；重复组数进报告。

### 3.4 格式与单位转换（无损 + 留映射）
- 编码：见第 4 节。
- 分隔符：自动探测（逗号/分号/制表符/竖线/多空格）。
- 数值：统一千分位、科学计数法、全角数字、`−`/`-` 连字符；保留原始字符串与解析后的数值，精度不截断。
- 单位：按字段单位规则换算，换算前先核对量纲。例：`g/L` → `mg/L` 因子 1000（1 g/L = 1000 mg/L）；`mg/L` 与 `μg/mL` **数值等价、因子为 1**（1 mg/L = 1 μg/mL），只需统一写法，不能乘 1000。**保留原始值与原始单位，另存换算值与目标单位**，换算因子写入映射表；有效数字按规则标注，不静默四舍五入。
- 日期/时区：解析后保留 ISO 格式与原始时区，转换写明偏移。

### 3.5 数据质量报告（字段级 + 数字可核对）
报告结构（用 `templates/quality_report.md`）：
- 概览：输入文件、版本、行数、列数、清洗时间。
- 字段级清单：每字段的缺失数/缺失率、异常数、重复组数、转换数。
- 动作与影响：每条规则的执行条数与受影响行。
- 异常与限制说明：无法解释、需人工确认、失败项单独列出。
- **一致性声明**：报告数字由脚本从结果表统计生成，逐项与结果表一致。

## 4. 编码与乱码修复（高频故障，优先处理）

科研汇总表转录最常见的注入故障是**编码/存储错误**。读文件用字节流 + 多编码尝试，不要盲用默认编码。

- 先检查 BOM（UTF-8/UTF-16），再按顺序尝试：UTF-8 → UTF-8-SIG → GB18030/GBK → Big5 → Windows-1252 → Latin-1；用"解码后可读字符占比"选最优。
- 常见 **UTF-8 被按 Latin-1/Windows-1252 读**的乱码，可逆修复：
  - `Â±`→`±`、`âˆ'`/`âˆ’`→`−`、`Â°C`→`°C`、`Î¼`→`μ`、`Ã—`→`×`、`â‰¤`→`≤`、`â‰¥`→`≥`、`Â²`→`²`、`Â³`→`³`、`Ã©`→`é`、`Âµ`→`µ`、`â€"`→`–`、`â€“`→`—`、`Â·`→`·`。
  - 通用修复：把文本按 Latin-1 编码回字节，再按 UTF-8 解码，通常能还原。
- 中文乱码（GBK↔UTF-8 互转）：检测 `锟斤拷`/`烫烫烫`/`�`（U+FFFD）等替换符，用 GB18030↔UTF-8 双向往返尝试还原。
- 记录每次编码修复的"字段 → 原串 → 修复串"，写入变更记录。

## 5. 统计假设与图表选择（仅描述，不越界）

若工作单要求统计/图表，按清洗后数据的实际字段类型选择：连续变量报均值±标准差（或中位数±IQR，视分布）、分类变量报 n(%)；图表按变量类型选（连续→分布/箱线/散点，分类→频数/条形）。图表保存为 PNG/PDF 并在 `result.json` 中声明路径与所用字段/过滤条件；本 Skill 不负责美化排版。**只基于清洗后的表格计算，不做超出汇总表范围的总体推断。**

## 6. 输出契约（result.json）

运行时读 `/input/case.json` 里的 `output_contract`（若有）并**包含其全部字段**，再叠加下列字段；`case_id` 必须来自输入。result.json 写到 `/app/output/result.json`：

```json
{
  "case_id": "<来自输入>",
  "status": "ok | partial | failed",
  "input": {"files": [...], "sha256": {...}, "version": "..."},
  "cleaned_table": "cleaned_table.csv",
  "results": {"rows": 0, "columns": 0, "statistics": {...}},
  "quality_report": "quality_report.md",
  "consistency_check": "consistency_check.json",
  "changes": {"count": 0, "log": "change_log.json"},
  "anomalies": {"missing": {...}, "outliers": [...], "duplicates": [...], "unexplained": [...]},
  "rules": "rules.json",
  "sources": ["<证据/来源定位>"],
  "uncertainty": "<限制、无法核验项、可接受范围>"
}
```

若 `output_contract` 与上述字段冲突，**以题面/契约定义为准**（字段名、层级、类型都照契约；`task.md` 里另列的必交文件名/字段也要覆盖）；其余可编辑产物（清洗表、报告、日志）也放到 `/app/output`。用 `assemble_result.py` 组装后，用 `python $SKILL_DIR/scripts/validate_result.py --case /input/case.json --result /app/output/result.json` 检查 `case_id` 与契约字段是否齐全，结果落在 `validate_result.json`。**不伪造软件状态或数据**；部分结果必须写明边界。

**`/app/output` 交付清单（缺一不可）**：
`result.json`、`cleaned_table.csv`、`quality_report.md`、`change_log.json`、`rules.json`、`raw_snapshot.*`、`input_manifest.json`、`consistency_check.json`、`run.log`、`validate_result.json`；若 `task.md` / 工作单还要求统计表、图表、代码或其他文件，也一并放入 `/app/output` 并在 `result.json` 中声明路径。

## 7. 脚本使用（`scripts/clean_tabular.py`）

自包含（仅 Python 标准库），读 `--rules rules.json` 对数据文件做确定性清洗，产出：清洗表 `cleaned_table.csv`、原始快照 `raw_snapshot.*` 与 `input_manifest.json`（输入哈希/大小）、`change_log.json`、`rules_used.json`、`quality_report.md`、`consistency_check.json`（重读清洗表核对报告数字）、`summary.json`、`run.log`。附带 `scripts/assemble_result.py`（复制证据文件 + 生成 `result.json` + 契约自检）与 `scripts/validate_result.py`（检查 `result.json` 是否覆盖 `output_contract` 字段与 `case_id`）。分布诊断（3×IQR）仅作辅助记录写入 `quality_report.md` / `summary.json`，不修改任何值或 `_outlier_flag`。

`rules.json` 结构（模板见 `templates/rules_config.json`；`factor` 表示「原值 × factor = 目标单位值」）：
```json
{
  "encoding": "auto | utf-8 | gb18030 | big5 | windows-1252 | latin-1",
  "delimiter": "auto | , | ; | \\t | |",
  "missing_types": {"NA": "not_measured", "ND": "not_measured", "-999": "missing_entry", "<LOD": "below_lod"},
  "fields": [
    {"name": "hemoglobin", "alias": ["Hb", "血红蛋白"], "unit": "g/L", "to_unit": "g/dL", "factor": 0.1,
     "qc_min": 30, "qc_max": 200, "nonnegative": true, "sig_figs": 2}
  ],
  "dedup_keys": ["sample_id"],
  "normalize_keys": ["lower", "strip", "unicode_nfkc", "collapse_space"]
}
```
（`qc_min`/`qc_max` 针对**原始单位**的数值判定；单位换算列另存，不覆盖原始值。字段规则也可用别名 `min`/`max`/`target_unit`/`conversion_factor`。）

脚本只做第 3 节的机械步骤；主观判断（是否剔除异常、近似重复是否同批）由 Agent 在步骤 4 完成并追加到变更记录。

## 8. 最小调用示例（示意，非正式案例结果）

输入一个含乱码与缺失哨兵的表 `example.csv` 与 `rules.json`：
```bash
python /skills/weekly-skill/scripts/clean_tabular.py --data example.csv --rules rules.json --outdir work/cleaned
```
（路径随实际 Skill 安装目录调整，见「快速执行清单」的路径约定。）
示意输出（**合成示例，非正式案例结果**；完整样例见 `examples/demo_case/`）：
```
work/cleaned/raw_snapshot.csv         # 原始输入只读快照（字节不变）
work/cleaned/input_manifest.json      # 输入文件名/大小/SHA-256
work/cleaned/cleaned_table.csv        # 清洗后表（含 _missing_type/_outlier_flag/_duplicate_group 列）
work/cleaned/change_log.json          # 每条：字段/行/原值/新值/规则/理由
work/cleaned/quality_report.md        # 字段级问题清单，数字与表一致
work/cleaned/consistency_check.json   # 重读清洗表的一致性断言结果
work/cleaned/run.log                  # 输入哈希、脚本版本、种子、运行时间
```

## 9. 异常与边界

- **空表/全列缺失**：报告"无可清洗数据"，不报错伪装成功，result.json `status=partial`。
- **编码无法确定**：保留原始字节的 hex 转储 + 说明，不强行乱解。
- **单位不明/主键冲突/文件损坏/权限不足**：单独列出，写明"需人工确认"，不静默跳过。
- **超出本 Skill 范围**：统计建模、图表美化、数据库运维等，明确转交或标注"不适用"。
- **复跑性**：同一输入 + 同一 rules.json + 同一脚本版本 → 输出一致（脚本内固定随机种子、排序稳定）。

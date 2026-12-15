# 科研数据清洗与处理 Skill

一个可被 Agent 调用的科研表格数据清洗 Skill：先读数据字典与工作单，再做缺失值、异常值、重复记录、格式/单位转换、数据质量报告五类处理，输出可复跑、可逐字段核对的结果，且**不臆造、不填补、不静默改动**。

## 目录结构

```
submission/
├── SKILL.md                  Skill 本体（name/description frontmatter + 完整指令）
├── SUBMISSION.md             提交说明（好任务 / 好作品 / 好效果）
├── README.md                 本文档（使用与方法说明）
├── GITHUB_URL.txt            作品公开仓库链接
├── scripts/
│   ├── clean_tabular.py      确定性清洗脚本（仅标准库）
│   ├── assemble_result.py    复制证据文件、组装 result.json、调用契约自检
│   └── validate_result.py    检查 result.json 是否覆盖 output_contract 字段与 case_id
├── templates/
│   ├── rules_config.json     字段级规则配置模板
│   └── quality_report.md     数据质量报告模板
└── examples/
    └── demo_case/            合成最小调用示例（示意，非正式案例结果）
```

## 调用方式

1. 读入 `/input/case.json`、`task.md`、数据字典、清洗工作单，提取字段语义、单位、QC 上下限、缺失哨兵、主键，整理成 `rules.json`（模板见 `templates/rules_config.json`）。
2. 对原始输入做只读快照并计算 SHA-256。
3. 运行机械清洗（若当前目录不是 Skill 根目录，用 Skill 安装目录的绝对路径，如 `/skills/weekly-skill/scripts/clean_tabular.py`）：

```bash
python /skills/weekly-skill/scripts/clean_tabular.py --data <数据文件> --rules rules.json --outdir work/cleaned
```

4. Agent 逐字段核对脚本输出，处理脚本无法判断的主观项（异常值是否剔除、近似重复是否同批），并把决定追加进变更记录。
5. 核对质量报告数字与清洗表一致（脚本自动生成 `consistency_check.json` 做重读断言），产出最终交付物。
6. 用 `assemble_result.py` 把证据文件与 `result.json` 组装到 `/app/output` 并自动做契约自检：

```bash
python /skills/weekly-skill/scripts/assemble_result.py --case /input/case.json \
  --workdir /app/work/cleaned --outdir /app/output [--extra contract_values.json]
```

若 `case.json` 的 `output_contract` 含本脚本无法自动推断的专用字段（输出显示 `contract_fill_required` 非空），把真实值写入 `contract_values.json` 后追加 `--extra` 重跑，不要留 null。

## 输入输出

- 输入：原始数据文件 + `rules.json`（字段规则）。
- 输出（`--outdir` 下）：
  - `raw_snapshot.*` / `input_manifest.json`：原始输入只读快照与 SHA-256 清单；
  - `cleaned_table.csv`：清洗后表，附加 `_missing_type` / `_outlier_flag` / `_duplicate_group` 及单位换算列；
  - `change_log.json`：每条改动（字段、行、原值、新值、类型、规则、理由）；
  - `quality_report.md`：字段级问题清单与动作，数字由清洗表程序化统计生成；
  - `consistency_check.json`：重读清洗表逐项断言报告数字与表一致；
  - `rules_used.json` / `summary.json` / `run.log`：规则回显、汇总（含字段级统计与辅助 3×IQR 分布诊断）与运行日志（输入哈希、版本、种子、耗时）；
  - `assemble_result.py` 另外生成 `/app/output/result.json`、`rules.json`、`validate_result.json`，并复制全部证据文件。

## 关键方法

- **编码与乱码修复**：字节流多编码探测（BOM → UTF-8 → GB18030 → Big5 → Windows-1252 → Latin-1，含无 BOM 的 UTF-16 启发式），表头与单元格都修复；通用往返还原"UTF-8 被按 Latin-1/1252 解码"的乱码（`Â±`→`±`、`Î¼`→`μ`、`ä¸`→`中` 等），合法非 ASCII 文本不受影响。
- **表格形态鲁棒**：自动识别逗号/分号/制表符/竖线分隔与 Markdown 管道表；字段名匹配支持表头单位注记（`Hb (g/L)`、`CRP [mg/L]`、`Hb_g/L`）；清理 NUL 等控制字符与 Excel 文本包装 `="120"`。
- **缺失值四分类**：未检测 / 低于检出限 / 录入缺失 / 真值 0，只标记不填补。
- **异常值标记**：QC 上下限优先、物理边界（非负）辅助，只标记不改值；分布诊断（3×IQR）作为辅助方法学记录写入报告，不覆盖 QC 判据；支持带单位后缀的数值（如 `120 g/L`）解析。
- **重复分组**：主键规范化（大小写/空格/单位/全角/NFKC）后分组，保留决定交 Agent。
- **无损单位换算**：原始值与换算值并存，换算因子写入映射与变更记录；换算前按量纲核对因子（如 `g/L → mg/L` ×1000；`mg/L` 与 `μg/mL` 数值等价、因子 1）。
- **结果契约与交付闭环**：`assemble_result.py` 自动复制证据文件、按 `output_contract` 组装 `result.json` 并校验 `case_id`/必填字段。

## 最小调用示例

`examples/demo_case/` 提供了**合成示例**（非正式案例结果）：`example_input.csv` + `example_rules.json` + `example_case.json` + `expected_output/`，覆盖缺失哨兵、异常标记、近似重复、乱码修复、单位换算、一致性自检与结果契约；另附 `baseline_comparison.md` 说明与通用基线做法的差异（注明非平台对照）。

## 适用场景与限制

- 适用：已发表汇总表/转录表的清洗（含编码/存储故障、数据字典、每指标单位/QC 规则、清洗工作单）。
- 不适用：原始实验数据的统计建模与假设检验、出版级图表美化、数据库运维与权限治理、实验方案设计、论文写作。

## 失败处理与自查

- 空表/全列缺失：输出 `status=empty_or_unreadable`，不伪装成功。
- 编码无法确定：保留原始字节 hex + 说明，不强行乱解。
- 单位不明/主键冲突/文件损坏/权限不足：单独列出，标注"需人工确认"。
- 自查：报告数字由脚本从清洗表统计生成，与表一致；相同输入 + 相同规则 + 相同版本 → 相同输出（固定种子、稳定排序）。

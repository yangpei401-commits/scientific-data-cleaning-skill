# 科研数据清洗与处理 Skill（v1.5）提交说明

GitHub 公开仓库：<https://github.com/yangpei401-commits/scientific-data-cleaning-skill>

## 好任务

科研汇总表/转录表进入分析前常要经过一段“脏”路：编码乱码、分隔符与表头单位不统一、缺失写成 `NA`/`-999`/`<LOD`、近似重复、单位混用、质量报告数字与结果表对不上。通用脚本往往直接均值填补、只删整行重复、丢精度且无审计记录；本任务把这些高频且可检查的问题固化为可加载、可复跑、可逐字段核对的 Skill，要求**先读数据字典与工作单，再处理并保留证据**。题面明确禁止推断总体统计或填补缺失/无效源值，因此作品的价值在于把“不臆造、可核验、可复跑”落到具体脚本与交付契约中。

## 好作品

**使用方式**：读 `/input/case.json`、`task.md`、数据字典/工作单 → 外置 `rules.json` → `clean_tabular.py` 机械清洗 → Agent 语义核对 → 一致性自检 →（如有）多表对齐/绘图 → `assemble_result.py` 组装 → `validate_result.py` / `check_deliverables.py` 门禁。所有脚本为 Python 3，除绘图需要 matplotlib 外均仅用标准库。

**关键流程与脚本**：

- `scripts/clean_tabular.py`（v1.5.0）：编码与通用乱码修复（表头/单元格）、CSV/TSV/Markdown 管道表/xlsx（标准库 zip/XML，选 sheet）、`skip_rows`/`skip_footer_rows`/`header_rows`、扩展缺失哨兵四分类、异常只标不改、单位换算与量纲告警、`sig_figs` 透明舍入、日期/时区 `_iso` 列、重复分组、字段级质量报告、重读清洗表一致性断言（`consistency_check.json`）、辅助 3×IQR 分布诊断（不改值）。
- `scripts/reconcile_tables.py`：多表主键规范化对齐，报告跨表重叠/表内重复/冲突，并输出带 `_source_tables`/`_source_rows`/`_conflict` 的合并表，不静默覆盖。
- `scripts/parse_dictionary.py`：JSON/CSV/Markdown/文本字典解析为 `rules_draft.json` 草稿并扫描工作单提示，强制人工核对。
- `scripts/export_figures.py` + `scripts/check_figure_files.py`：按单/双栏 89/183 mm、300/600 DPI、PNG+PDF+SVG、Okabe-Ito 色盲友好、轴标签带单位、panel label、caption、源数据 CSV 与 `figure_manifest.json` 导出；文件检查器用标准库校验 PNG/JPEG/PDF/SVG 签名、像素/MediaBox/viewBox 尺寸、PNG pHYs DPI、sha256、源数据与声明格式，输出 `figure_check.json`。
- `scripts/assemble_result.py` + `scripts/validate_result.py`：复制证据/图文件、按 `case.json` 的 `output_contract` 组装 `result.json`，严格校验 `case_id`、字段齐全非空、声明类型、状态枚举与引用路径；无法自动推断的契约字段明确列出并用 `--extra` 填真实值，不留 null、不编造。
- `scripts/check_deliverables.py`：最终门禁（必交文件、UTF-8、JSON、契约、一致性、图检查、凭证扫描、Skill 资源限制）。
- `scripts/selftest.py` + `scripts/compare_baseline.py`：11 项边界与确定性复跑自测；合成 demo 上真实运行 naive 基线（均值填补/整行去重/不修编码）与本 Skill 的客观对照。
- 模板/文档：`templates/{rules_config.json,rules_schema.json,quality_report.md,data_dictionary.md,figure_spec.example.json}`、`references/{figure_standards.md,advanced_workflows.md}`、`CHANGELOG.md`、`LICENSE`、`skill_manifest.json`。

**适用条件与限制**：适用于科研汇总/转录表清洗、工作单要求的 bar/barh/line/scatter/box/hist 图与多表主键对齐；不适用于统计建模/假设检验、复杂出版图（热图/生存曲线/森林图等）、数据库运维、实验设计与论文写作。缺失只分类标记不填补；空表、损坏 xlsx、编码不确定、matplotlib 缺失、主键/多表冲突均明确标注，不伪装成功。

## 好效果

- **可核验闭环**：`raw_snapshot.*` + `input_manifest.json`（SHA-256）+ `rules.json` + `change_log.json` + `run.log` + `consistency_check.json` + `validate_result.json` + `deliverables_check.json` 形成从输入到结果的证据链；报告数字由清洗表程序化统计并重读断言。
- **合成示例对照**（`examples/demo_case/`，非正式案例、非平台白板）：naive 基线在同一 demo 输入上对 5 个单元格做均值填补（含把 `-999`/单位后缀/乱码当数值处理），仅整行去重漏掉近似重复（0 行），不修乱码/不换算；本 Skill 0 填补，标记 3 处缺失、1 组近似重复（2 行）、修复 1 处乱码、完成 6 条单位换算，`consistent: true`，并导出通过检查的规范图与 `result.json`。该对照可用 `compare_baseline.py` 重跑，不构成对正式案例得分的声明。
- **自测**：`selftest.py` 覆盖 GBK、无 BOM UTF-16、Markdown 管道表、表头单位注记、Excel 包装、NUL 控制字符、多行表头/脚注、日期/有效数字/量纲告警、xlsx 标准库读取、空表诚实状态、确定性复跑与图导出/检查，全部通过。
- **平台正式对照**：由组织方固定运行三个案例并比较加载 Skill 与基础 Agent 的实际结果；本提交不提供或伪造正式测试答案与平台分数。

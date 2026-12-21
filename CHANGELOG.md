# Changelog

## v1.6.0 (2026-12-21)

- 新增 `run_case.py` 总编排、`extract_pdf_tables.py`（PDF 表格提取/降级）、`apply_actions.py`（显式动作审计）、`repro_check.py`（实际输入复跑哈希）。
- `clean_tabular.py` v1.6.0：字段级缺失哨兵、规则结构校验（`rules_validation.json`）、编码候选分数（`encoding_report.json`）、JSON 对象列表、Excel 序列日期、范围/±/比较符不当单值、小数逗号兼容、字段匹配歧义告警。
- `validate_result.py` 支持嵌套 JSON Schema 的 `properties/required` 类型检查；`check_deliverables.py` 生成 `output_manifest.json`、检查 `skill_manifest.json` 过期与绝对路径告警。
- `export_figures.py` v1.1.0 / `check_figure_files.py` v1.1.0：CJK 字体回退告警、输入表哈希、字体/matplotlib 版本；图检查增加 PNG 物理宽度偏差、JPEG DPI、PDF 字体嵌入/栅格对象、SVG 外链/script 与源数据哈希。
- `reconcile_tables.py` 支持 `--key-map` 与 `--prefer-table`；`parse_dictionary.py` 输出 `requirements_checklist.json`。
- 文档精简增补：`references/troubleshooting.md`、英文 Quick Start；`selftest.py` 扩展为 23 项。

## v1.5.0 (2026-12-21)

- `clean_tabular.py`：支持 `.xlsx` 工作表（标准库 zip/XML）、`skip_rows`/`skip_footer_rows`/`header_rows`、扩展缺失哨兵（大小写不敏感、`#N/A`、`未检出`、`≤LOD` 等）、日期规范化（`_iso` 列）、`sig_figs` 透明舍入、常见单位量纲校验告警。
- 新增 `export_figures.py` / `check_figure_files.py`：科研绘图规范导出（89/183 mm、300/600 DPI、PNG+PDF+SVG、Okabe-Ito、源数据 CSV、manifest）与纯标准库文件检查（PNG/JPEG/PDF/SVG 签名、尺寸、DPI、哈希、源数据）。
- 新增 `reconcile_tables.py`：多表主键规范化、跨表重叠/冲突/表内重复报告与可溯源合并表。
- 新增 `parse_dictionary.py`：JSON/CSV/Markdown/文本字典解析为 `rules_draft.json` 草稿并扫描工作单提示。
- 新增 `check_deliverables.py`：统一交付前门禁（必交文件、UTF-8、JSON、契约、一致性、图检查、凭证扫描、Skill 资源限制）。
- 新增 `compare_baseline.py`、`selftest.py`：可复跑 naive 基线对照与 11 项边界自测。
- `validate_result.py` / `assemble_result.py`：递归契约解析、类型/空值检查、引用路径检查、可选图目录复制。
- 文档：新增 `templates/data_dictionary.md`、`rules_schema.json`、`figure_spec.example.json`、`references/*`、`LICENSE`、`skill_manifest.json`。

## v1.4.0

- `clean_tabular.py` 增加字段级统计 `field_stats`、重复组明细与辅助 3×IQR 分布诊断（不改值）。
- 新增 `assemble_result.py` 自动组装 `result.json`、复制证据文件并做契约自检。
- demo 增加 `example_case.json`、完整 `result.json` 与 `baseline_comparison.md`。

## v1.3.0

- `SKILL.md` 补充 `$SKILL_DIR` 绝对路径约定与 xlsx 提示。
- `clean_tabular.py` 支持表头单位注记（`Hb (g/L)`、`CRP [mg/L]`、`Hb_g/L`）、Markdown 管道表、控制字符与 Excel `="120"` 包装清理。
- 修正单位示例：`mg/L` 与 `μg/mL` 数值等价、因子 1。

## v1.2.0

- 增强编码/乱码修复、缺失分类、单位换算、重复分组与一致性检查；增加 `validate_result.py` 与合成 demo。

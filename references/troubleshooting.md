# 故障排查与错误处理（Troubleshooting）

## 退出码约定

| 退出码 | 含义 | 处理 |
|---|---|---|
| 0 | 成功 | 继续下一步/交付 |
| 1 | 数据/校验/规则问题 | 查看 JSON 报告中的 `errors`，修正规则/文件/契约后重试；无法修复时写 `status=partial` 并在 `result.json.uncertainty` 写明边界 |
| 2 | 依赖缺失或需人工补充 | 如 matplotlib 缺失、PDF 引擎缺失、`contract_fill_required` 非空；补依赖或 `--extra` 后重跑，不伪造结果 |

所有脚本把机器可读报告写到输出目录（`rules_validation.json`、`encoding_report.json`、`figure_manifest.json`、`figure_check.json`、`validate_result.json`、`deliverables_check.json`、`reproducibility.json` 等），优先读报告而不是猜错误。

## 常见故障

| 现象 / 报错 | 原因 | 处理 |
|---|---|---|
| `rules_validation.json` valid=false | `rules.json` 字段类型/缺失类别/未知字段错误 | 按 `errors` 修正；`fields[].name` 不能空；`missing_types` 值只能是 `not_measured/below_lod/missing_entry`；`factor/qc_min/qc_max` 必须为数字 |
| clean 输出 `status=empty_or_unreadable` | 空文件、解码后无内容、xlsx 损坏或无 sheet | 保留 `raw_snapshot.*` 与 `encoding_report.json`；检查文件是否为空/损坏，不要伪装成功 |
| `encoding_report.json` chosen 分数低 | 文件非文本或编码罕见 | 检查 `candidates` 分数；必要时在 `rules.json` 显式写 `encoding`；无法解码时保留字节 hex 并写 partial |
| 字段匹配告警（quality report） | 多列表头都匹配同一字段/别名 | 看 `field_warnings.matches`，改 `rules.json` 的 `name`/`alias` 或用更精确表头；不要忽略 |
| `_outlier_flag` 未按预期 | 单位换算前 QC 判据按原始单位；值可能是 `10-20`/`5±0.4` 非单值 | 读 `quality_report.md` 的说明；单值解析器会拒绝范围/±/比较符；按工作单确认单位与阈值 |
| xlsx 读取失败 `xlsx_read_error` | 损坏 zip/XML、旧 `.xls` 或未安装支持 | 重新导出为 `.xlsx`/`.csv`；检查 `sheet` 名称/索引；记录限制并写 partial |
| 多表冲突很多 | 主键写法/单位/列名不同 | 用 `reconcile_tables.py --key-map "t1=id;t2=sample_id"`；先在每表统一样本 ID/单位；冲突字段见 `cross_table_report.json`，不得静默覆盖 |
| 图导出 `status=blocked_missing_dependency` | 缺 matplotlib | 在 `result.json.uncertainty` 明确记录图表未完成；不要用截图冒充规范图；可用 SVG 文本/已有工具替代时需在 manifest 说明 |
| `figure_check.json status=failed` | 缺文件、DPI<300、签名错误、尺寸偏差>20%、SVG 外链/script、源数据哈希不符等 | 按 `errors` 修正 spec/重新导出；不要手工改 manifest 哈希欺骗检查 |
| PNG 有 DPI 警告但非错误 | `bbox_inches=tight` 裁边导致物理宽度略小于声明 | 核对实际 `physical_mm`；如期刊要求严格尺寸，调整 spec 或关闭/限定 tight 裁边后重导出 |
| PDF 有 raster 图像警告 | 矢量图中混入位图（如 imshow/截图） | 确认是否符合要求；必要时使用矢量绘图；检查 `image_objects` |
| `validate_result.json` missing/empty/type errors | `output_contract` 字段缺失、null、类型不符、嵌套必填写错 | 按 `missing_fields`/`empty_fields`/`type_errors`/`nested_*` 补真实值；用 `assemble_result.py --extra contract_values.json`，不编造 |
| `contract_fill_required` 非空 | 脚本无法从清洗结果推断专用契约字段 | 读 case.json/task.md 确认字段语义，把真实值放 `--extra` JSON 后重跑；`null` 不允许交付 |
| `check_deliverables` 失败 | 必交文件缺失、非 UTF-8、JSON 坏、一致性 false、图失败、凭证扫描命中 | 按 `errors` 修复；检查 `skill_manifest.json` 是否过期（warning）并更新 |
| `skill_manifest.json` stale warning | 修改 Skill 文件后未重生成清单 | 重新运行生成清单（或仅提交前)并核对哈希；不要把过期清单当验证通过 |
| `selftest.py` 失败 | 脚本依赖/环境变化或回归 | 读 `selftest_report.json` 的 `detail`；修复脚本后重跑；不要跳过失败测试 |
| `reproducibility.json` deterministic=false | 输出含时间戳/随机/非稳定排序 | 排除 `run.log` 时间戳；检查脚本是否引入随机或非稳定排序；确认核心文件一致 |
| 输出含本机绝对路径 warning | 示例或报告写入 `C:\Users\...` 等 | 使用相对路径/工作目录；公开示例应脱敏；不影响功能但影响可移植性 |

## 工作单要求动作

若工作单明确要求剔除异常/盖帽/合并重复，不要直接改 `cleaned_table.csv`，而是：

```bash
python $SKILL_DIR/scripts/apply_actions.py --cleaned /app/work/cleaned/cleaned_table.csv \
  --outdir /app/work/actions --outlier-action exclude_rows \
  --duplicate-action drop_duplicates_keep_first --winsorize "Hb:30:200"
```

检查 `actions_summary.json` 与 `action_log.json`，并在质量报告/结果中写明动作与理由；默认仍是 `flag/group`。

## 依赖与版本

- 除 `export_figures.py` 需要 matplotlib（含 numpy）外，本 Skill 脚本为 Python 3.10+ 标准库。
- PDF 提取优先 `pdfplumber`；不可用时回退 `pdftotext -layout`（poppler CLI）并保留每页文本供核对；两者都缺时明确 `blocked_missing_dependency`。
- 无网络环境请使用预装环境；不要 pip 安装到 Skill 目录或写入凭证。
- 提交前：`selftest.py` → `check_deliverables.py` → `trace validate` → `--dry-run` → GitHub 未登录核验。

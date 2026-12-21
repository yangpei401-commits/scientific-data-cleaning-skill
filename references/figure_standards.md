# 科研绘图规范与文件检查（reference）

## 1. 何时使用

当 `task.md` / 清洗工作单要求图表、可视化或图形交付时，在清洗表与一致性自检完成后执行：

```bash
python $SKILL_DIR/scripts/export_figures.py --spec figure_spec.json \
  --workdir /app/work/cleaned --outdir /app/work/figures

python $SKILL_DIR/scripts/check_figure_files.py --figures-dir /app/work/figures \
  --require-formats png,pdf,svg --min-dpi 300
```

再把 `/app/work/figures` 作为 `--figures-dir` 传给 `assemble_result.py`，图文件、manifest、check 与源数据会一并复制到 `/app/output/figures/`。

## 2. 默认规范

- **尺寸**：单栏宽 89 mm，双栏宽 183 mm；高度按内容设置（默认约 0.68×宽）。同一组图保持相同宽高。
- **分辨率**：PNG ≥ 300 dpi（投稿常用 600 dpi）；PDF/SVG 为矢量，保留可编辑文字（`pdf.fonttype 42`、`svg.fonttype none`）。
- **字体与字号**：无衬线字体（Arial → DejaVu Sans → Liberation Sans 回退），正文/轴标签约 8 pt、刻度 7 pt、标题 9 pt；避免缩小时字号过小。
- **配色**：默认 Okabe-Ito 色盲友好调色板；不使用红绿单独编码；同一变量跨图保持同色。
- **坐标轴**：轴标签必须带单位（如 `Hemoglobin (g/dL)`）；去掉上/右边框；刻度朝外；必要时使用 `log_y`、`ylim`、`xlim`，并在图注说明。
- **数据来源**：每个图必须在 `figure_spec.json` 中声明 `x`/`y`/`hue`/`error` 列、过滤条件（由清洗表 `_missing_type` 排除缺失行）与聚合方式；同时写出 `figures/sources/<id>_data.csv`（实际绘制的数值）和 `figure_manifest.json`（文件哈希、像素/矢量尺寸、DPI、caption、源数据）。
- **不填补**：绘图前仅排除缺失/无效值，不插值、不填补；若需要聚合（bar/line 重复 x），必须在 spec 中显式写 `agg`（mean/median/sum/count）并记录 `n` 与误差类型（sd/sem）。没有 spec/agg 时脚本会报错而不是默认造数。
- **panel label**：多面板图用 `panel_label`（A、B、C…），在 caption 中说明各面板。
- **caption**：说明样本量/过滤条件/是否需要人工确认，不夸大结论。

## 3. 支持图形类型

`bar`、`barh`、`line`、`scatter`、`box`、`hist`。其他类型（热图、生存曲线、森林图等）不在本 Skill 范围内，应转交或明确标注不适用，不要用通用脚本伪装。

## 4. 文件检查器会检查什么

`check_figure_files.py`（仅标准库）逐文件验证：

- manifest 中每个图有 `caption`、`columns.y`、`source_data` 且源数据 CSV 存在非空；
- 声明格式（png/pdf/svg）全部存在、非空，文件大小与 sha256 与 manifest 一致；
- PNG 签名 + IHDR 像素尺寸 + pHYs DPI（< `--min-dpi` 报错/MISSING 报 warning）；
- JPEG 签名 + SOF 像素尺寸 + JFIF DPI（如使用）；
- PDF `%PDF-` 头、`%%EOF` 尾、MediaBox 尺寸；
- SVG `<svg>` 根元素与 viewBox / 宽高；
- 输出 `figure_check.json`，`status=ok|failed`，有错误时退出码非零。

## 5. 常见问题

- 图中数值与清洗表不一致：检查 spec 引用的列名是否用了换算后列（`Hb_g/dL`）而不是原始列（`Hb`），并核对 `source_data`。
- 没有 matplotlib：`export_figures.py` 会写出 `status=blocked_missing_dependency` 并退出 2，不伪造图；在 `result.json.uncertainty` 写明限制，并告知工作单要求未完成。
- PNG DPI 丢失：不要手工另存或截图；必须由脚本以 `dpi=300/600` 重新导出。
- 提交包只收文本文件：PNG/PDF 为运行期产物（`/app/output/figures/`），不要把二进制图塞进 Skill 提交目录；SVG 为文本可作示例但需与 check 结果一致。

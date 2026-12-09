---
name: sci-chart-craft
description: 从源数据表生成与编辑科研数据图表（柱状/折线/散点/箱线/热图/多面板），保证数据到图元的可回溯映射、标注校验、期刊样式与可编辑矢量导出。适用于“给数据出图、按规范调样式、改数据重绘、交付可投稿图件”的场景；不做统计方法选择。
---

# Sci-Chart-Craft：科研数据图表生成与编辑 Skill

## 用途与适用条件

把**源数据表**（CSV/TSV/JSON/XLSX）变成**可投稿、可复核、可继续编辑**的数据图表，覆盖：柱状图、折线图、散点图、箱线图、热图、多面板组合图；以及“改数据/改样式后重绘”的编辑任务。

适用：输入含真实数据文件与任务说明（目标图型、样式规范、输出契约）；交付要求含可编辑源文件与导出件。不适用：统计检验方法选择、显著性计算（只校验标注含义是否写清）。

## 核心原则

1. **数值必须来自数据文件**：禁止手敲数据。每个图元（柱高、点位置、扇区角、误差线）在 `mapping.json` 中记录 `{file, sheet/column, row, value}`，从图可回溯到数据、从数据可定位到图元。
2. **图例/轴标签与数据严格一致**：图例项 = 数据中的系列列；轴标签必须含单位（从列名或任务说明提取）；刻度量级不得自动换算而不标注。
3. **可编辑源文件**：SVG 导出 `svg.fonttype='none'`（文字是真 `<text>`，可选中替换），同时交付 `chart_spec.json`（数据路径+编码+样式）与绘图脚本，他人改数据重跑即得同图。
4. **中文/特殊字符**：字体回退链（见 resources），缺字体时报告列出替换项，禁止出现方框乱码不报告。
5. **诚实记录**：`result.json` 含 status / sources / uncertainty / change_records；部分完成写明限制。

## 调用方式

```bash
# 1. 解析案例（输出 workdir/case_summary.json）
python3 scripts/parse_case.py /input/case.json /input/task.md --workdir /app/work

# 2. 数据画像：找数据文件、列类型、量级、缺值、建议编码（workdir/data_profile.json）
python3 scripts/profile_data.py /app/work --materials /input

# 3. 生成/更新图表规格（LLM 或人工据 profile 填写；缺失时脚本给出推断默认）
python3 scripts/infer_spec.py /app/work --styles resources/chart_styles.json

# 4. 渲染：matplotlib -> chart.svg（可编辑）+ chart.png（预览）+ mapping.json（图元溯源）
python3 scripts/build_chart.py /app/work --outdir /app/output

# 5. 标注与一致性校验（图例vs系列、轴单位、字体、SVG可编辑性、数据重抽样核对）
python3 scripts/validate_chart.py /app/work /app/output

# 6. 汇总 provenance + result.json
python3 scripts/finalize.py /app/work /app/output
```

编辑任务（已有图+新数据/新样式）：重复 2–6；`chart_spec.json` 中的 `data.revision` 与 `change_records` 记录每次修改。

## 输入输出

输出（`/app/output`）：
- `chart.svg` — 可编辑矢量源文件（真文字、按面板/系列分组的 `<g>`）。
- `chart.png` — 300dpi 预览（按目标预设尺寸）。
- `chart_spec.json` — 数据文件路径、字段映射、图型、样式预设、版本。
- `mapping.json` — 每个图元的源数据定位（file/column/row/value）与屏幕几何，支持双向回溯。
- `validation.json` — 校验项逐项结果（legend_match、axis_unit、font_fallback、svg_editable、data_resample 等）。
- `provenance.json` + `result.json` — 来源、不确定性、修改记录、output_contract 字段。

## 异常处理

- 数据缺列/空值 → 校验报告列出；空值图元跳过并在图注缺失说明，不静默补零。
- 量级异常（如 1e8 混入 1e-3）→ 报告提示核对单位，不自动取对数。
- 标签过长 → 自动换行/缩字号，报告记录改动。
- 字体缺失 → 回退链：Noto Sans CJK SC → Microsoft YaHei → SimHei → DejaVu Sans；报告列出实际使用字体。
- 导出失败 → 保留 spec+脚本，status=`export_failed`，附错误。

## 关键方法

- **图元映射（创新点）**：渲染时把每个 artist 与源 DataFrame 的 `(column, index)` 绑定写入 mapping.json；校验脚本独立重读数据重算几何（如柱高 = 值/ymax × 轴高），与 SVG 中的实际几何抽样比对，发现“画得像但不准”即报错。
- **样式规则化**：期刊预设 = rcParams 集合（resources/chart_styles.json），不是一次性手工调图。
- **数据驱动重绘**：图 = f(spec, data)；改数据重跑 build_chart.py 即同步更新，保证“改数据后图能更新”可验证。

## 限制

- 推断的图型/编码是默认建议，最终以任务说明为准。
- 箱线图/误差线需要原始重复值或预计算列；缺省时降级并注明。
- matplotlib 3.x；XLSX 依赖 openpyxl，缺失时报告并改用 CSV。

## 最小调用示例

见 `resources/example_minimal.md`（示意，非正式案例结果）。

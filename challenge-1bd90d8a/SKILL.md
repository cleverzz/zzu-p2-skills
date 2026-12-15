---
name: sci-chart-craft
description: 从真实 CSV/TSV/JSON/XLSX 生成或编辑科研柱状图（含堆积）、折线图、散点图、箱线图、热图、饼图及同图型/异质多面板图，提供逐图元源行映射、数值复核、误差/单位/图例校验和可编辑 SVG/PNG/PDF。遇到“用源数据画图”“修改科研图表”“核验数值和导出”时必须使用；不代替统计检验方法选择。
---

# Sci-Chart-Craft

## 任务目标

读取 `/input/case.json`、`/input/task.md` 和真实材料，在 `/app/output` 交付实际图稿，而非只给绘图建议。所有数值来自源文件；禁止手敲、补零或根据领域标签猜数据。若任务指定数据文件、图型、期刊尺寸、面板或单位，以任务为准，不以自动推断覆盖。

已有 SVG 应在副本上保留可编辑元素并记录修改；位图无法恢复原始矢量层时明确说明。改数据或样式后必须重跑渲染和校验，不能仅改图面文字。

## 900 秒内的交付优先级

- 只分析任务指定数据表和面板，先走通一轮“实际图稿 → PNG/PDF → validation → finalize”，确保 `/app/output/result.json` 尽早存在；不要为无关数据列或额外图型反复试探。
- 首次完整交付后，针对 `fail`、源值审计和 PNG 目检问题做一轮集中修复；只重跑受影响的后续步骤，不重复生成已经一致的快照和图稿。
- 缺列、重复语义不明或导出工具不可用时，保留真实 spec/已有产物并运行 `finalize.py`，以 `partial` 和具体限制收尾；不得因追求零 warn 而耗尽预算或伪造完成状态。

## 先选择重建或源保留编辑

若 `/input` 含既有 SVG 且任务只是修改标签、颜色、字体或样式，使用下方“源保留编辑”分支，不运行 `build_chart.py` 重画。若数据值、图元位置或系列映射改变，必须走正常数据流水线；不要用文本替换伪造数据更新。所有情况先运行 `parse_case.py`。

## 标准数据出图流水线

```bash
SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work /app/output

python3 "$SKILL_DIR/scripts/parse_case.py" /input/case.json /input/task.md --workdir /app/work
python3 "$SKILL_DIR/scripts/profile_data.py" /app/work --materials /input
python3 "$SKILL_DIR/scripts/infer_spec.py" /app/work --styles "$SKILL_DIR/resources/chart_styles.json"
```

### 复核 chart_spec.json（不可省略）

自动结果只是提案。Agent 必须对照任务和 `/app/work/data_profile.json` 检查 `/app/work/chart_spec.json`，修改后设 `reviewed=true`，并把人工/Agent 修改追加到 `change_records`。

通用字段：

- `data_file`：相对 `/input` 的真实路径；`sheet_name` 可选。
- `chart_type`：`bar` / `line` / `scatter` / `box` / `heatmap` / `pie`。`bar` 可加 `stacked=true`（堆积柱，需任务明确支持；正负段分别从正/负基线累计并警告）；`pie` 用 `x` 作扇区类别、`y` 作源数值，扇区角度与源值成比例，百分比由显示值推导，空值扇区省略而非补零，扇区可在 `mapping.json` 回溯到源行。
- `x`,`y`,`series`：长表字段；`series_columns`：宽表数值系列；`facet`：最多 6 个面板的分类字段（同图型）。
- `panels`：异质多面板（2–6 个），每项可覆盖 `chart_type/x/y/series/series_columns/error_column/x_label/y_label/panel_title` 等，例如 A 面板柱图、B 面板折线。每面板必须有明确的轴标签；面板字母 A/B 自动标注，`mapping.json` 的 `panel` 字段记录所属面板。与 `facet` 互斥，需 Agent 逐项复核。
- `x_label`,`y_label`,`title`：按任务补全科学名称和单位，不能擅自换算量级。
- `aggregation`：默认 `none`。同一柱有多个源行时必须由任务明确支持才可设 `mean`；禁止静默取第一行。源列名叫 `mean` 不等于任务要求再次聚合。设 `show_n=true` 可标注每柱样本量。
- `error_column`：长表预计算误差；宽表用 `error_columns={系列列:误差列}`。散点另支持 `x_error_column`,`y_error_column`。
- `error_type`：`SD` / `SEM` / `95% CI`；若由原始重复值计算，只有 `aggregation=mean` 且任务明确需要时才计算。含义不常见时用 `error_description` 写清，不把未知误差猜成 SD。
- 柱状图的 `significance_column`：源表中已含显著性标记（ns/\*/\*\*/\*\*\*/\*\*\*\*）的列。只逐字渲染源数据标记并在 `mapping.json` 记录 `{column,rows,value}`；同一柱的源标记冲突时不绘制。**不计算任何统计检验、不自动生成星号**。源表无此列时不设该字段。
- `style_preset`：`single_column_300dpi` / `double_column_300dpi` / `slides_16x9`；任务点名期刊时用对应模板 `nature_single_89mm_300dpi`（89mm/7pt/0.5pt）、`nature_double_183mm_300dpi`（183mm）、`cell_single_85mm_300dpi`（85mm）、`science_single_58mm_300dpi`（58mm）；`formats` 默认 `['svg','png','pdf']`，可加 `tiff`。
- 柱状图默认标注实际值（可用 `show_values=false` 关闭）；`show_n=true` 加样本量。整数时间轴用 `x_integer=true` 避免无意义的小数刻度。
- 图例放在数据区上方，不压住点/柱。多面板标题为图例预留空间，仍须打开预览检查。

热图：长表用 `row`,`x`,`heat_value`；宽表用 `series_columns`，可选 `x` 作为行标签。不超过 100 个单元格时默认标注真实值，可设 `annotate=false`。重复单元格不会静默聚合。箱线图保留原始重复值并叠加实际点； facet 图的 A/B 标签、系列颜色和源行会分别记录。

```bash
# 渲染并导出；失败时不得交付空白图或把缺值画成零
python3 "$SKILL_DIR/scripts/build_chart.py" /app/work --outdir /app/output --materials /input

# 独立重读源表，核对每个值、聚合、误差、图例、单位与真实导出参数
python3 "$SKILL_DIR/scripts/validate_chart.py" /app/work /app/output --materials /input

python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

最后必须打开 PNG 和 PDF 预览，检查中文/特殊字符、遮挡、面板对齐、图例、误差和坐标。`validation.json` 有 `fail` 时修复后重跑；确实无法完成则 `status=partial` 并列出限制。单位未由源列或任务声明时保留 warn，不编造单位。

## 源保留编辑分支

在 `/app/work/source_edit_plan.json` 写最小计划：`source_file` 指向输入 SVG；`operations` 支持 `set_text`（按 text id）、`replace_text`（精确旧文本+expected）、`set_attribute`（按 id 修改样式）、`recolor_marker`（同步关系标记颜色）和 `reverse_line`（仅明确需要时）。每项必须有 `source={file,span:[start,end]}`。几何属性被禁止修改，避免把数值编辑伪装成样式编辑。

```bash
python3 "$SKILL_DIR/scripts/edit_source.py" /app/work/source_edit_plan.json --materials /input --out /app/output/chart.svg
python3 "$SKILL_DIR/scripts/export_svg.py" /app/output/chart.svg --formats png,pdf --params "$SKILL_DIR/resources/chart_styles.json"
python3 "$SKILL_DIR/scripts/validate_source_edit.py" /app/work /app/output --base-name chart
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

额外输出原图 `source_original.svg`、计划和逐项修改报告；回读替换文案的来源区间、重放编辑计划，并逐项比较原图与成图几何。`reverse_line` 可处理单条开放的 M/L/H/V/Q/C 路径；有多条边时指定具体边 ID。此分支的 `mapping` 字段指向实际修改溯源报告；若需数值级映射，必须回到数据出图流水线。

## 复核图元和数据版本

在 `mapping.json` 的 `source_index[字段名][从0开始的数据行号]` 查图元编号，按 `elements` 的 `id` 回查行、系列和面板。柱、扇区及热图格的编号对应 SVG 组；共用曲线的点用行号和坐标定位。`file_versions` 核对源表、快照与导出版本，`bidirectional_mapping` 核对行和组别，`svg_geometry_and_labels` 检查柱高、颜色及图例。修改数据后从解析重跑；修改图面请更新工作单重绘。显著性冲突和未标明误差含义须回查来源。

## 交付物

- `chart.svg`：`svg.fonttype=none`，真实 `<text>`，可继续编辑。
- `chart.png`：按预设实际像素宽度和 DPI 元数据导出，RGB 色彩；`chart.pdf`：真实 PDF，TrueType 字体设置；可选 `chart.tiff`（LZW）。
- `chart_spec.json`：数据文件、编码、样式、聚合、误差语义、版本与修改记录。
- `mapping.json`：每个点/柱/热图单元/箱线原始点的 `{column,row/rows,value}`，以及实际显示坐标或边界；聚合值另存 `source_values` 和 `aggregation`。
- `validation.json`：独立源值审计、图例、轴单位、误差语义、字体、空值、SVG 可编辑性、PDF 文件头和 PNG 像素/DPI/RGB 检查。
- `chart_caption.txt`：与图一致的图型、轴、面板、聚合、误差、样本量和源版本说明。
- `source_data.*`：实际使用的源数据快照；`mapping.json` 和 `provenance.json` 记录其 SHA-256，校验器重新计算确认。
- `provenance.json`：源文件 SHA-256、源版本、样式和复现方法。
- `result.json`：`case_id`、`status`、`main_result`、`sources`、`uncertainty`、`change_records`，并将原 `output_contract` 已知字段填为真实顶层值，不再把 `editable_source/exports/mapping` 错写为 null。

## 依赖与异常处理

生成分支需要 Python 3、pandas、numpy、matplotlib；源图编辑后可用 CairoSVG、rsvg-convert、Inkscape 导出，亦支持 ImageMagick 的 PNG 和已安装 Chromium/Edge 的 PDF 后备，PDF 证据定位依赖 pdftotext；XLSX 需 openpyxl；PNG/TIFF 的 RGB 与 LZW 处理需 Pillow。字体现有回退为 Noto Sans CJK SC → Microsoft YaHei → SimHei → PingFang SC → DejaVu Sans，实际使用字体写入报告。

- 缺列、无法读取、无可用数值列、重复柱但未指定聚合、重复热图单元格：停止错误渲染，保留 spec/profile，并明确需要人工决定的字段。`build_chart.py` 会写出带异常类型的 `mapping.json` 和失败 `validation.json`，而不是未捕获退出；随后运行 `finalize.py` 留下 `status=partial`，并避免使用上一次渲染的旧图。
- 空值和非法数值：跳过对应图元并报告；绝不填零。
- 超过 4 个数量级：提示核对单位/尺度，不自动取对数。
- 长标签：换行或旋转；多面板拥挤时按任务改用双栏，不隐藏内容。
- 导出失败：保留可编辑源文件和 spec，`status=partial`，不得伪造文件头或检查结论。

## 方法与边界

样式集中在 `resources/chart_styles.json`（含通用与 Nature/Cell/Science 期刊栏宽模板）；配色使用色盲友好序列。校验器不读取渲染器的自报结论作为真值，而是重新加载源表并重算均值、SD/SEM、箱线四分位数及误差列。 Skill 不负责判断统计检验是否适当；显著性只渲染源表已有标记，不做检验、不造星号。

最小示例见 `resources/example_minimal.md`；三个数据形态自测题集见 `resources/case_gallery.md`；交付前逐项核对 `resources/checklist.md`；方法改进与创新边界见 `resources/method_notes.md`。均为示例与规范，不是正式案例答案。

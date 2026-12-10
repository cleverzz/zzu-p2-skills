# 案例题集（示意，非正式案例结果）

三个覆盖常见数据形态与图型的迷你题集，用于自测数据出图流水线和源保留编辑分支。输出描述均为示意，不构成正式答案。

## 案例 A：带误差的柱状图（宽表 + 预计算误差）

输入 `/input/assay.csv`：

```csv
group,mean_expr,sd
control,1.00,0.12
treatment,2.35,0.20
```

任务："绘制各组表达量均值，误差为 SD"。复核要点：`chart_type=bar`，`series_columns=[mean_expr]`，`error_columns={mean_expr:sd}`，`error_type=SD`（由任务文字明确，不猜）；每柱标注真实值与样本量（若源表有 n 列则 `show_n=true`）。

示意输出：柱高=源值逐项一致；`mapping.json` 每柱含 `{column,row,value}` 与误差来源；`validation.json` 重算 SD 语义一致。

## 案例 B：长表热图（行列 + 单元格数值）

输入 `/input/expr_long.csv`：

```csv
gene,timepoint,log2fc
GeneA,0h,0.0
GeneA,6h,1.2
GeneB,0h,0.0
GeneB,6h,-0.8
```

任务："绘制基因 × 时间点的 log2 fold change 热图并标注数值"。复核要点：`heatmap` 长表用 `row=gene, x=timepoint, heat_value=log2fc`；重复单元格不静默聚合；色阶以 0 为锚点（正负双色），图例注明 log2fc。

示意输出：每个单元格标注真实值；图例行/列标签与源字段一致；色阶映射写入 `chart_spec.json`。

## 案例 C：双面板折线（facet + 整数时间轴）

输入 `/input/growth_wide.csv`：

```csv
day,ctrl_rep1,ctrl_rep2,drug_rep1,drug_rep2
0,1.0,1.1,1.0,0.9
1,1.3,1.2,0.8,0.7
2,1.6,1.5,0.5,0.6
```

任务："按处理分组绘制两条重复曲线，不做平均"。复核要点：`aggregation=none`（任务明确不做平均，禁止默认 mean）；`facet` 按处理分 2 面板；`x_integer=true`；每面板图例只含本面板系列。

示意输出：`mapping.json` 每点可回溯到 `rep` 列行号；面板 A/B 标签不遮刻度；校验器重读源表核对 8 个点。

## 案例 D：异质双面板（柱图 + 折线）

输入 `/input/combo.csv`：

```csv
day,control,drug,score
0,1.0,1.0,0.10
1,1.2,0.9,0.15
2,1.5,0.6,0.22
3,1.9,0.4,0.30
```

任务："Panel A 绘制 control/drug 随时间的折线；Panel B 绘制 score 柱状图"。复核要点：用 `panels` 而非 `facet`（图型不同）；每面板写清 `x/y/series_columns` 与 `x_label/y_label`；`mapping.json` 元素带 `panel=A/B`。

示意输出：A/B 字母标注在左上，面板标题不遮图例；校验器逐面板核对轴标签与系列。

## 案例 E：饼图与堆积柱（图型覆盖自测）

输入 `/input/mix.csv`（`cell_type,fraction` 与 `site,bacteria,archaea` 两张表）：

- 饼图：`chart_type=pie`，`x` 为扇区类别、`y` 为源数值；扇区角度与源值成比例，百分比由显示值推导，每个扇区在 `mapping.json` 有 `fraction` 与源行。
- 堆积柱：任务明确"堆积/stacked"时 `stacked=true`；宽表自动转 `series_columns`，长表需 `series` 作堆积维度；正负段分别从正/负基线累计并保留警告，不把不同符号混在同一累加基线上。

示意输出：饼图无边距轴标签；堆积柱每段标注真实值，图例在数据区上方；两者 `n_fail=0`。

## 源保留编辑自测

任取生成的 `chart.svg` 作为输入，任务改为"将图例中 treatment 改为 drug，主色改为 #2166ac"。期望：只走 `edit_source.py`；`replace_text` 带 `expected` 数量；`source_original.svg` 保留；`validate_source_edit.py` 确认元素清单一致。若任务改为"把第 2 天的值改为 3.0"，属于数值变更，必须回到数据流水线，禁止用文本替换伪造。

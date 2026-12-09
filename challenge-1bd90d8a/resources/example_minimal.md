# 最小调用示例（示意，非正式案例结果）

输入 `/input/growth.csv`：

```csv
day,control,treatment
0,1.0,1.0
1,1.2,1.4
2,1.5,2.1
3,1.9,2.8
```

执行 `SKILL.md` 的六步流水线。`infer_spec.py` 提议 `chart_type=line`、`x=day`、`series_columns=[control,treatment]`。Agent 复核任务后设 `reviewed=true`；若任务指定其他图型、标签或单位，先修改 spec 再渲染。

示意输出：

- `chart.svg`：真实 `<text>`，可编辑；`chart.png`：85mm 宽、300dpi、RGB；`chart.pdf`：实际 PDF 文件。`day` 是整数时间轴，不显示 0.5 天刻度。
- `source_data.csv` 和 `chart_caption.txt`：保留源数据快照、SHA-256 及与实际图一致的图注。
- `mapping.json`：8 个点均有 `x/y` 的 `{column,row,value}` 和实际 `display_xy`。
- `validation.json`：8 个源值逐项核对，图例包含 control/treatment，三种必需导出存在。源列和任务都未声明 y 单位时，`axis_labels_units=warn`，不得猜单位。
- `result.json`：顶层 `editable_source=chart.svg`，`exports=[chart.svg,chart.png,chart.pdf]`，`mapping=mapping.json`，状态如实反映检查结果。

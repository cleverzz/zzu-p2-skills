# 最小调用示例（示意，非正式案例结果）

输入：`/input/case.json`、`/input/task.md`、`/input/growth.csv`：

```csv
day,control,treatment
0,1.0,1.0
1,1.2,1.4
2,1.5,2.1
3,1.9,2.8
```

执行六步命令（见 SKILL.md「调用方式」）。`infer_spec.py` 识别 `day` 为时间列，提议折线图、`x=day`、双系列 `control/treatment`；若任务说明指定柱状图，改 `chart_spec.json` 后重跑 4–6 并记录 change_records。

示意输出：
- `chart.svg`（文字为真 `<text>`，可编辑）、`chart.png`（300dpi，85mm 宽）
- `mapping.json`：8 个点的 `{column, row, value}` 定位
- `validation.json`：`legend_vs_series=pass`（两系列均在图中）、`axis_labels_units=warn`（列名无单位标注，需按任务说明核对）
- `result.json`：`status=complete_with_warnings`

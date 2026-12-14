# 最小调用示例（示意，非正式案例结果）

输入材料：

```text
We investigated whether treatment T improves outcome O.
Cells were treated with 5 nM T for 24 h and outcome O was measured.
Outcome O increased by 20% relative to the untreated control.
These findings support T as a candidate for further evaluation.
```

运行 `parse_case.py` 与 `extract_abstract.py` 后，Agent 对照原句复核四个面板：问题=treatment T 是否改善 O；方法=5 nM、24 h、测量 O；结果=相对对照增加 20%；结论=支持进一步评估而非证明临床有效。每条保留原文 span，设 `reviewed=true` 后构建、导出、校验。

示意产物为单页 `graphical_abstract.svg/png/pdf`：问题面板显示培养细胞与问号，方法面板显示样品→处理→测量流程及5 nM/24 h，结果面板以 control=100、treatment=120 的可编辑相对柱状图表达20%增幅，结论面板保留证据边界。附页级 `abstract_spec.json`、布局与导出报告、`provenance.json`、`validation.json` 和真实 `result.json`。缺任一面板、未复核、文字溢出、视觉编码不符、来源回读失败或缺导出均不得标 complete。

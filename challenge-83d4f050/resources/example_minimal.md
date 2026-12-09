# 最小调用示例（示意，非正式案例结果）

输入材料 `mechanism.txt`：

```text
EGF 结合 EGFR。EGFR 磷酸化 AKT。AKT 激活 mTORC1。PTEN 抑制 AKT。AKT 抑制 FOXO。FOXO 上调 PTEN 基因的表达。
```

执行五步命令（见 SKILL.md）。示意输出：
- `pathway.svg`：膜/胞质/核三条区室背景带；EGFR 在 membrane 带；基因（如 PTEN 作为基因被上调时）斜体、蛋白正体；磷酸化边带 P 圆标；FOXO→PTEN→AKT→FOXO 反馈环的 3 条边自动绕行右侧并计入图例。
- `pathway_layout.json`：每边 `{from, to, type, feedback}` 供审计。
- `export_report.json`：分辨率/字号/可编辑性检查。
- `result.json`：`status=complete_with_warnings`（若导出环境无矢量渲染器则记录警告并保留 SVG）。

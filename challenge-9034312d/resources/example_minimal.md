# 最小调用示例（示意，非正式案例结果）

输入材料 `protocol.txt`：

```text
步骤1：样品由进样泵输送进入预热器。步骤2：预热后的物料流入反应釜，同时氮气通入反应釜。
步骤3：反应产物经冷凝器冷却后流入收集罐。步骤4：未反应物料回流至反应釜。步骤5：检测器分析收集罐样品，分析完成后结束。
```

执行五步命令（见 SKILL.md，模式自动判定为 flow）。示意输出：
- `rig.svg`：步骤1–5 编号方框纵向主序列；步骤4→步骤2 回流边自动绕行右侧（虚线红箭头）；结束椭圆节点；"同时氮气通入" 的连接经部件提及映射到步骤2。
- `rig_structure.json`：部件 8（进样泵/预热器/反应釜/氮气/冷凝器/收集罐/未反应物料/检测器）、步骤 5、连接 9，全部带原文 span。
- `validation.json`：`step_order_check=pass`、`loop_consistency=pass`、`inferred_edges=pass`（无凭空补齐）、`terminal_present=pass`。
- `result.json`：`status=complete`

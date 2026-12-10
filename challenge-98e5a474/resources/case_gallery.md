# 案例题集（示意，非正式案例结果）

三个覆盖不同关系结构的迷你题集，用于自测 Skill 的两条分支（生成 / 源保留编辑）。每个案例的输出描述均为示意，不构成正式答案。运行方式与最小示例相同：先 `parse_case.py`，再按任务选择分支。

## 案例 A：实验流程图（时序 + 判断分支）

输入 `/input/protocol.txt`：

```text
采集外周血 → 分离 PBMC → 若细胞活率 >90% 则进行流式染色，否则重新分离 →
上机采集 → 用 FlowJo 分析 → 导出统计结果（n=3 次独立重复）。
```

复核要点：步骤是并列时序不是上下游因果；`若…否则…` 应画成分支，不得抽成实体；`n=3` 是来源数值，只有任务要求显示在图中时才设为 `selected=true`。

示意输出：`diagram.svg` 中步骤按执行顺序排列，分支边用条件标注；`diagram_layout.json` 的 `unresolved_relations=[]`。

## 案例 B：结构关系图（包含与层级）

输入 `/input/structure.txt`：

```text
核糖体由 40S 小亚基和 60S 大亚基组成。60S 大亚基包含 28S rRNA、5.8S rRNA 和 5S rRNA。
eIF4G 同时结合 eIF4E 和 PABP，形成翻译起始复合物。
```

复核要点：组成关系用包含菱形，不能把亚基画成与核糖体并列；`同时结合` 是两个独立 binding 关系，不是三元边；复合物节点命名保留材料原文。

示意输出：包含关系无向、成员归组；`entities_relations.json` 中每条关系带 `file#span`。

## 案例 C：机制示意图（激活/抑制 + 反馈环）

输入 `/input/mechanism.txt`：

```text
Wnt 结合 Frizzled 受体后激活 Dishevelled。Dishevelled 抑制 GSK3β。
GSK3β 抑制 β-catenin 的降解；因此 Wnt 信号升高 β-catenin 稳定性。
β-catenin 入核后促进 Cyclin D1 转录。Axin 促进 GSK3β 与 β-catenin 的结合。
```

复核要点：`抑制降解` 净效应是激活，但必须保留两步因果链（Dishevelled⊣GSK3β、GSK3β⊣降解），不得合并成一条凭空激活边；`β-catenin 入核` 是转运；Axin 的结合是 scaffolding，类型为 binding。

示意输出：前向边定层级，反馈边外侧绕行；`node_overlaps=[]`，交叉计数写入 `diagram_layout.json`。

## 源保留编辑自测

任取上面生成的 `diagram.svg` 作为输入，任务改为"将 PTEN 抑制 AKT 改为 PTEN 激活 AKT，并把该边改为蓝色"。期望：`edit_source.py` 执行 `reverse_line` 不适用（类型变化需重画则走生成分支）；仅改颜色时用 `recolor_marker` 同步箭头颜色；`validate_source_edit.py` 确认 id、文字数、形状数不变，`source_original.svg` 保留。

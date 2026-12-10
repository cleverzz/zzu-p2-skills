# 案例题集（示意，非正式案例结果）

三个覆盖不同通路结构的迷你题集，用于自测生成分支与源保留编辑分支。输出描述均为示意，不构成正式答案。

## 案例 A：膜受体线性通路（跨膜 + 区室）

输入 `/input/receptor.txt`：

```text
EGF 结合 EGFR 的胞外结构域。EGFR 二聚化后自磷酸化。磷酸化的 EGFR 募集并磷酸化 AKT。
活化的 AKT 入核，磷酸化 FOXO1，促进其胞质滞留。
```

复核要点：EGFR 为跨膜受体，材料支持时 `compartment=membrane` 且必须带 `compartment_source`；`募集并磷酸化` 拆成 recruitment 与 phosphorylation 两类关系；`入核` 是 transport，终点区室为 nucleus；不得因名称含 receptor 就猜跨膜，无证据时保持 null。

示意输出：膜用分区通道表示，受体跨膜；胞外→膜→胞质→核的层级方向与材料一致。

## 案例 B：反馈环（负反馈标注）

输入 `/input/loop.txt`：

```text
TCR 激活 CaN。CaN 去磷酸化 NFAT，使 NFAT 入核。入核 NFAT 促进 IL-2 转录。
IL-2 结合 IL-2R 后激活 STAT5。STAT5 抑制 CaN 的活性。
```

复核要点：`STAT5 抑制 CaN` 是关闭前向路径的负反馈边，布局外侧绕行，但不把整个环的每条边都标成反馈；`去磷酸化使入核` 是两步（dephosphorylation + transport），不合并。

示意输出：`pathway_layout.json` 的 `feedback_edges` 只含 STAT5→CaN 一条；`node_overlaps=[]`。

## 案例 C：数据编码通路（颜色映射表达量）

输入 `/input/mechanism_data.txt` + `/input/fc.csv`：

```text
TNF 激活 IKK。IKK 磷酸化 IκB，促进 IκB 降解。NF-κB 入核启动炎症基因转录。
```

```csv
entity,log2fc
IKK,1.8
NF-kB,2.3
```

复核要点：`data_encoding.property=fill` 时，`values` 的每个键必须对应选中实体，数值与来源 span 来自 `fc.csv`；图例注明 log2fc 色阶；未提供数值的实体不参与颜色编码，不猜。

示意输出：IKK、NF-κB 节点按色阶着色并带图例；IκB 无数据不着色；`entities_relations.json` 中每个编码值可回溯。

## 源保留编辑自测

任取生成的 `pathway.svg` 作为输入，任务改为"将 STAT5 抑制 CaN 改为 STAT5 激活 CaN，并把该边改为绿色"。期望：`reverse_line` 不适用（类型变化属重建）；仅改颜色时 `recolor_marker` 同步平头/箭头；`validate_source_edit.py` 确认 id、文字数、形状数不变。改边两端方向时才用 `reverse_line`（支持 `<g id>` 内 line）。

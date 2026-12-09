# 最小调用示例（示意，非正式案例结果）

输入 `/input/mechanism.txt`：

```text
EGF 结合受体 EGFR。EGFR 磷酸化 AKT。AKT 激活 mTORC1，mTORC1 促进蛋白合成。PTEN 抑制 AKT 的磷酸化。
AKT 被激活后入核。AKT 抑制 FOXO 的转录活性。FOXO 上调 PTEN 基因的表达。
```

依次运行 `SKILL.md` 的 `parse_case.py`、`extract_bio.py`。自动输出只是候选，Agent 必须打开原文复核：

- EGF→EGFR 是 binding/undirected；EGFR→AKT 是 phosphorylation，不是普通 activation。
- PTEN→AKT 是 inhibition；`AKT 被激活后入核` 是 AKT→nucleus 的 transport，不得抽成“被激活后”实体。
- FOXO→PTEN 与 PTEN→AKT、AKT→FOXO 构成环，但只将关闭已有前向路径的一条边作为反馈边绕行。
- 若材料明确给出区室，填写 `compartment` 与对应 `compartment_source`；没有定位证据时保持 null。
- 确认目标范围、实体类型、方向和来源后设 `reviewed=true`，再构建、导出、校验和收尾。

示意输出：

- `pathway.svg`：EGF—EGFR（菱形结合）、EGFR→AKT（P）、PTEN⊣AKT、AKT→mTORC1→蛋白合成，以及有来源的转运和反馈关系。
- `pathway_layout.json`：节点类型、区室、边界、反馈边和未解析关系；`node_overlaps=[]`。
- `pathway.png` / `pathway.pdf`：按预设真实导出，失败后不得仅改扩展名冒充。
- `entities_relations.json`、`provenance.json`、`validation.json`、`result.json`：来源、复核、修改、检查和实际状态。

源 SVG 编辑示例见 `SKILL.md` 的 `source_edit_plan.json`；该分支保留 `source_original.svg`，不运行生成器。

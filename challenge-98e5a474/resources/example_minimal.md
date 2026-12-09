# 最小调用示例（示意，非正式案例结果）

输入 `/input/mechanism.txt`：

```text
AKT 激活 mTOR。PTEN 抑制 AKT。mTOR 促进蛋白合成。
```

执行 `SKILL.md` 的六步流水线。复核时应保留 4 个实体（AKT、mTOR、PTEN、蛋白合成）和 3 条关系；37°C、24 h 等数值若与目标图无关，保持 `selected=false`。

示意输出：

- `diagram.svg`：AKT→mTOR（activation，蓝色箭头）、PTEN⊣AKT（inhibition，红色平头）、mTOR→蛋白合成；每个节点和边都有原文 `file#span`。
- `diagram_layout.json`：节点边界和连线清单，`node_overlaps=[]`，未解析关系应逐项修复。
- `diagram.png` / `diagram.pdf`：按预设实际导出；失败则明确报告，不能仅改扩展名。
- `entities_relations.json`、`provenance.json`、`validation.json`、`result.json`：来源、修改、检查和实际状态。

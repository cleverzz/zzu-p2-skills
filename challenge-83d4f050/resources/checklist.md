# 机制图科学复核清单

交付前逐项核对；任何一项不通过都不得将 `result.json` 标为 complete。与 `validate_diagram.py` 互补：脚本查来源、结构与导出，本清单查生物语义。

## 实体与命名（对应结果正确性）

- [ ] 基因斜体、蛋白正体；同名基因与蛋白已拆分 ID 并用 `from_id/to_id` 明确连接，或记录 `ambiguity_resolved=true` 理由。
- [ ] 复合物与其成员不混用；家族成员未擅自合并；别名不与原文实体混名。
- [ ] 每个实体带 `kind_detail`（gene/protein/complex/cell_type/biological_process/compartment）。
- [ ] 区室仅在有 `compartment_source` 时填写；跨膜受体有定位证据才跨膜，无证据保持 null 并显示 unspecified。

## 相互作用与方向（对应结果正确性）

- [ ] 激活=箭头、抑制=平头、结合=无向菱形、磷酸化/泛素化/乙酰化/甲基化/SUMO化各带 P/Ub/Ac/Me/Su 徽标、切割与降解=灰色平头、募集/转运为虚线箭头，图例逐项对应。
- [ ] `A 被 B 抑制` / `A is inhibited by B` 方向为 B→A；英文多词实体完整（如 `protein synthesis`、`Cytochrome c` 不截断）。
- [ ] 去磷酸化/募集/转运等复合描述已拆成最小关系，不合并成凭空边。
- [ ] 证据强度或不确定性已标注：推断关系写入 `uncertainty`，来源冲突保留两处证据。

## 通路与图面（对应任务完成度）

- [ ] 上下游方向、受体→胞内→核内层级与材料一致；并行分支并列展示。
- [ ] 反馈环只有关闭前向路径的一条边作为反馈边绕行。
- [ ] 图例项与图中箭头/平头/菱形/P/Ub/颜色编码逐一对应；数据编码的色阶注明数值含义与来源。
- [ ] 指定 figure03 时，范围外机制保持 `selected=false`。

## 可编辑与导出（对应可核验性）

- [ ] SVG 真实 `<text>`，按 compartments/edges/nodes/legend 分组，关键图元带 `<!-- src:file#span -->`。
- [ ] PNG/PDF 真实导出，PDF MediaBox 物理栏宽与预设一致并区分矢量/位图后备；未指定栏宽时 auto 预设的缩放字号/线宽合规，指定模板时不覆盖任务要求；`provenance.json` 含源 SHA-256。
- [ ] `source_anchor_integrity=pass`：实体/别名、关系证据、区室与数值均在所引原文区间，材料解析后哈希未变化；不能只凭字段存在或 reviewed=true 通过。
- [ ] 目检图例文字不越框、膜线不穿区室标题、修饰徽标贴合实际边；布局审计包含曲线和反馈正交路径，不只检查直线。
- [ ] 编辑类任务：id/文字数/形状数不变，`source_original.svg` 保留，每项操作有来源 span，替换文本实际出现在该区间。
- [ ] `validation.json` 无 fail；`result.json` 状态如实，`uncertainty` 列出未解决歧义。

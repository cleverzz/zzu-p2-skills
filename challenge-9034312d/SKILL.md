---
name: lab-rig-draw
description: 从实验装置清单、工艺步骤描述、材料流向和技术路线材料生成与编辑装置图、流程图、流向图和技术路线图。支持部件-接口抽取、编号步骤主序列/并行支路/循环回流结构、流向方向校验（禁断头反向箭头）、阶段-里程碑泳道路线图的表达，输出可编辑分层 SVG 与期刊/汇报导出件。
---

# Lab-Rig-Draw：实验装置与技术路线图 Skill

## 用途与适用条件

把实验类材料（装置清单、装配说明、方法段落、工艺步骤、技术路线文字）转成**部件可核对、连接成立、顺序与正文一致、可继续编辑**的图稿。三种图型：
- `apparatus` 装置图：部件 + 接口 + 连接关系（管路/线路），支持局部放大标注
- `flow` 流程图：带编号步骤、主序列、并行支路、循环回流、终止条件
- `route` 技术路线图：阶段 / 里程碑 / 输入输出 / 依赖关系的泳道布局

不适用：数据分析与拟合、实验方案科学合理性判断、期刊排版。

## 核心原则

1. **部件与连接必须来自材料**：连接只允许材料中明示的接口对；材料没说的连接标 `inferred` 并在 validation 中列出，禁止"凭空补齐管路"。指定目标图时保留相关论文/方法证据，排除其他编号图件及不能按科学文本读取的二进制文件，并把纳入/排除理由写入 `material_scope`。
2. **流向方向可检验**：方向词（流入/流出/进入/通向/回流/进口/出口/feeding/inlet/outlet）映射箭头方向；校验脚本检查无断头、无反向（A→B 与 B→A 冲突时报告）。
3. **步骤编号与正文一致**：抽取步骤按材料出现顺序编号；validation 输出 `step_order_check`——图内编号顺序 vs 正文顺序逐条对照。
4. **结构语义**：并行（"同时/并行/meanwhile"分支）、循环（"回流/循环/repeat"回边）、终止（"结束/终止/until"终止节点）自动识别并在图例注明。
5. **可编辑与导出**：SVG 真文字、按部件/步骤分 `<g>`；PNG/PDF 导出附参数检查。

## 900 秒交付优先级

按所选生成或源编辑分支，先完成一轮“图稿→真实导出→validation→finalize”，确保 `result.json` 尽早存在；再针对 fail 和 PNG 目检集中修复，不反复全量抽取或重画。工具或材料问题无法解决时保留真实产物并以 `partial` 收尾，不为零 warn 耗尽预算。

## 调用方式

```bash
SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/parse_case.py" /input/case.json /input/task.md --workdir /app/work
python3 "$SKILL_DIR/scripts/extract_rig.py" /app/work --materials /input
# Agent 对照材料复核 material_scope、部件/同类实例、ports 接口与 side、parameters 数值/单位、insets、方向、步骤、phases/里程碑和 parallel_groups，设 reviewed=true 再构建
python3 "$SKILL_DIR/scripts/build_rig.py" /app/work --outdir /app/output --mode flow
python3 "$SKILL_DIR/scripts/export_check.py" /app/output/rig.svg --formats png,pdf --params "$SKILL_DIR/resources/journal_presets.json"
python3 "$SKILL_DIR/scripts/validate_flow.py" /app/work /app/output
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

示例以 `--mode flow` 展示；实际运行必须按任务改为 `apparatus`、`flow` 或 `route`，不得把装置图或技术路线图默认跑成流程图。先导出再校验，确保 `required_exports` 检查的是本次真实文件。

PDF 必须用 PDF 文本工具实际读取。若指定 figure03，只处理目标图及相关材料，不把整篇论文的其他装置混入。自动候选必须经 Agent 对照原文复核。

## 源保留编辑

若输入含既有 SVG 且任务为编辑/修改，不运行 `build_rig.py` 重画。先检查真实元素 ID，在 `/app/work/source_edit_plan.json` 写最小操作，每项带 `source={file,span:[start,end]}`。支持 `set_text`、`replace_text`、`set_attribute`、`recolor_marker`、`reverse_line`，改边色时同步 marker，禁止增减元素或改 ID。

```bash
python3 "$SKILL_DIR/scripts/edit_source.py" /app/work/source_edit_plan.json --materials /input --out /app/output/rig.svg
python3 "$SKILL_DIR/scripts/export_check.py" /app/output/rig.svg --formats png,pdf --params "$SKILL_DIR/resources/journal_presets.json"
python3 "$SKILL_DIR/scripts/validate_source_edit.py" /app/work /app/output --base-name rig
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

保留 `source_original.svg`、编辑计划和 `source_edit_report.json`，核对原图与编辑图的 ID、文字数、形状数一致。

## 输入输出

`/app/output`：`rig.svg`（分层源文件）、`rig.png/pdf`、`rig_structure.json`（material_scope、部件/ports/parameters/insets/步骤/边清单+来源）、`rig_layout.json`（接口锚点、参数映射、真实放大与几何审计）、`validation.json`、`provenance.json`、`result.json`。

## 异常处理

- 接口缺失（材料只提到部件未提连接）→ 图保留清单部件并在 `apparatus_unconnected_parts` 警告，不补连接；边引用了不存在的 `from_port/to_port`、接口方位冲突或局部放大目标无法定位时校验失败，必须先修正结构化工作单。
- 生成模式 `reviewed=false`、参数数值/单位不在所引来源区间、参数显示数量不符、节点重叠、连线穿过无关节点或接口标签冲突时均为失败，不得到 `complete`；密集装置可在复核后的 `layout.positions` 中给出人工坐标并重新构建。
- 步骤描述矛盾（两处编号冲突）→ 保留两处原文，采用先出现者，矛盾写入 uncertainty。
- 图元过多 → 按材料段落拆多面板，报告记录。
- 材料不含任何流向词 → 流向边标 `direction=unspecified`，validation 提示人工核对。

## 关键方法

- **连接对抽取**：`部件A + 连接动词(连接/通过/经/接入/通向) + 部件B`，连接词表见 resources/rig_lexicon.json。
- **流程拓扑**：按材料语序建立主链；"同时/并行"产生兄弟分支，并在 `parallel_groups` 中由 Agent 核对分支成员（如 `[["step2","step3"]]`），构建时真正同排并列；未指定分组时不把后续步骤擅自并列，步骤内的同时输入仍保留在原步骤语义中。"回流/循环"产生指向祖先节点的回边（右侧绕行）；"结束/终止"节点为汇。
- **技术路线布局**：`phases[]` 使用 `{id,name,goal,methods,milestones,source}`，按阶段从左到右排列并连接来源支持的依赖；只有 `milestones` 非空才画菱形，缺失项进入警告，文本无法容纳时记 `route_overflow`，不静默截断。未提供 phases 时可由 Agent 已复核的步骤转换。
- **装置结构**：`apparatus_lib.py` 从明确的装置/设备/部件清单提取独立部件，以完整来源标签区分同类实例；`parts[].ports[]` 记录 `{id,name,direction,side,source}`，边可用 `from_port/to_port` 绑定接口。装配关系按稳定分层列布局，来源明确的 top/bottom/left/right 优先，未说明方位时入口默认左、出口默认右。接口圆点与连线端点共用坐标并写入 `interface_bindings`。仅有“连接”时画无箭头实线，只有材料明示流向时才加箭头；合法的 forward/back 回流对不按方向冲突处理。
- **参数与图元**：`parts[].parameters[]` 使用 `{id,name,value,unit,source}`，只抽取“部件+参数=数值+单位”候选，参数在部件上方显示并随局部放大保留；校验器读取真实来源区间，逐项核对数值、单位及渲染数量。泵、容器、反应器、阀门、检测器等只使用由部件名称确定的可编辑外部符号，不补画未说明的内部结构。
- **局部放大**：材料明确的“局部放大/inset”生成 `insets[]={id,target,title,details,source}` 候选；Agent 必须确认 `target` 是既有部件全名，且细节文字来自来源。渲染器通过 `<use>` 以 1.25 倍复用原部件组，保留同一图元、接口和参数，并以来源区间记录 `geometry_reuse/scale`；不虚构内部结构。缺失目标、来源或文字溢出均不能通过校验。
- **几何审计**：`rig_layout.json` 记录部件/本体包围盒和边段，检查节点重叠、边穿无关节点及上下接口标签冲突。通过后仍须渲染 PNG 目检；失败时优先按材料分组或调整 `layout.positions`，不得隐藏问题。

## 限制

- 复杂装置的三维位置关系降级为二维拓扑图并注明；通用装置符号只表达部件类别和外部连接，不是工程尺寸图或内部结构证据。
- 完全相同的部件标签在清单中重复出现时写入 `apparatus_ambiguities`，不得静默合并为一个实体；Agent 须依据材料确认是重复提及还是独立实例，记录处理后清空该项。
- 自动布局不保证复杂拓扑零交叉；接口绑定和文字溢出校验不能替代导出后的逐图目检。
- 正则抽取的部件端点可能带有"预热后的/同时"等修饰语；Agent 必须按原文清理或确认别名，不能把长句端点静默当成新部件。

## 最小调用示例

见 `resources/example_minimal.md`（示意，非正式案例结果）。

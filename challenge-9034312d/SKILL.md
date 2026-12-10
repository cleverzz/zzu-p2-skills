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

1. **部件与连接必须来自材料**：连接只允许材料中明示的接口对；材料没说的连接标 `inferred` 并在 validation 中列出，禁止"凭空补齐管路"。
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
# Agent 对照材料复核部件、方向、步骤、phases/里程碑和 parallel_groups，设 reviewed=true 再构建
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

`/app/output`：`rig.svg`（分层源文件）、`rig.png/pdf`、`rig_structure.json`（部件/步骤/边清单+来源）、`validation.json`、`provenance.json`、`result.json`。

## 异常处理

- 接口缺失（材料只提到部件未提连接）→ 图只画部件，validation 记 `missing_connections`。
- 步骤描述矛盾（两处编号冲突）→ 保留两处原文，采用先出现者，矛盾写入 uncertainty。
- 图元过多 → 按材料段落拆多面板，报告记录。
- 材料不含任何流向词 → 流向边标 `direction=unspecified`，validation 提示人工核对。

## 关键方法

- **连接对抽取**：`部件A + 连接动词(连接/通过/经/接入/通向) + 部件B`，连接词表见 resources/rig_lexicon.json。
- **流程拓扑**：按材料语序建立主链；"同时/并行"产生兄弟分支，并在 `parallel_groups` 中由 Agent 核对分支成员（如 `[["step2","step3"]]`），构建时真正同排并列；未指定分组时不把后续步骤擅自并列，步骤内的同时输入仍保留在原步骤语义中。"回流/循环"产生指向祖先节点的回边（右侧绕行）；"结束/终止"节点为汇。
- **技术路线布局**：`phases[]` 使用 `{id,name,goal,methods,milestones,source}`，按阶段从左到右排列并连接来源支持的依赖；只有 `milestones` 非空才画菱形，缺失项进入警告，文本无法容纳时记 `route_overflow`，不静默截断。未提供 phases 时可由 Agent 已复核的步骤转换。
- **装置布局**：部件按材料中提及顺序网格排布，连接按接口词靠近对齐；`inset` 局部放大框由材料中的"放大/细节/inset"触发。

## 限制

- 复杂装置的三维位置关系降级为二维拓扑图并注明。
- 自动布局不保证零交叉，交叉数写入 validation。
- 正则抽取的部件端点可能带有"预热后的/同时"等修饰语；Agent 必须按原文清理或确认别名，不能把长句端点静默当成新部件。

## 最小调用示例

见 `resources/example_minimal.md`（示意，非正式案例结果）。

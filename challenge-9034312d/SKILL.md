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

## 调用方式

```bash
python3 scripts/parse_case.py /input/case.json /input/task.md --workdir /app/work
python3 scripts/extract_rig.py /app/work --materials /input     # 部件/步骤/流向抽取
python3 scripts/build_rig.py /app/work --outdir /app/output --mode flow|apparatus|route
python3 scripts/validate_flow.py /app/work /app/output          # 编号对照/断头/反向/断言语义
python3 scripts/export_check.py /app/output/rig.svg --formats png,pdf
python3 scripts/finalize.py /app/work /app/output
```

## 输入输出

`/app/output`：`rig.svg`（分层源文件）、`rig.png/pdf`、`rig_structure.json`（部件/步骤/边清单+来源）、`validation.json`、`provenance.json`、`result.json`。

## 异常处理

- 接口缺失（材料只提到部件未提连接）→ 图只画部件，validation 记 `missing_connections`。
- 步骤描述矛盾（两处编号冲突）→ 保留两处原文，采用先出现者，矛盾写入 uncertainty。
- 图元过多 → 按材料段落拆多面板，报告记录。
- 材料不含任何流向词 → 流向边标 `direction=unspecified`，validation 提示人工核对。

## 关键方法

- **连接对抽取**：`部件A + 连接动词(连接/通过/经/接入/通向) + 部件B`，连接词表见 resources/rig_lexicon.json。
- **流程拓扑**：按材料语序建立主链；"同时/并行"产生兄弟分支（并列布局）；"回流/循环"产生指向祖先节点的回边（右侧绕行）；"结束/终止"节点为汇。
- **装置布局**：部件按材料中提及顺序网格排布，连接按接口词靠近对齐；`inset` 局部放大框由材料中的"放大/细节/inset"触发。

## 限制

- 复杂装置的三维位置关系降级为二维拓扑图并注明。
- 自动布局不保证零交叉，交叉数写入 validation。

## 最小调用示例

见 `resources/example_minimal.md`（示意，非正式案例结果）。

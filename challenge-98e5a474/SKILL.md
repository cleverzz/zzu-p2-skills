---
name: sci-diagram-craft
description: 从论文、任务说明、表格或既有图稿生成和编辑科研示意图/机制图/流程图，交付可编辑 SVG、PNG/PDF、实体关系来源映射与布局/导出校验。遇到“根据材料画机制图”“编辑 figure/示意图”“保留来源和可编辑文件”时必须使用；不用于统计方法选择或艺术插画。
---

# Sci-Diagram-Craft

## 必须完成的实际任务

读取 `/input/case.json`、`/input/task.md` 和 `/input` 下全部真实材料，完成当前案例的图稿，而不是只给建议或代码。最终结果写入 `/app/output`，中间文件写入 `/app/work`。若指定 figure03 或某段正文，只画该目标范围，不把整篇论文的所有缩写堆进图中。

科学正确性优先于模板美观：实体名、关系类型、方向、层级、数值与单位必须来自输入。不得凭领域常识补全看似合理的通路。PDF 必须用 PDF 文本工具读取；扫描图用 OCR/渲染工具查看。若输入含可编辑 SVG，应在原文件副本上做源保留编辑，不无故重绘；位图/PDF 无法恢复原图层时，在 `uncertainty` 说明。

## 900 秒内的交付优先级

- 只深入复核当前任务和目标 figure 所需材料，不把时间耗在全文无关闭系的整理上。按下方生成或源保留编辑分支，先走通一轮“实际图稿 → PNG/PDF → validation → finalize”，确保 `/app/output/result.json` 尽早存在。
- 首次完整交付后，再针对 `fail` 和 PNG 目检发现的问题做一轮集中修复；只重跑受影响的后续步骤，不反复全量抽取或重画已通过的内容。
- 工具缺失或科学问题无法解决时，保留真实 SVG/已有导出并运行 `finalize.py`，以 `partial` 和具体限制收尾；不得因追求零 warn 而耗尽预算或伪造完成状态。

## 先选择生成或源保留编辑

若 `/input` 含既有 SVG 且任务是 edit/modify/adjust/编辑/修改，**不得运行 build_diagram.py 重画**，使用下方“源保留编辑”分支。只有生成新图，或源文件为不可恢复图层的位图/PDF时，才进入重建流水线。所有情况先运行 `parse_case.py`。

## 标准生成流水线

以下命令中的 Skill 路径是评测环境的绝对路径，不依赖当前工作目录：

```bash
SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work /app/output

# 1. 递归清点真实材料、约束、输出契约和源文件版本/哈希
python3 "$SKILL_DIR/scripts/parse_case.py" /input/case.json /input/task.md --workdir /app/work

# 2. 从 case/task/文本/表格/PDF 提取带原文 span 的候选
python3 "$SKILL_DIR/scripts/extract_entities.py" /app/work --materials /input
```

### 科学内容复核（不可省略）

打开 `/app/work/entities_relations.json`，对照原材料逐项检查后再画。若任务指定 figure03，先按图号、页界、段落界隔离目标图注及引用段落。检查 `scope_ranges`，用原文字符位置复核相邻图注及跨页续行。若返回 `review_targets`，按 `page_hint` 打开原图核实隐含关系，`excerpt` 仅作定位，保留无法核实的限制。遇到 `needs_coreference_review`，候选默认关闭；核对上下句，确认指代后写明 `coreference_reason` 并选中两端实体，歧义保留在不确定性中。若目标范围识别失败，Agent 必须手工定位，不能直接全选：

- `relations[]`：`from` 是作用发出端，`to` 是接收端；`A 被 B 抑制` 必须是 `from=B,to=A,type=inhibition`。`binding` 必须为 `direction=undirected`，其余关系为 `forward`。符号与类型一一对应：激活=箭头、抑制=平头、结合=无向菱形、包含=菱形、磷酸化/泛素化带 P/Ub 徽标、转运=青色虚线箭头、降解=灰色平头；并列步骤用 sequence，不能把并列画成上下游。
- 证据强度：材料中的“可能/提示/预测/may/predicted”等关系设 `evidence_strength=inferred`，图中用点线并进入 inferred 图例；否定句不得生成正向关系。
- `entities[]`：只保留目标图需要的实体为 `selected=true`；无关缩写、参考文献编号和整篇论文中的其他机制设为 `false`。`unit_value` 默认不成为机制节点，只有确需显示在图中的源数值才设为 `true`。若候选含 `ambiguous=true` 或 `case_variants`，必须依据来源和命名规范拆分实体或确认别名，并记录 `ambiguity_resolved=true` 及理由；不得静默合并大小写不同的科学名称。
- 自动候选漏掉的关系可由 Agent 补入，但每项必须带 `evidence` 和 `source={file,span:[start,end]}`；不确定关系宁可不画并写入 `uncertainty`。允许把编辑理由追加到 `change_records`。
- 数值：`data_values[]` 只保留真实来源数值（如"X 上调 2.5 倍"）。需要颜色编码时设 `data_encoding={"property":"fill","label":"...","values":{"e0":2.5},"sources":{"e0":{"file":"…","span":[…]}}}`；每个值必须对应选中实体、真实数值和来源，不猜数。图例会同步渲染蓝—白—红色阶及数值范围，改数据后重跑即同步。
- 标题写入顶层 `title`。若已有源图，记录保留、删除和修改的元素，保持原实体命名与单位。完成上述逐项复核后必须设 `reviewed=true` 并追加 `change_records`；未复核候选会继续渲染以便检查，但最终 `status=partial`。

```bash
# 3. 分层布局：前向边定层级，反馈边外侧绕行，文字自动换行，输出几何审计
# 指定版宽时构建和导出传相同的 --preset，例：science_single_58mm_300dpi
python3 "$SKILL_DIR/scripts/build_diagram.py" /app/work --out /app/output/diagram.svg --preset auto

# 4. 指定期刊/模板优先；未指定时 auto 按字号线宽依次试单栏、双栏、300 mm 海报
python3 "$SKILL_DIR/scripts/export_check.py" /app/output/diagram.svg \
  --formats png,pdf --params "$SKILL_DIR/resources/journal_presets.json" \
  --preset auto

# 5. 独立检查来源覆盖、关系漏画、方向符号、重叠、交叉和实际导出文件
python3 "$SKILL_DIR/scripts/validate_diagram.py" /app/work /app/output

# 6. 汇总 result.json，顶层 output_contract 字段必须填实际值
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

任何一步失败都要保留已有产物，修复后重跑后续步骤。不要用空白 SVG 或伪造导出状态充数。最后打开 PNG/PDF 预览检查遮挡、乱码、箭头与文字，再读 `validation.json`；存在 `fail` 时必须修复，或将 `status=partial` 并明确限制。

## 源保留编辑分支

先检查 SVG 的真实元素 id 和文本，在 `/app/work/source_edit_plan.json` 写最小修改计划。每项操作必须带任务或原文的 `source={file,span:[start,end]}`；匹配数量不唯一时脚本会停止，不会猜测：

```json
{
  "source_file": "figure03.svg",
  "operations": [
    {"op":"set_text", "id":"label-A", "text":"新标签", "source":{"file":"task.md","span":[10,20]}},
    {"op":"set_attribute", "id":"edge-A-B", "attribute":"stroke", "value":"#b2182b", "source":{"file":"task.md","span":[21,35]}},
    {"op":"reverse_line", "id":"edge-A-B", "source":{"file":"paper.txt","span":[100,120]}}
  ]
}
```

`replace_text` 可按精确旧文本和 `expected` 数量替换；`recolor_marker` 按 marker id 同步箭头/平头颜色，避免红连线仍配蓝箭头。`set_attribute` 禁止修改几何属性；`reverse_line` 支持 line 和单条开放路径（M/L/H/V/Q/C 及相对指令）。反向时倒序保留控制点。目标优先填边本身的 id；闭合、多子路径、弧线或含多个候选的组需先人工定位。`target_geometry` 对原图和成图逐一比对形状和坐标。编辑不得增减元素或改变 id。

```bash
python3 "$SKILL_DIR/scripts/edit_source.py" /app/work/source_edit_plan.json --materials /input --out /app/output/diagram.svg
python3 "$SKILL_DIR/scripts/export_check.py" /app/output/diagram.svg --formats png,pdf --params "$SKILL_DIR/resources/journal_presets.json" --preset auto
python3 "$SKILL_DIR/scripts/validate_source_edit.py" /app/work /app/output --base-name diagram
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

输出额外保留 `source_original.svg`、`source_edit_plan.json` 和 `source_edit_report.json`，校验原/编辑文件的元素清单、来源证据和实际导出。

## 交付物

- `diagram.svg`：真实 `<text>` 与 `<tspan>`，按 title/edges/nodes/legend 及每个实体/关系分组；关键元素有 `<!-- src:file#span -->`。
- `diagram.png`、`diagram.pdf`：实际打开过的预览/导出件；PNG 记录像素、DPI 元数据和 RGB 色彩模式。
- `entities_relations.json`：科学内容清单，含选中状态、证据、来源、置信度与修改记录；生成模式的 `mapping` 也指向此文件。
- `diagram_layout.json`：节点边界、连线方向、反馈边、未解析关系、节点重叠、直线/曲线/反馈路径交叉与穿节点、图例边界及徽标位置。
- `diagram.export_report.json`、`validation.json`：实际导出与逐项校验，不把 warn 当 pass。
- `provenance.json`：源文件 SHA-256、源版本、图元到来源映射、复现方法。
- `result.json`：`case_id`、`status`、`main_result`、`sources`、`uncertainty`、`change_records` 以及原 `output_contract` 的全部顶层字段。已知字段填实际路径/列表，未知字段才为 null 并解释。

## 密集关系和小版面

生成和导出使用同一 `--preset`。纯激活、抑制、因果网络在关系至少10条且多于实体数、无着色或孤立节点时，默认按起点分面；`--layout network` 保留整体拓扑，`--layout branches` 对符合条件的稀疏图也请求分面。单栏一列、双栏至多三列。每面最多五条边，相同标签重复显示时仍对应同一实体，查 `diagram_layout.json` 的 `panels`、`panel_instances` 及每条边的来源。若任务强调环路空间位置，优先整体拓扑。复杂图仍需核查字号、线宽和页高。

## 复核后交付

- 引用 `source.span=[起点,终点)`，按脚本读取文本的字符位置计数，关系引用要包括两端和谓词。实测数据给出单位，别名填写 `aliases`。来源发生变化时从解析重新运行，复核数据、色标与图注。对于逐行编号的流程，保留步骤说明与编号，分支条件由 Agent 对照材料明确写入工作单。包含关系用父级指向子级；`is part of` 反向理解。
- `source_anchor_integrity` 检查来源哈希、引用区间、实体和数值，`svg_semantics` 比对成图符号、端点、文字和色标。失败时定位错误条目、更新工作单、重建及重新导出。源图编辑时将批准的计划放在工作目录，替换文字需引自原文，`edit_plan_replay` 用原图重放计划。
- 自动检查只覆盖明确可判读的表达；跨句指代、复杂否定和图中相对比例须对照原始材料复核。保留 `change_records` 和未能核实的限制。

## 依赖与异常处理

核心脚本仅需 Python 3 标准库。PDF 文本提取优先 `pdftotext`，后备 `pypdf/PyPDF2`；位图 OCR 使用环境提供的 OCR 工具。SVG 渲染优先 `cairosvg`、`rsvg-convert` 或 Inkscape，PNG 可用 ImageMagick，TIFF 转换需 Pillow。矢量 PDF 还可用已安装的 Chromium/Edge 无头打印（`SKILL_BROWSER` 指定程序路径），导出后核对 PDF 字体、页面尺寸和文本可选性。ImageMagick 的 PDF 后备是位图，必须标记 `vector_verified=false`；工具不可用时保留 SVG 并如实报导出失败，不声称已嵌入字体或完成视觉检查。

- 材料缺失/不可读：输出 `status=partial`，列出具体文件和需要的操作。
- 来源互相矛盾：保留两处证据，采用任务明确指定的一处；没有指定则不猜，列入 `uncertainty`。
- 图例与数据不符：以源数据/任务为准，记录修改；分类颜色使用 `resources/palettes.json`。
- 节点过多或印刷字号不足：调整布局或改用双栏预设，不通过缩到不可读来隐藏问题。
- 自动抽取是候选，不等于科学结论；Agent 复核和原文证据是必需环节。

## 方法边界与复用资源

`relation_lexicon.json` 定义关系语义和方向；`journal_presets.json` 定义通用 85/174 mm 及 Nature 89/183 mm、Cell 85 mm、Science 58 mm 栏宽、DPI、字号与线宽下限；任务点名期刊时选择同名预设，不用 auto 覆盖。PDF 导出使用真实毫米页面并核对 MediaBox，`palettes.json` 提供色盲友好配色。布局使用拓扑层级和重心排序减少交叉，反馈边不参与前向层级。复杂三维结构只降级为有来源的二维关系，不虚构空间位置。

最小输入、完整命令和示意输出见 `resources/example_minimal.md`；三个不同关系结构的自测题集见 `resources/case_gallery.md`；交付前逐项核对 `resources/checklist.md`；方法改进与创新边界见 `resources/method_notes.md`。三者均为示例与规范，不是正式案例答案。

---
name: lab-rig-draw
description: 从实验装置清单、装配说明、工艺步骤、材料流向和技术路线材料生成与编辑装置图、流程图和技术路线图。支持部件-接口抽取与同物异名归并、编号流程的主序列/并行支路/回流结构、流向方向校验（禁断头反向箭头）、阶段-里程碑的宽度自适应排版，输出可编辑分层 SVG 与期刊/汇报导出件。
---

# Lab-Rig-Draw：实验装置与技术路线图 Skill

## 用途与适用条件

把实验类材料（装置清单、装配说明、方法段落、工艺步骤、技术路线文字）转成**部件可核对、连接成立、顺序与正文一致、可继续编辑**的图稿。三种图型：
- `apparatus` 装置图：部件 + 接口 + 连接关系（管路/线路），支持参数标注与局部放大
- `flow` 流程图：带编号步骤与步骤原文、主序列、并行支路、循环回流、终止节点
- `route` 技术路线图：阶段 / 方法 / 里程碑 / 依赖关系的分阶段布局

不适用：数据分析与拟合、实验方案科学合理性判断、期刊排版。

## 核心原则

1. **部件与连接必须来自材料**：连接只允许材料中明示的接口对；材料没说的连接标 `inferred` 并在 validation 中列为此类违规，禁止"凭空补齐管路"。唯一例外是 `connected in series`／`串联` 这类明示成链但未定序的句子：按列举顺序连成虚线链，标 `inferred=true, basis=series_statement`，图例注明"顺序未确认"，validation 以 `inferred_edges` 警告要求复核。指定目标图时保留相关论文/方法证据，排除其他编号图件及不能按科学文本读取的二进制文件，理由写入 `material_scope`。
2. **一个部件只画一次**：论文里"the bioreactor outlet port"与清单里的"5 L bioreactor"是同一实体。抽取会把连接端点归并到清单标签，归并记录在 `rig_structure.json.part_aliases`，validation 以 `apparatus_aliases` 提示逐条复核；有歧义的同名部件（两个同型号反应器）不自动合并，写入 `apparatus_ambiguities`。
3. **流向方向可检验**：方向词（流入/流出/进入/通向/回流/feeds into）映射箭头方向；明确的 `outlet → inlet` 即使使用 `connects to` 也画正向箭头，`inlet → outlet` 画反向箭头。`withdrawn from`、`sampled from`、`取样自` 这类反向动词交换端点；同一句里 `and passed to the valve` 的续接会接成同一条链的下一条边。校验检查无断头、接口方向丢失及反向冲突（来源明示的回流对不算冲突）。
4. **步骤编号与正文一致**：每份材料独立确定步骤和顺序边，禁止把上一份材料的末步连到下一份材料的首步；同号步骤跨文件不视为后文引用。后文的"回流至步骤3"是回边而不是第 10 个步骤，抽取写入 `step_references` 并生成 `direction=back` 的回流边。中文数字（步骤一/第一阶段）与英文 Step N 均可识别。
5. **结构复核**：`structure_hints` 只提示候选。按原文确认连续并行组，如 `parallel_groups=[["step5","step6"]]`，核对分支前后步骤；不连续、条件分支须单独核对显式边，不能按编号强接。检查 `terminal_sources` 和终止步骤，多个独立协议分开制图。核对回流边的 `condition`、单位与 `source.span`，需要时扩展区间覆盖完整条件。校验失败时先查 `svg_edge_integrity.errors` 中的箭头和端点，修正工作单后重建、重新导出。`rig_layout.json.rendered_edges` 保存最终流程/路线连线，交付结构的 `candidate_edges` 留存抽取候选。
6. **可编辑与导出**：SVG 真文字、按部件/步骤/阶段分 `<g>`、每个元素带 `<!-- src -->` 来源注释；`source` 字段含 `file/span/version`（材料 sha256 前 12 位），`result.json` 的 `element_coverage` 逐一给出六类要素（科学实体、空间关系、数据编码、图例、可编辑源、导出格式）的对应证据，`exports_detail` 记录每个导出件的像素、DPI、矢量状态、页面宽度与实测字号。

## 900 秒交付优先级

按所选生成或源编辑分支，先完成一轮“图稿→真实导出→validation→finalize”，确保 `result.json` 尽早存在；再针对 fail 和 PNG 目检集中修复，不反复全量抽取或重画。工具或材料问题无法解决时保留真实产物并以 `partial` 收尾，不为零 warn 耗尽预算。

## 调用方式

```bash
SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/parse_case.py" /input/case.json /input/task.md --workdir /app/work
python3 "$SKILL_DIR/scripts/extract_rig.py" /app/work --materials /input
# Agent 对照材料复核：material_scope、部件与 part_aliases、ports 与 side、parameters 数值/单位、
# insets、方向、步骤与 step_references、phases/里程碑、parallel_groups；设 reviewed=true 再构建
python3 "$SKILL_DIR/scripts/build_rig.py" /app/work --outdir /app/output --mode apparatus --title "…"
python3 "$SKILL_DIR/scripts/export_check.py" /app/output/rig.svg --formats png,pdf --preset auto --params "$SKILL_DIR/resources/journal_presets.json"
python3 "$SKILL_DIR/scripts/validate_flow.py" /app/work /app/output
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

`--mode` 必须与任务一致（`apparatus`、`flow`、`route`），不得把装置图或技术路线图默认跑成流程图。先导出再校验，确保 `required_exports` 检查的是本次真实文件。

PDF 必须用 PDF 文本工具实际读取；`.docx`、`.html`、`.csv` 等材料同样可读。若指定 figure03，只处理目标图及相关材料，不把整篇论文的其他装置混入。自动候选必须经 Agent 对照原文复核。

`--preset auto` 依次尝试 85 / 174 / 300 mm，取满足 7 pt 字号与 0.5 pt 线宽下限的最小版面，并把 `preset_name`/`preset_reason` 写入 `rig.export_report.json`。PDF 优先走矢量引擎（cairosvg、rsvg-convert、inkscape、无头 Chromium），只有都不可用时才退回位图并在报告里说明。

## 依赖与版本

核心脚本只依赖 Python 标准库，**无第三方包也能跑通全流程**（实测 Python 3.7.9 与 3.11）。下列工具按需增强，缺失时都有回退并写入报告：

| 依赖 | 版本/来源 | 用途 | 缺失时 |
|---|---|---|---|
| Python | ≥3.7（实测 3.7.9、3.11） | 全部脚本 | 无法运行 |
| `pdftotext`（poppler-utils） | 任一新版；`apt-get install poppler-utils` | PDF 取文本（`-layout`） | 退 `pypdf`/`PyPDF2`；都缺则记 `material_readability` 警告，不臆造内容 |
| cairosvg | `pip install cairosvg` | 直接出矢量 PDF | 退 `rsvg-convert`、`inkscape`、无头 Chromium |
| rsvg-convert / inkscape | librsvg2-bin / inkscape | 矢量 PDF/PNG | 同上 |
| Chromium（Chrome/Edge） | 任一新版；路径可用 `SKILL_BROWSER` 指定 | 打印内联 SVG 为矢量 PDF，CJK 字体内嵌 | 退位图后备，`exports_detail` 记 `vector_verified=false` |
| Pillow | `pip install pillow` | TIFF LZW 压缩、PNG 尺寸读数 | 跳过 LZW，仍输出 TIFF/PNG |

资源文件（`resources/`）：

- `journal_presets.json`：单栏/双栏/Nature/Cell/Science/幻灯片/整页宽版面的毫米宽、DPI、字号与线宽下限；`--preset auto` 据此挑版面。
- `rig_lexicon.json`：装置词表（部件类别、接口方位词、容器与传感器后缀），可增补领域词而不改代码。
- `example_minimal.md`：最小调用示例，**示意输出，不是正式案例结果**。

## 自查方法

产出后用下面五项交叉核对，不看声明只看文件：

1. `validation.json`：`checks` 逐项状态；`fail` 必须为 0，否则 `result.json` 只能是 `partial` 且 `uncertainty` 说明卡在哪一项。其中 `verbatim_labels` 把每个部件名、接口名、参数值、步骤原文、阶段目标逐条与材料文本比对（去空白后子串）：材料里根本没有的内容判 fail，只在引用区间外出现的内容给警告。`source_entity_parameter_coverage` 再从源材料反查设备与参数，包含只出现在参数句中的设备；漏实体、漏参数或漏接口方向均判 fail，不能只靠人工设 `reviewed=true` 通过。
2. `mapping.md`：每个部件、连接、步骤、阶段都列出原文文件与字符区间，逐条回原文抽查。
3. `result.json.element_coverage`：六类要素（实体、空间关系、数据编码、图例、可编辑源、导出格式）各自的证据字段必须非空。
4. `rig.export_report.json`：`preset_name`/`preset_reason`、`scaled_min_font_pt`、`vector_verified`、`embedded_font_programs`、`physical_width_mm`/`physical_height_mm`、`fits_a4_text_block` 与预设是否一致。
5. 目检：打开导出的 PNG/PDF，确认图例条目与图面一致、连线不穿本体、标签不重叠；`pdftotext` 读回 PDF 确认文字可选中且无乱码。

## 三种图型的构建要点

- **apparatus**：部件来源可以是清单行、叙述式清单（`equipped with`、`consists of`、`consisting of`、`composed of`、`made up of`、`配备`、`由…组成`）、图注、表格行，以及**只含设备参数句的文本**（如 `pump flow rate was 12 mL/min`，泵也作为来源实体保留）。Markdown/制表符/CSV 表只取像设备名的单元格。带数量的标签（`5 L bioreactor`）优先，后文短名归并到它。物料标 `role=material`，画成虚线胶囊，`figure_summary` 分别计数部件与物料流。部件按依赖关系分列，列内用重心法排序并纵向居中；来源写的 top/bottom/left/right 优先决定接口方位；接口圆点与外接标签分居本体两侧。参数显示在部件名下方。接口文字按管线、部件与已放置标签的空间选择位置，顶部接口预留文字间隔。跨列长连接走空白通道和上方走廊；被判穿本体时尝试改走走廊。成图后 `svg_edge_integrity` 从 SVG 读取文字与管线路径，按估算字宽复核；遇到 `port_label_obstruction` 或 `pipe intersects text` 时调整相邻部件位置、重新生成并检查实际字体渲染。构建时对 1.0/1.25/1.55 倍列距各算一次几何，取真实冲突最少的一版。图例只列出本图实际出现的连接、流向、接口和物料类型。
- **flow**：每个方框显示编号徽标与**步骤原文**（按宽度折行），不是只有"步骤 N"。并行组成员同排并列，前后自动汇合；`direction=back` 的边画成右侧虚线回路并标注"回流"；材料声明终止条件时补终止节点，由末级步骤汇入；图例只列出图中实际出现的分支类型。步骤 ≥8 时自动收紧行距（间隙 66→30 单位、最小框高 62→50），9 步在 174 mm 双栏下总高 238 mm、字号 7.26 pt，落在 A4 正文高度内；超过 260 mm 时 `fits_a4_text_block=false` 并建议拆面板或加宽版面。
- **route**：分别解析并显示阶段名、`目标：`、`输入：`、`输出：`、`方法：` 与里程碑菱形，字段不再混入方法或里程碑。文字按列宽折行，不静默截断；相邻阶段连实线箭头并标注"顺序按材料列举"，只有明确依赖才可写成 source-stated progression；跨阶段依赖从顶部走廊绕行。`route_field_coverage` 检查五类字段是否进入渲染审计。

## 源保留编辑

若输入含既有 SVG 且任务为编辑/修改，不运行 `build_rig.py` 重画。先用 `inspect_svg.py` 列出真实元素 ID、文字、标记与可疑重复，再在 `/app/work/source_edit_plan.json` 写最小操作，每项带 `source={file,span:[start,end]}`。支持 `set_text`、`replace_text`、`set_attribute`、`recolor_marker`、`reverse_line`，改边色时同步 marker，禁止增减元素或改 ID。

```bash
python3 "$SKILL_DIR/scripts/inspect_svg.py" /input/figure03.svg --out /app/output/svg_inspection.json
python3 "$SKILL_DIR/scripts/edit_source.py" /app/work/source_edit_plan.json --materials /input --out /app/output/rig.svg
python3 "$SKILL_DIR/scripts/export_check.py" /app/output/rig.svg --formats png,pdf --preset auto --params "$SKILL_DIR/resources/journal_presets.json"
python3 "$SKILL_DIR/scripts/validate_source_edit.py" /app/work /app/output --base-name rig
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

保留 `source_original.svg`、编辑计划和 `source_edit_report.json`，核对原图与编辑图的 ID、文字数、形状数一致。

## 输入输出

`/app/output`：`rig.svg`（分层源文件）、`rig.png/pdf`、`rig_structure.json`（material_scope、部件/ports/parameters/insets/步骤/step_references/边清单+来源、part_aliases、source_versions）、`rig_layout.json`（布局、接口锚点、几何审计与 layout_trials）、`mapping.md`（图元—来源对照表，逐行给出元素、内容与来源区间+版本）、`validation.json`（含 pass/warn/fail 计数与各阶段耗时）、`provenance.json`、`result.json`（`caption`、`figure_summary`、`source_versions`、`element_coverage` 六类要素对应证据、`exports_detail`、`runtime_seconds`）。编辑模式另有 `svg_inspection.json`、`source_original.svg`、`source_edit_report.json`。

## 异常处理

- 接口缺失（材料只提到部件未提连接）→ 图保留清单部件并在 `apparatus_unconnected_parts` 警告，不补连接；边引用了不存在的 `from_port/to_port`、接口方位冲突或局部放大目标无法定位时校验失败，必须先修正结构化工作单。
- 生成模式 `reviewed=false`、参数数值/单位不在所引来源区间、参数显示数量不符时失败；节点重叠、连线穿过无关部件本体、接口标签冲突先自动加宽重排，仍有冲突才判失败并在 `apparatus_geometry_issues` 列出具体部件，可再按复核后的 `layout.positions` 给人工坐标重建。
- 步骤描述矛盾（两处编号冲突）→ 保留两处原文，采用先出现者，矛盾写入 uncertainty。
- 图元过多 → 按材料段落拆多面板，报告记录。
- 材料不含任何流向词 → 流向边标 `direction=unspecified`，validation 提示人工核对。
- 材料为图片或无法解析的二进制 → `material_scope` 标记 excluded 并说明原因，不臆造部件。
- 字体缺失 → `export_check.py` 逐个解析 `font-family` 字体栈，全部不可用时写入警告并列出未解析的栈；有可用族（含 `sans-serif`）时不出假警告。
- 画布溢出 → `canvas_bounds` 遍历 `<g>` 的 translate 偏移，报出越界的图元；越界即失败，需调整 `layout.positions` 或画布。
- 图例与图形颜色不一致 → `legend_color_match` 检查图例色块的颜色是否也出现在图面本体，缺色只给警告并列出具体颜色。
- 材料缺失、无法读取或运行失败要分别说明 → 无可读文本的 PDF（扫描件/加密）写入 `unreadable_materials` 并计 `material_readability` 警告，`material_scope` 记 `readable:false`；材料里没有可确证部件时仍输出带说明的可打开 SVG，并以 `nonempty_result` 判 partial，不伪造内容。
- 图上出现材料没有的表述 → `verbatim_labels` 逐条比对材料原文：`absent_from_material` 判 fail（如自行改写的部件名、被改动的参数值），`outside_cited_span` 只警告（内容在文内但不在引用区间，通常是区间偏移），`paraphrased` 记录二元组覆盖率供人工判断。
- 只有成链语句、没有逐句连线 → `inferred_edges` 以 `series_statement` 记警告并列出链上每一对，图例注明顺序未确认；需要确定方向时按原文补 `PORT_CONNECT` 句子或用 `edges` 覆盖。
- 字体未嵌入 → `export_check.py` 依次尝试 cairosvg、rsvg-convert、inkscape、无头 Chromium（Edge/Chrome，可用 `SKILL_BROWSER` 指定），最后才退回位图；矢量判定同时看引擎与文件本身（有 `/FontFile*` 且无内嵌位图即为矢量），矢量却无内嵌字体时警告。
- 部件过多导致字号不达标 → `--preset auto` 依次试单栏 85 mm、双栏 174 mm、整页宽 300 mm，取第一个满足 7 pt / 0.5 pt 下限的版面并把 `preset_name`/`preset_reason` 写进报告；300 mm 仍不达标时 `rig_layout.json.panel_split_suggestion` 给出按依赖方向的分组，按该分组拆多面板，不靠压字号。
- 图高超出正文高度 → PDF 页面高度 >260 mm 时写 `fits_a4_text_block=false` 并警告；流程步骤 ≥8 已自动收紧行距（9 步 238 mm），仍超则拆面板或改整页宽版面。
- 物料角色判错 → 物料流按名称后缀自动判定，写 `role=material`；存疑的 `<material> <vessel>` 名称进 `role_candidates` 并计入 `material_roles` 警告。复核后可用 `rig_structure.json` 的 `roles` 覆盖：`{"roles": {"culture": "material", "medium reservoir": "equipment"}}`，重跑 `build_rig.py` 即生效。

## 限制

- 复杂装置的三维位置关系降级为二维拓扑图并注明；通用装置符号只表达部件类别和外部连接，不是工程尺寸图或内部结构证据。
- 列内上下顺序按与相邻列的重心关系排定，只表达拓扑接近，不表达真实空间高低；跨列走廊避免的是穿越本体，不保证任意密集拓扑零交叉。
- 物料流（`Fresh medium`、`culture`、`洗脱液`等）作为虚线胶囊出现，与设备区分；`role` 判错时用 `roles` 覆盖，不要靠改名绕过。
- 完全相同的部件标签在清单中重复出现时写入 `apparatus_ambiguities`，不得静默合并；单字部件名会被当作噪声丢弃，必要时由 Agent 手工补入并复核。
- 正则抽取的部件端点可能带有"预热后的/同时"等修饰语；Agent 必须按原文清理或确认别名，不能把长句端点静默当成新部件。
- 多份材料之间不自动连步骤；若它们确属同一协议，须由 Agent 复核后显式补跨文件关系。不同文件复用同一步骤编号会产生歧义，不能靠全局去重静默吞掉其中一份。
- 自动布局不保证复杂拓扑零交叉；接口绑定、几何审计与字号检查都不能替代导出后的逐图目检。
- 部件数达到 8 个以上、列数较多时，双栏 174 mm 版面字号会低于 7 pt，`--preset auto` 会改选整页宽 300 mm；若 300 mm 仍不达标，按 `panel_split_suggestion` 拆多面板。虚线与细线在 300 mm 版面下的视觉粗细需目检。
- 收紧行距只对步骤 ≥8 的流程图生效；步骤更多（如 14 步以上）时页面仍会超过 A4 正文高度，`fits_a4_text_block` 会如实报告，需拆面板，代码不会自动压缩字号补偿。

## 最小调用示例

见 `resources/example_minimal.md`（示意，非正式案例结果）。

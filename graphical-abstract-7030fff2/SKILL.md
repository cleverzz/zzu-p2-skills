---
name: graphical-abstract-craft
description: 从真实论文、实验记录、数据表或既有 SVG 生成与源保留编辑单页 Graphical Abstract；围绕研究问题、方法、核心结果、结论组织四面板，保留 figure03 范围、逐项来源、数值单位、可编辑 SVG、PNG/PDF 和导出校验。遇到“根据材料做图形摘要”“编辑 graphical abstract”时必须使用。
---

# Graphical-Abstract-Craft

## 优先使用的生成入口

先读任务及材料，使用新的 work/output 目录。生成流程执行以下两步，已有源稿局部修改走下文编辑分支。下文逐脚本命令用于诊断与手动复跑。

```bash
python3 /skills/weekly-skill/scripts/workflow.py prepare
# 对照原材料逐项核对 /app/work/abstract_spec.json，解决提示并记录修改，确认后设 reviewed=true
python3 /skills/weekly-skill/scripts/workflow.py deliver
```

在每项独立结果有清晰短指标名称、单个带方向百分比且没有指定 primary 时，支持2–3项共用零点的水平条。核对零线、条长、颜色、符号、条件及每条 data-claim；单位或参照不具可比性时只选一个主结果作图。细胞类候选能标出细胞、处理及实际读数，方法条件和结论边界需逐字复核。

默认目录可用 --materials、--workdir、--outdir 设置。检查 result.json、validation.json 和实际导出件；运行记录在 run_steps.jsonl。仅补充实际目检记录时运行 `python3 /skills/weekly-skill/scripts/workflow.py verify`。工作单、图片或内容更改后须重新 deliver。若某阶段失败，先看最后一条运行记录及错误说明，再从对应步骤修正，保留实际失败范围。

## 完成实际任务

读取 `/input/case.json`、`/input/task.md` 与 `/input` 全部真实材料，中间文件放 `/app/work`，最终结果放 `/app/output`。若指定 figure03，只用其图注、引用段落和任务明确材料；PDF 必须实际提取，扫描图用 OCR/渲染工具。不得根据领域标签或常识补实体、机制、数值和单位。

核心产物是一页可讲的 **研究问题→方法→核心证据→结论**，不是把论文段落贴进四个框。每个上图主张必须能回溯到 `file#span`，数字与单位不得取印象或约改。

## 900 秒交付优先级

按所选生成或源编辑分支，先完成一轮“图稿→真实导出→validation→finalize”，确保 `result.json` 尽早存在；再针对 fail 和 PNG 目检集中修复，不反复全量抽取或重排。缺角色、材料或导出工具时保留真实产物并以 `partial` 收尾，不编造四要素也不为零 warn 耗尽预算。

## 生成流水线

```bash
SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/parse_case.py" /input/case.json /input/task.md --workdir /app/work
python3 "$SKILL_DIR/scripts/extract_abstract.py" /app/work --materials /input
```

打开 `/app/work/abstract_spec.json`，对照原材料复核：

- 四个 `panels` 分别承担 problem/methods/results/conclusion。每面板最多选 4 条 `selected=true` 的短主张；删去背景常识、其他图机制和支撑性细节。缺任一要素会使结果 partial，不能编造补齐。
- 将长句改成图上可读的短句，但保留原主张、条件、术语、全部数值和单位；来源 `source={file,span:[start,end]}` 不得因改写而删除。结果面板优先核心证据，结论不得强于原文。
- 图间箭头只表示阅读顺序；只有原文明确因果时才在主张中写因果。每个面板除文字外还必须有可编辑视觉组：研究对象、实验流程、核心证据和结论范围。结果优先展示 `primary=true` 的一条明确变化。有参照组且文字说明相对增减时，以参照=100画指数柱，下降取负值；未指明参照只展示带符号变化，否定、歧义和单条主张内多重变化保留为文字。不得把百分比终值、百分点差或倍数当作相对百分比变化。画布按真实视觉区和卡片高度自动增高，最小字号不因内容增多而压缩。
- 标题写入 `title`。确认范围、四要素、来源和不确定性后设 `reviewed=true`，在 `change_records` 记录取舍与修改。对于明确的同单位起止值（如 `from 12 mV to 18 mV`），按原顺序标出两端值。用 `canvas.width` 设定版宽，1215 以上四列，620–1214 两列，较窄时单列。核对 `visuals` 中的 `claim_ids`、引用区间、图例及实际柱高；修改后重新构建并导出。

```bash
python3 "$SKILL_DIR/scripts/build_abstract.py" /app/work --out /app/output/graphical_abstract.svg
python3 "$SKILL_DIR/scripts/export_check.py" /app/output/graphical_abstract.svg \
  --formats png,pdf --params "$SKILL_DIR/resources/journal_presets.json" --preset double_column_300dpi
python3 "$SKILL_DIR/scripts/validate_abstract.py" /app/work /app/output
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

检查 `graphical_abstract_layout.json` 的 `empty_roles` 和 `overflow`，再打开 PNG/PDF 预览检查阅读顺序、文字溢出、遮挡、单位和字体。任何 fail 必须修复，或如实保留 partial；不要通过缩小到不可读来隐藏溢出。

## 既有 SVG 的源保留编辑

若输入含 SVG 且任务为编辑/修改，不得运行生成器。先查看真实元素 ID，在 `/app/work/source_edit_plan.json` 写最小操作：每项带 `source={file,span:[start,end]}`。支持 `set_text`、`replace_text`、`set_attribute`、`recolor_marker`、`reverse_line`；改连线色同步 marker，禁止增删元素、改 ID 或把 path 擅自改写。

```bash
python3 "$SKILL_DIR/scripts/edit_source.py" /app/work/source_edit_plan.json --materials /input --out /app/output/graphical_abstract.svg
python3 "$SKILL_DIR/scripts/export_check.py" /app/output/graphical_abstract.svg --formats png,pdf --params "$SKILL_DIR/resources/journal_presets.json" --preset double_column_300dpi
python3 "$SKILL_DIR/scripts/validate_source_edit.py" /app/work /app/output --base-name graphical_abstract
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

保留 `source_original.svg`、计划与报告，核对 ID、文字数和形状数不变。

## 输出与异常

- `graphical_abstract.svg/png/pdf`：分层真文字源文件和真实导出预览。
- `abstract_spec.json`、`provenance.json`：四面板主张、来源、版本、复核和修改记录。
- `graphical_abstract_layout.json`、`graphical_abstract.export_report.json`、`validation.json`：面板/文字边界、视觉组、相对柱状图来源与数值、溢出、导出参数和逐项检查。`visual_encoding` 检查四类图元与相对值；`source_anchor_integrity` 对选中claim执行实际材料 `file/span` 回读和来源SHA-256校验，短句可改写但所有数字必须有来源。
- `result.json`：真实 `case_id/status/main_result/editable_source/exports/mapping/sources/uncertainty/change_records` 及原 `output_contract` 全字段。

核心脚本只需 Python 3 标准库。PDF 文本用 `pdftotext`，后备 `pypdf/PyPDF2`；渲染优先 `cairosvg/rsvg-convert/Inkscape`，也可用无头 Chromium（`SKILL_BROWSER` 可指定）输出矢量、字体内嵌的 PDF，并检查字体程序、位图、文本可选择、MediaBox和A4高度。ImageMagick PDF 后备必须标 `vector_verified=false`。材料缺失、范围不明、文字过多、字体或导出失败分别记录，不伪造 complete。最小示意见 `resources/example_minimal.md`，不是正式案例答案。

## 本版复核要点

方法面板可以从同一条材料中定位对象、操作和检测指标。检查 `visuals.methods.stages/local_ranges`，字符位置相对选定的 claim.text，外层 source 为原文范围。薄膜、成像、数据和反应路径必须对照原文确认；歧义时保留原文。对于假设、预测和否定，保留限定词，避免确定性柱图。两至三条独立、各含单个百分比变化且标签简短唯一的结果可并排列出带符号数值，逐项记录来源；设 primary=true 可只突出一项。

本地测试（示例）：合成薄膜沉积与电阻下降、带不确定限定的细胞实验、双指标 +20% 与 −5% 三例均生成 SVG、PNG、PDF，自动校验0失败。四类方法路径和五条假设、否定、不确定语句经函数测试，删去假设限定的数值主张触发来源错误。

交付前打开 result.json 核对工作单要求。contract.py 支持字段名列表、带 name/field/key 的字段对象、required/required_fields 及常见文件路径别名。未知必需项保留空值，列入 uncertainty 并标为 partial；对照原始要求补齐实际文件或结构，按真实状态收尾。

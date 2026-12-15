---
name: academic-template-adapter
description: 将论文或既有 PPTX 真实迁移到指定学术模板，保留源页文字、备注和图片，继承目标母版/布局/主题/页面尺寸，等比适配图表并统一整册格式；输出可编辑 PPTX、真实 PDF/逐页 PNG、来源映射和模板保真校验。遇到“PPT 换模板”“学术幻灯片格式适配”“整册母版/字体/图表批量统一”时必须使用。
---

# Academic Template Adapter

## 优先使用的生成入口

先读任务及材料，使用新的 work/output 目录。生成流程执行以下两步；整册迁移在 prepare 后加 --adapt，已有源稿局部修改走下文编辑分支。下文逐脚本命令用于诊断与手动复跑。

```bash
python3 /skills/weekly-skill/scripts/workflow.py prepare
# 对照原材料逐项核对 /app/work/deck_spec.json，解决提示并记录修改，确认后设 reviewed=true
python3 /skills/weekly-skill/scripts/workflow.py deliver
```

生成稿中，恰有两个连续证据角色且目标模板双栏可容纳时按角色分栏，正文数值保留真实可编辑文字。逐页核对讲稿；需要原版式时设 lock_layout=true。单图文字页自动比较右侧和下方最多6种宽高比例，按内容是否放得下、正文大小和图形有效面积选择。deck_build_report.json 的 fit.layout_trials 记录字号、行数、图像面积与有效 PPI。指定位置时设 image.lock_position=true。检查超宽图和低分辨率图的轴字与图例。

默认目录可用 --materials、--workdir、--outdir 设置。检查 result.json、validation.json 和实际导出件；运行记录在 run_steps.jsonl。仅补充实际目检记录时运行 `python3 /skills/weekly-skill/scripts/workflow.py verify`。工作单、图片或内容更改后须重新 deliver。若某阶段失败，先看最后一条运行记录及错误说明，再从对应步骤修正，保留实际失败范围。

## 工作单与两条分支

读取 `/input/case.json`、`/input/task.md` 和全部材料，确认是“论文+模板生成”还是“既有 deck+目标模板适配”，识别目标模板与源稿，核对页数、受众、时长和指定图表。中间文件放 `/app/work`，最终放 `/app/output`。实际解析 PDF/PPTX，不根据文件名猜科学内容。

模板适配的目标是让**每一页真实继承目标模板，同时保留源稿全部科学内容**。不能只换封面、配色或前三页；母版、布局、主题和页面尺寸必须与目标模板一致，源文字、备注、可编辑表格及全部图片必须进入对应新页。超出自动版式容量、非表 graphicFrame、非 PNG/JPEG 图片等不能自动完整迁移时标记 `needs_review`，不得静默丢内容。

## 900 秒交付优先级

先完成一轮“可编辑 PPTX→真实 PDF/逐页 PNG→validation→finalize”，尽早写出 `result.json`，再集中修复失败页和目检问题。渲染不可用时保留 PPTX、源稿、适配报告和证据映射，以 `partial` 收尾；ZIP/XML 可解析不代表 PowerPoint 可打开或视觉合格。

## 既有 PPTX 迁移到目标模板

```bash
SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/parse_case.py" /input/case.json /input/task.md --workdir /app/work
python3 "$SKILL_DIR/scripts/adapt_deck.py" /app/work --materials /input --outdir /app/output
```

`adapt_deck.py` 逐页读取标题、正文段落、表格文本、备注和图片关系，写出 `deck_spec.json`、`template_adaptation.json`、源 deck 的 `source_texts.jsonl` 及 `source_original.pptx`。默认保留源页数和原文，不按科研想象重写。打开并逐项复核：

- 标题、全部 bullets、表格行、备注和图号是否完整；每页证据是否回指源 deck 的准确字符区间。源页按照 presentation.xml 放映顺序迁移。`pictures` 保留逐图指纹，`tables` 保留可编辑表格；检查同页图表是否对应、表格字号和间距是否可读。超过四个图表对象、带外链的表格及无法解析的对象要人工处理，不能仅把 `needs_review` 删除。
- 图片须为实际 PNG/JPEG。保留每个 `pictures[]` 的 `crop`、`transform`、源对象及图片指纹，按裁切后有效比例缩放。逐一检查 `pictures[].label`、源图、对应主张和图注；按图像描述和空间方位推定的配对必须对照源页确认或更正，无法确认设 `needs_review`。`image.label` 与首图同步。多图分别保留引用。
- 优先遵守任务明确页数，区分精确页数与上限；源稿和要求冲突时记录原页数、要求和实际结果，标 partial 并告知需要重编排。科学封面标题取原文可回查片段，可加 Research question:，不可扩大研究范围。
- 页面角色和布局只是候选。按标题页、内容页、图文页等选择真实布局；若目标布局缺正文占位符，应换用有正文的真实布局或明确报告，不能让文字静默消失。
- 数字、单位和限制保留；正文最小 16 pt，长文本通过取舍或重排解决。任何溢出或低于下限都会使 `text_fit` 失败，不能靠极小字号硬塞。
- 全部角色、图像和版面复核后才设 `reviewed=true` 并记录实际修改。

```bash
python3 "$SKILL_DIR/scripts/build_deck.py" /app/work --materials /input --out /app/output/presentation.pptx
python3 "$SKILL_DIR/scripts/render_deck.py" /app/output/presentation.pptx --slides <实际页数>
python3 "$SKILL_DIR/scripts/validate_deck.py" /app/work /app/output --materials /input
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

生成器直接写 Open XML，保留目标 slideMaster/slideLayout/theme 和页面尺寸，并写入 slide↔notesSlide 双向关系；无 notesMaster 时用 `resources/notes_master.txt` 和独立 theme 补齐，禁止重复 PartName。校验器逐字节比较目标母版/布局/主题，检查源文字和图片是否实际出现在新页、slide 数量与备注数量、图号主张对齐、数值与来源、16 pt 下限和真实渲染。打开全部 PNG 检查字体、溢出、图片比例、页脚页码及跨页一致性，在 `render_report.json` 的 `visual_review` 字段记录实际逐页复核，例如单页稿 `{"status":"pass","pages":[{"page":1,"status":"pass","issues":[]}]}`。须按1至N连续列出全部页面，有问题的页及总状态写 failed，列出 issues；未检查保留脚本默认值。重新渲染后重新目检，再运行 validate/finalize。

## 论文+模板生成

依次运行 `parse_case.py`、`extract_figures.py`、`extract_story.py`，复核自动 `deck_spec.json` 后使用同一 build/render/validate/finalize 流程。每页一个主张，满足准确页数；每页 `evidence[]` 保留 `file/span/quote`，指定图像必须真实且与主张一致。References 和任务指令不得进入正文，备注不复制页面。详见 `resources/example_minimal.md`。

## 只需局部修改既有 deck

不重建整稿。用 `deck_edit_plan.json` 指定 `source_file` 和 operations，支持 `set_text`、`set_bullets`、`replace_text`、`set_notes`、`replace_image`、`insert_image`；运行 `edit_deck.py`、`diff_deck.py` 后再 render/validate/finalize。`deck_diff.json` 只能包含计划页面，母版/布局/主题保持不变。同步更新 `deck_spec.json` 和来源映射。

## 输出与版本

交付 `presentation.pptx/pdf`、`preview/`、源稿、更新后的 `deck_spec.json`、`slide_map.json`、`speaker_notes.md`、`template_adaptation.json`（整册适配时）、编辑计划/diff（局部编辑时）、`page_gold.json`、模板/渲染/校验报告、`provenance.json`、`version_history.json` 和完整 `result.json`。原 `output_contract` 字段填实际值。

模板迁移及 PNG/JPEG 尺寸读取使用 Python 3.7+ 标准库；真实渲染用 LibreOffice 或 PowerPoint。字体缺失、低分辨率图、模板缺布局、内容无法在下限字号内放下或导出失败时如实标 `partial`，不能伪造完成状态。适配规则见 `resources/template_guide.md`。

## 本版复核要点

双图优先用原图描述及 Figure 3 (left)、图4（右）等方位和源坐标绑定。上下图同理。若多图身份不唯一，核对原页、图注及对象编号后补 pictures[].label 并记录确认依据。检查 `deck_build_report.json` 的 fit.layout_trials 与 selected_position；图表区在右侧或下方试排，关注最小图像面积、正文容量及表格行高。pdftotext（Poppler，可选）回读实际 PDF 逐页比对标题与正文，缺少工具或提取顺序偏差会提示目检。

解析后先核对 case_summary.json：明确的 template、starting_deck 和嵌套 constraints 优先；input_issues 非空时检查路径与角色，记录依据并解决冲突。编辑前运行 `python3 "$SKILL_DIR/scripts/deck_order.py" /input/starting.pptx`（替换实际文件名）。slide 是放映顺序，从1开始。多图替换须指定图片 id；新图完整等比放入原框，共用的其他图片保留。讲稿只改对应备注正文。

交付前打开 result.json 核对工作单要求。contract.py 支持字段名列表、带 name/field/key 的字段对象、required/required_fields 及常见文件路径别名。未知必需项保留空值，列入 uncertainty 并标为 partial；对照原始要求补齐实际文件或结构，按真实状态收尾。

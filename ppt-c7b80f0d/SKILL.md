---
name: paper-to-academic-deck
description: 将真实论文和研究材料转成固定受众/时长/页数的可编辑学术 PPT，保留实际模板母版与布局、逐页主张、图表来源、非重复演讲备注、真实 PDF/逐页 PNG 预览和版本记录；也支持既有 deck 的源保留局部编辑。遇到“论文转 PPT”“按模板做学术汇报”“修改既有演示稿”时必须使用。
---

# Paper-to-Academic-Deck

## 优先使用的生成入口

先读任务及材料，使用新的 work/output 目录。生成流程执行以下两步，已有源稿局部修改走下文编辑分支。下文逐脚本命令用于诊断与手动复跑。

```bash
python3 /skills/weekly-skill/scripts/workflow.py prepare
# 对照原材料逐项核对 /app/work/deck_spec.json，解决提示并记录修改，确认后设 reviewed=true
python3 /skills/weekly-skill/scripts/workflow.py deliver
```

生成稿中，恰有两个连续证据角色且目标模板双栏可容纳时按角色分栏，正文数值保留真实可编辑文字。逐页核对讲稿；需要原版式时设 lock_layout=true。 修改正文或讲稿后重跑 plan_narrative.py，同步问答与时长。逐页核对原文中的条件、结果和适用范围；结果页讲稿中的数值和对照来自本页证据，将实验条件与解释分开。复核 paper_trace.json 中的图号、位置与主张。

默认目录可用 --materials、--workdir、--outdir 设置。检查 result.json、validation.json 和实际导出件；运行记录在 run_steps.jsonl。仅补充实际目检记录时运行 `python3 /skills/weekly-skill/scripts/workflow.py verify`。工作单、图片或内容更改后须重新 deliver。若某阶段失败，先看最后一条运行记录及错误说明，再从对应步骤修正，保留实际失败范围。

## 实际工作单优先

读取 `/input/case.json`、`/input/task.md` 与全部材料，确认受众、时长、**准确页数**、模板和起始 deck。中间文件放 `/app/work`，最终放 `/app/output`。PDF 必须实际读取；图和表用 PDF 渲染/OCR/Office 工具提取。不得按印象补数字、图表编号或结论。

## 900 秒交付优先级

按所选生成或源编辑分支，先完成一轮“可编辑 PPTX→真实 PDF/逐页 PNG→validation→finalize”，确保 `result.json` 尽早存在；再集中修复失败页和目检问题，不反复重建整稿。渲染工具不可用时保留 PPTX、证据映射和具体限制，以 `partial` 收尾，不把 XML 可解析冒充视觉合格。

## 论文生成 PPT

```bash
SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/parse_case.py" /input/case.json /input/task.md --workdir /app/work
python3 "$SKILL_DIR/scripts/extract_figures.py" /app/work --materials /input
python3 "$SKILL_DIR/scripts/extract_story.py" /app/work --materials /input
```

复核 `/app/work/deck_spec.json`，不是直接渲染自动候选：

- 一页一个主张，按“问题→方法→关键证据→结论/限制”重排，不按论文段落切页。满足 `requested_slide_count`，保留受众与时长；方法按实验顺序，结果页不借结论句或无关正文填充。4页任务合并“问题+方法”和“结论+限制”时，两个组成角色各有来源证据，限制不得由结论冒充。
- 自动候选等长清空Markdown/PDF纯文本章节标题，从首个正文章节取句，排除 `References`/`参考文献`。常规章节标签优先决定角色，摘要等混合区间才依赖句内线索；PDF换行不直接当作句号，图内坐标词不能冒充科学主张。中文章节、标题、方法和结果主题及备注随实际证据语言生成。独立图注只用于定位或缺正文引用时的后备，不自动构成新的结果页。长句不自动删除含数值的从句或不含数值的实验/限定步骤，实质性压缩须连同原文 quote 复核。
- 每页 1–5 个短要点，数字、单位、图表编号和条件与原文一致，不以悬置数字或删除限定条件换取短句。每页 `evidence[]` 必须有 `file/span/quote` 和可用的来源 `role`；图像在 `image.path` 指向材料中的真实 PNG/JPEG，`image.caption` 若存在会随图注渲染并参与溢出检查；PDF/矢量图先用 `extract_figures.py` 定位并渲染，禁止占位图或编造曲线。若任务指定 Figure/Fig，必须绑定同编号真实图像且图号与本页标题、要点或图注相符，不能附在无关证据后；找不到图像或对应参考句时以 partial 收尾。
- 科学quote必须回读到 `source_texts.jsonl` 缓存或当前抽取文本中同一 `file/span` 区间。缓存带材料SHA-256；来源解析后变更、不可读、区间越界或与quote不符均须失败。标题和纲要另行处理，旧规格缺quote仍保留警告，不能以此伪造严格校验通过。PDF图注续行和图前空白仅产生裁剪候选，须实际打开确认没有混入正文，且刻度、坐标、数据标签完整。
- `notes` 写过渡、强调点和补充证据，不得复制其他页或本页要点，也不得把限制写成结论。无法确定的内容写入不确定性，不伪造来源。
- `template` 填实际 `.pptx`。任何 `needs_review` 未解决时不得设 `reviewed=true`；完成角色、数字、限制与图表复核后才设 `reviewed=true`，记录 `change_records`。

```bash
python3 "$SKILL_DIR/scripts/plan_narrative.py" /app/work
python3 "$SKILL_DIR/scripts/build_deck.py" /app/work --materials /input --out /app/output/presentation.pptx
python3 "$SKILL_DIR/scripts/render_deck.py" /app/output/presentation.pptx --slides <实际页数>
python3 "$SKILL_DIR/scripts/validate_deck.py" /app/work /app/output --materials /input
```

生成器直接写 Open XML，保留模板的 `slideMasters/slideLayouts/theme`，替换幻灯片与备注页；模板原本没有 notesMaster 时，使用 `resources/notes_master.txt` 和独立 theme 补齐；已有 theme2 声明时复用同一 Override，禁止重复 PartName。`editable_pptx` 检查重复ZIP部件、重复Content_Types声明、重复关系ID和缺失内部目标。中文段落使用 `zh-CN` 语言标记和悬挂标点，仍须以真实PowerPoint打开与逐页PNG目检为准。重复渲染前会清理旧 PNG，避免误用历史预览。打开逐页 PNG 检查溢出、裁图、字体、图表编号和模板，再在 `render_report.json` 将 `visual_review` 改为实际检查记录并重跑 validate。

```bash
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

## 既有 deck 的源保留编辑

编辑/适配已有 PPTX 时，不运行生成器。先检查每页 shape id 和备注，在 `/app/work/deck_edit_plan.json` 写最小计划：`source_file` 加 operations，每项含 slide 和来源。支持 `set_text`（按 shape id）、`set_bullets`（按 shape id 替换多段正文）、`replace_text`（精确旧文本和 expected 数量）、`set_notes`、`replace_image`（替换指定页已有图片）、`insert_image`（向既有页插入真实 PNG/JPEG）。不得借局部编辑重排母版或重建全稿。

```bash
python3 "$SKILL_DIR/scripts/edit_deck.py" /app/work/deck_edit_plan.json --materials /input --out /app/output/presentation.pptx
python3 "$SKILL_DIR/scripts/diff_deck.py" /app/output/source_original.pptx /app/output/presentation.pptx \
  --plan /app/work/deck_edit_plan.json --out /app/output/deck_diff.json
python3 "$SKILL_DIR/scripts/render_deck.py" /app/output/presentation.pptx --slides <实际页数>
python3 "$SKILL_DIR/scripts/validate_deck.py" /app/work /app/output --materials /input
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

保留 `source_original.pptx`、计划与 `deck_edit_report.json`；同时提供更新后的 `deck_spec.json/slide_map.json` 再校验和收尾。

## 页级证据和讲解

`prior_work` 单独列出前人研究候选；引用时保留归属和文献编号。图表按工作单顺序出场，使用 `figures.json` 中同编号的原图，记录来源页码及裁剪框。示意图用于解释结构，实测结论另需数据证据；混合用途在 `figure_role_review` 解释。`paper_trace.json` 逐页记录论文页码或文本行号、原始区间、研究归属、图片 SHA-256 和图注。读图或文献归属存在歧义时人工复核。

更新工作单后重跑 `plan_narrative.py`，检查 `presentation_plan.json` 每页时长、主张和 `qa_prep.md` 证据问答。源编辑也要先生成与修改后页面对应的工作单和计划，保持起始稿顺序，在编辑命令前运行 `plan_narrative.py`。PDF 裁剪优先 Poppler，也支持 PyMuPDF（本机 Python 3.7 使用 1.22.5）；裁剪后逐图复核图题和完整性。渲染文件绑定当前 PPTX 哈希，复用过期预览会失败。

## 多轮迭代与回退

每轮使用独立 work/output 目录，保留上一版 PPTX、计划和 diff；下一轮把上一版作为 `source_file`，不得覆盖唯一原稿。回退时复制对应 `source_original.pptx` 为新的工作版本并记录原因，不篡改历史哈希。最终写 `version_history.json`（版本、来源、操作、哈希、渲染状态），`finalize.py` 会将其纳入交付契约。

## 输出与失败处理

`presentation.pptx`（可编辑页面与备注）、`presentation.pdf`、`preview/` 逐页 PNG、`deck_spec.json`、`slide_map.json`、`speaker_notes.md`、模板/渲染/校验报告、`provenance.json` 和真实 `result.json`。原 `output_contract` 顶层字段必须填实际值；缺页、缺证据、缺备注、模板丢失或未渲染不得 complete。

核心生成仅需 Python 3 标准库，图像适配可用 Pillow。渲染使用 LibreOffice 或 PowerPoint；两者不可用时保留 PPTX 并标 partial，不把 ZIP/XML 检查冒充视觉质量。最小示意见 `resources/example_minimal.md`。

## 本版复核要点

`paper_claim_and_figure_trace` 按子句检查带单位的条件及结果配对、主体、否定与方向，页级 `clause_bindings` 中 evidence_candidates 为本页证据数组从0开始的索引。复合句中多个条件共享同一结果、缩写、跨语言改写或多种指标并列时应拆分并逐条引用。检查结果页、讲稿及表格中的组别和单位；匹配仅用于提示核对。

解析后先核对 case_summary.json：明确的 template、starting_deck 和嵌套 constraints 优先；input_issues 非空时检查路径与角色，记录依据并解决冲突。编辑前运行 `python3 "$SKILL_DIR/scripts/deck_order.py" /input/starting.pptx`（替换实际文件名）。slide 是放映顺序，从1开始。多图替换须指定图片 id；新图完整等比放入原框，共用的其他图片保留。讲稿只改对应备注正文。

渲染后逐页检查。render_report.json 的 visual_review 采用结构化记录，单页示例 `{"status":"pass","pages":[{"page":1,"status":"pass","issues":[]}]}`。覆盖全部页码并按顺序填写；有问题写 failed 和 issues。未目检保留默认状态。重新导出后重做目检并重新运行校验和收尾。

交付前打开 result.json 核对工作单要求。contract.py 支持字段名列表、带 name/field/key 的字段对象、required/required_fields 及常见文件路径别名。未知必需项保留空值，列入 uncertainty 并标为 partial；对照原始要求补齐实际文件或结构，按真实状态收尾。

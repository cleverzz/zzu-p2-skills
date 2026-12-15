---
name: evidence-led-talk-planner
description: 按报告目标、听众和时长组织可编辑学术汇报，生成逐页唯一主张、准确页数、时间分配、图表与来源映射、非重复讲稿和可追溯问答；保留真实模板母版布局，实渲 PDF/逐页 PNG，也支持源稿局部编辑。遇到“组会/答辩/评审汇报”“按听众和时长组织论文 PPT”“准备学术问答”时必须使用。
---

# Evidence-Led Talk Planner

## 优先使用的生成入口

先读任务及材料，使用新的 work/output 目录。生成流程执行以下两步，已有源稿局部修改走下文编辑分支。下文逐脚本命令用于诊断与手动复跑。

```bash
python3 /skills/weekly-skill/scripts/workflow.py prepare
# 对照原材料逐项核对 /app/work/deck_spec.json，解决提示并记录修改，确认后设 reviewed=true
python3 /skills/weekly-skill/scripts/workflow.py deliver
```

生成稿中，恰有两个连续证据角色且目标模板双栏可容纳时按角色分栏，正文数值保留真实可编辑文字。逐页核对讲稿；需要原版式时设 lock_layout=true。 修改正文或讲稿后重跑 plan_narrative.py，同步问答与时长。结果页问答可用 defense_chain 回到方法、结果和限制页。每项对应实际页码、材料和区间；就近选择的页面只作候选，复核研究对象、条件与对照是否为同一实验。缺项保留为未知。

默认目录可用 --materials、--workdir、--outdir 设置。检查 result.json、validation.json 和实际导出件；运行记录在 run_steps.jsonl。仅补充实际目检记录时运行 `python3 /skills/weekly-skill/scripts/workflow.py verify`。工作单、图片或内容更改后须重新 deliver。若某阶段失败，先看最后一条运行记录及错误说明，再从对应步骤修正，保留实际失败范围。

## 先确认工作单

读取 `/input/case.json`、`/input/task.md` 和全部材料，确认生成或源稿编辑、报告目标、听众、时长、**准确页数**、实际模板和指定图表。中间文件放 `/app/work`，最终放 `/app/output`。实际解析 PDF；图和表用 PDF/OCR/Office 工具提取。不得按印象补数字、图表编号、结论或问答答案。

本 Skill 的核心不是压缩论文，而是让**每页一个主张、每个主张有证据、每段时间有用途、每个预判问题能回到原页和原文**。`presentation_plan.json` 记录听众先验知识、关注点和叙事取舍；`qa_prep.json/md` 的问题答案只能来自所链接页面及其证据，答问时不得即兴扩写机制或数字。

## 900 秒交付优先级

先完成一轮“生成或编辑 PPTX→真实 PDF/逐页 PNG→validation→finalize”，尽早写出 `result.json`；再集中修复失败页和目检问题。渲染工具不可用时保留 PPTX、证据映射、叙事计划与问答，以 `partial` 收尾。XML 可解析不代表可打开或视觉合格。

## 生成：材料到可讲页面

```bash
SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/parse_case.py" /input/case.json /input/task.md --workdir /app/work
python3 "$SKILL_DIR/scripts/extract_figures.py" /app/work --materials /input
python3 "$SKILL_DIR/scripts/extract_story.py" /app/work --materials /input
python3 "$SKILL_DIR/scripts/plan_narrative.py" /app/work
```

复核 `deck_spec.json`、`presentation_plan.json` 和 `qa_prep.json`。如工作单指定目标，填写 `deck_spec.report_goal`；核实 `key_point`、`evidence_strength`、图号及每页起止秒数。`paper_trace.json` 回查来源、图像和页码。标为前人研究的 `prior_work` 单独保留，不能当作本文结果。PDF 裁剪使用 Poppler 或可选 PyMuPDF（Python 3.7 可用 1.22.5）。源图由 `figures.json` 对应编号、原始文件及 SHA-256 交叉检查。

- 按“问题→方法→关键证据→结论/限制”组织，满足准确页数；评审/答辩听众可采用结论先行，但指定多图顺序时不得自动换序。组会突出实验顺序、进度风险与下一决策，评审突出创新、对照和证据强度，非专业听众减少术语铺垫。4 页任务须合并问题+方法、结论+限制，两个组成角色各有来源。
- 每页 1–5 个短要点，数字、单位、条件和图表编号与原文一致。每页 `evidence[]` 保留 `file/span/quote` 和来源角色；PDF 裁剪须打开确认是目标图且刻度、图例完整。指定 Figure/Fig 必须绑定同编号真实图像，且与本页可见主张或图注一致。
- `planned_seconds` 总和必须等于请求时长。逐页时间只是排练计划，不得挤掉限制或把备注复制到页面。`notes` 写过渡、强调与补充证据，不复制本页要点或其他页讲稿。
- 每个非标题页至少一个问答项；`answer_points` 必须来自链接页面的已核实内容，`evidence` 指向对应原文。无法回答的问题写清不确定性，不能编造“标准答案”。
- 自动候选排除任务指令和 References；长句不得为缩短而删除实验条件、数字或限定。任何 `needs_review` 未解决不得设 `reviewed=true`。修改页面内容后重跑 `plan_narrative.py` 并再次复核。

```bash
python3 "$SKILL_DIR/scripts/build_deck.py" /app/work --materials /input --out /app/output/presentation.pptx
python3 "$SKILL_DIR/scripts/render_deck.py" /app/output/presentation.pptx --slides <实际页数>
python3 "$SKILL_DIR/scripts/validate_deck.py" /app/work /app/output --materials /input
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

生成器直接写 Open XML，保留实际 slideMaster/slideLayout/theme，并写入 slide↔notesSlide 双向关系；无 notesMaster 时用 `resources/notes_master.txt` 和独立 theme 补齐，禁止重复 PartName。科学 quote 必须回读到 `source_texts.jsonl` 中同一文件、区间及材料 SHA-256。打开逐页 PNG 检查字体、溢出、裁图、图表编号、模板和页面顺序，在 `render_report.json.visual_review` 记录实际检查后重跑 validate/finalize。

## 既有 deck 的源保留编辑

编辑已有 deck 时不运行生成器。先检查每页 shape id 与备注，在 `/app/work/deck_edit_plan.json` 写最小计划：`source_file` 加 operations。支持 `set_text`、`set_bullets`、`replace_text`（精确旧文本与 expected 数量）、`set_notes`、`replace_image` 和 `insert_image`。

```bash
python3 "$SKILL_DIR/scripts/edit_deck.py" /app/work/deck_edit_plan.json --materials /input --out /app/output/presentation.pptx
python3 "$SKILL_DIR/scripts/diff_deck.py" /app/output/source_original.pptx /app/output/presentation.pptx \
  --plan /app/work/deck_edit_plan.json --out /app/output/deck_diff.json
```

同步更新 `deck_spec.json`，再运行 `plan_narrative.py` 生成与现页一致的听众计划和问答，然后执行 render/validate/finalize。`deck_diff.json` 只能含计划页面且模板资源不变；出现 unexpected slide 或 expected-but-unchanged 时停止交付。

## 多轮版本与输出

每轮使用独立 work/output 目录，保留上一版 PPTX、计划和 diff；下一轮把上一版作为 `source_file`，不得覆盖唯一原稿。最终提供 `presentation.pptx/pdf`、`preview/`、`deck_spec.json`、`slide_map.json`、`speaker_notes.md`、`presentation_plan.json`、`qa_prep.json/md`、`page_gold.json`、模板/渲染/校验报告、`provenance.json`、`version_history.json` 和完整 `result.json`。原 `output_contract` 顶层字段填实际值。

核心脚本仅需 Python 3 标准库，图像适配可用 Pillow；真实渲染用 LibreOffice 或 PowerPoint。缺图、缺模板、证据不足、时间无法分配、导出失败均如实标 `partial`。最小示意见 `resources/example_minimal.md`，听众与问答规则见 `resources/narrative_guide.md`。

## 本版复核要点

生成稿按听众复核可见标题和正文；公众稿优先解释术语，评审稿突出证据与边界。指定要逐字保留的页面设 lock_text=true；编辑模式按计划局部改动。presentation_plan.json 的 selection_record 记录受众改写，rehearsal 按每分钟240汉字或130英文词估算，cue_only 是讲解提示，shorten 是超时风险。问答优先引用本页证据原句；limit_evidence 指向支撑边界的另一页，回答前复核原文。任务要求完整讲稿时将提示扩成可朗读的讲稿，再核对时长与过渡。

解析后先核对 case_summary.json：明确的 template、starting_deck 和嵌套 constraints 优先；input_issues 非空时检查路径与角色，记录依据并解决冲突。编辑前运行 `python3 "$SKILL_DIR/scripts/deck_order.py" /input/starting.pptx`（替换实际文件名）。slide 是放映顺序，从1开始。多图替换须指定图片 id；新图完整等比放入原框，共用的其他图片保留。讲稿只改对应备注正文。

渲染后逐页检查。render_report.json 的 visual_review 采用结构化记录，单页示例 `{"status":"pass","pages":[{"page":1,"status":"pass","issues":[]}]}`。覆盖全部页码并按顺序填写；有问题写 failed 和 issues。未目检保留默认状态。重新导出后重做目检并重新运行校验和收尾。

交付前打开 result.json 核对工作单要求。contract.py 支持字段名列表、带 name/field/key 的字段对象、required/required_fields 及常见文件路径别名。未知必需项保留空值，列入 uncertainty 并标为 partial；对照原始要求补齐实际文件或结构，按真实状态收尾。

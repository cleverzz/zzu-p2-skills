---
name: academic-deck-studio
description: 生成和多轮编辑可编辑学术 PPT，支持固定受众/页数、实际模板母版布局、真实图表、逐页证据、非重复备注、源稿保留的局部修改、逐 shape/备注 diff、意外改动检测、版本回退及 PowerPoint/LibreOffice 真实预览。遇到“生成学术 PPT”“编辑/压缩/换受众”“插入论文图表”“比较多轮演示稿”时必须使用。
---

# Academic-Deck-Studio

## 工作单与事实边界

读取 `/input/case.json`、`/input/task.md` 和全部材料，确认生成还是编辑、受众、时长、准确页数、模板和起始 deck。中间文件放 `/app/work`，最终放 `/app/output`。PDF 实际解析，图像用 PDF/OCR/Office 工具提取；数字、单位、图注和引用不得按印象改写，缺图或槽位不足必须说明。4 页任务必须显式合并问题+方法、结论+限制，不能用增加页数替代取舍。

## 900 秒交付优先级

按所选生成或源编辑分支，先完成一轮“可编辑 PPTX→真实 PDF/逐页 PNG→validation→finalize”，确保 `result.json` 尽早存在；再集中修复失败页和目检问题，不反复重建整稿。渲染工具不可用时保留 PPTX、证据映射和具体限制，以 `partial` 收尾，不把 XML 可解析冒充视觉合格。

## 生成整稿

```bash
SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/parse_case.py" /input/case.json /input/task.md --workdir /app/work
python3 "$SKILL_DIR/scripts/extract_figures.py" /app/work --materials /input
python3 "$SKILL_DIR/scripts/extract_story.py" /app/work --materials /input
python3 "$SKILL_DIR/scripts/plan_narrative.py" /app/work
```

打开 `/app/work/deck_spec.json`、`presentation_plan.json` 和 `qa_prep.json` 复核：一页一个主张，按问题→方法→关键证据→结论/限制重排；满足准确页数，每页 1–5 个短要点和独立讲解备注。`planned_seconds` 总和必须等于任务时长。评审/答辩采用结论先行时仅允许单图任务自动换序，多图保持指定图序；组会突出实验顺序与风险，同行保留条件、数字与限制。每个非标题页必须有来源链接问答，答案只能来自所链接页面及其证据。方法按原文实验顺序组织，结果页不借结论句或无主题关系的正文填充；证据不足时保留明确的 `needs_review`，不得设 `reviewed=true`。复合页分别保留问题+方法、结论+限制的来源角色，限制页不能由结论冒充。修改页面后重跑 `plan_narrative.py` 并再次复核。

自动候选先等长清空 Markdown/PDF 纯文本章节标题，再从首个正文章节取句；`References`/`参考文献` 区间不得进入科学证据。明确章节标签优先决定角色，摘要等混合区间才主要依赖句内线索。中文章节、默认标题、方法/结果主题和备注应随实际证据语言生成；图号内部统一规范化，视觉标题保持源语言。空白规则用于PDF分句而非任意断行，图内坐标文字不能冒充结果。独立图注只作定位或缺正文引用时的后备，不重复充当新的正文结论。长句仅做空格和少量话语标记清理，不为满足字数自动删除实验条件、测量步骤或限定；任何实质性压缩须连同原文 quote 人工复核。

若任务指定 Figure/Fig，必须在 `figures.json` 中确认同编号的真实图像，并把它绑定到有对应主张的结果/方法页；图片编号须与页标题、要点或图注一致，不能只把图片编号附在无关证据后。找不到真实图像或图号参考句时不得用占位图，必须说明原因并以 partial 收尾。每页 `evidence[]` 保留 `file/span/quote` 和可用的来源 `role`，`image.path` 只能指向真实 PNG/JPEG，`image.caption` 若存在会随图注渲染并参与溢出检查，不能生成占位图。模板必须是实际 `.pptx`。复核所有角色、数字与单位、局限和图表绑定后，设 `reviewed=true` 并记录取舍：

`source_texts.jsonl` 保存抽取文本和材料 SHA-256。验证器对科学证据执行 `file/span/quote` 回读：quote 必须出现在所记文件区间；材料解析后变更、文件不可读、区间越界或区间与 quote 不匹配均失败。科学标题也要核对来源，允许删去“We investigated whether”等引导语，但标题中的数字必须与证据一致；标题页的受众/时长元数据不当作科学主张，纲要仅在存在 quote 时回读。旧规格缺少 quote 仍给出警告，不伪造来源。PDF优先使用 Poppler 的 `pdftotext -bbox` 和 `pdftoppm`。缺少坐标或裁剪工具时可选装 `PyMuPDF`（本地 Python 3.7 用 `python -m pip install PyMuPDF==1.22.5`，模块名 `fitz`），按图注上方真实嵌图边界和附近小标题裁剪。PDF裁剪利用图前叙述与图内文字的空白边界，并合并受限的图注续行，`bbox_method` 仅提供解释，不证明内容正确；每个裁剪候选都须实际打开，检查正文混入、尾部截断和标签缺失。

```bash
python3 "$SKILL_DIR/scripts/build_deck.py" /app/work --materials /input --out /app/output/presentation.pptx
python3 "$SKILL_DIR/scripts/render_deck.py" /app/output/presentation.pptx --slides <实际页数>
python3 "$SKILL_DIR/scripts/validate_deck.py" /app/work /app/output --materials /input
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

生成器直接写 Open XML，保留实际 slideMaster/slideLayout/theme，页面和备注仍可编辑；同时写入 slide→notesSlide 与 notesSlide→slide 双向关系。模板原本没有 notesMaster 时，使用 `resources/notes_master.txt` 和独立 theme 补齐；已有 theme2 声明时必须复用同一 Override，同一 PartName 不得重复。`editable_pptx` 还检查重复ZIP部件、重复关系ID和缺失内部目标，`notes_relationships` 逐页检查双向备注关系；XML可解析仍不替代实际打开。中文段落标记为 `zh-CN` 并启用悬挂标点，需以PowerPoint实渲确认。重复渲染前会清理旧 PNG，按自然顺序排列1–12页，避免字符串顺序误排。演示稿按实际页宽高比导出。`delivered_slide_content` 从成稿回读页序、标题、正文、备注；`embedded_figure_identity` 对照逐页嵌入文件与指定图片；`master_layout_theme_bytes` 比较源母版、布局与主题；`render_version` 检查 PPTX、PDF 和逐页 PNG 哈希。打开逐页 PNG 检查后，把实际检查记录写入 `render_report.json.visual_review` 并重跑 validate。修改文字、图像或备注后必须重新构建或编辑并实渲，重新生成逐页计时和问答。

## 源保留局部编辑

编辑已有 deck 时不运行生成器。先检查每页 shape id 与备注，在 `deck_edit_plan.json` 写最小计划：`source_file` 加 operations，每项含 slide 和来源。支持：

- `set_text`：按 shape id 改标题或正文；
- `set_bullets`：按 shape id 用多段 bullet 替换正文并保留字号；
- `replace_text`：精确旧文本和 expected 数量，避免术语全局误替换；
- `set_notes`：只改对应页备注，不复制页面文字；
- `replace_image`：替换指定页已有图片，保留其余页面和模板资源不变；
- `insert_image`：向没有图片的既有页插入真实 PNG/JPEG，不重建 deck。

```bash
python3 "$SKILL_DIR/scripts/edit_deck.py" /app/work/deck_edit_plan.json --materials /input --out /app/output/presentation.pptx
python3 "$SKILL_DIR/scripts/diff_deck.py" /app/output/source_original.pptx /app/output/presentation.pptx \
  --plan /app/work/deck_edit_plan.json --out /app/output/deck_diff.json
python3 "$SKILL_DIR/scripts/render_deck.py" /app/output/presentation.pptx --slides <实际页数>
python3 "$SKILL_DIR/scripts/validate_deck.py" /app/work /app/output --materials /input
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

同步更新 `deck_spec.json`、`slide_map.json` 和 `speaker_notes.md`，并运行 `plan_narrative.py` 生成与现页一致的听众计划和问答。`source_original.pptx` 是回退版本；`deck_edit_report.json` 记录来源和哈希；`deck_diff.json` 必须只含计划页面且模板资源未变。出现 unexpected slide 或 expected-but-unchanged 时停止交付并排查。

## 多轮迭代与回退

每轮使用独立 work/output 目录，保留上一版 PPTX、计划和 diff；下一轮把上一版作为 `source_file`。不得覆盖唯一原稿。回退时复制对应 `source_original.pptx` 为新的工作版本并记录原因，不篡改历史哈希。最终提供版本清单（版本、来源、操作、哈希、渲染状态）。

## 输出与异常

`presentation.pptx/pdf`、逐页 `preview/`、`deck_spec.json`、`slide_map.json`、`speaker_notes.md`、`presentation_plan.json`、`qa_prep.json/md`、源稿/计划/diff/版本记录、模板与渲染报告、`provenance.json` 和完整 `result.json`。原 `output_contract` 字段填实际值；缺页、证据/备注不足、听众计划或问答缺失、意外改动、模板丢失或未渲染不得 complete。

核心脚本仅需 Python 3 标准库，图像适配可用 Pillow；真实渲染用 LibreOffice 或 PowerPoint。工具不可用时保留可编辑 deck 并标 partial，XML 可解析不代表视觉合格。最小示意见 `resources/example_minimal.md`。

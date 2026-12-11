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
```

打开 `/app/work/deck_spec.json` 复核：一页一个主张，按问题→方法→关键证据→结论/限制重排；满足准确页数，每页 1–5 个短要点和独立讲解备注。若任务指定 Figure/Fig，必须在 `figures.json` 中确认同编号的真实图像，并把它绑定到对应页；找不到真实图像时不得用占位图，必须以 partial 收尾。每页 `evidence[]` 保留 `file/span`，`image.path` 只能指向真实 PNG/JPEG，`image.caption` 若存在会随图注渲染并参与溢出检查，不能生成占位图。模板必须是实际 `.pptx`。设 `reviewed=true` 并记录取舍后：

```bash
python3 "$SKILL_DIR/scripts/build_deck.py" /app/work --materials /input --out /app/output/presentation.pptx
python3 "$SKILL_DIR/scripts/render_deck.py" /app/output/presentation.pptx --slides <实际页数>
python3 "$SKILL_DIR/scripts/validate_deck.py" /app/work /app/output --materials /input
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

生成器直接写 Open XML，保留实际 slideMaster/slideLayout/theme，页面和备注仍可编辑；模板原本没有 notesMaster 时，使用 `resources/notes_master.txt` 和独立 theme 补齐。重复渲染前会清理旧 PNG，避免误用历史预览。打开逐页 PNG 检查后，把检查记录写入 `render_report.json.visual_review` 并重跑 validate。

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

同步更新 `deck_spec.json`、`slide_map.json` 和 `speaker_notes.md`。`source_original.pptx` 是回退版本；`deck_edit_report.json` 记录来源和哈希；`deck_diff.json` 必须只含计划页面且模板资源未变。出现 unexpected slide 或 expected-but-unchanged 时停止交付并排查。

## 多轮迭代与回退

每轮使用独立 work/output 目录，保留上一版 PPTX、计划和 diff；下一轮把上一版作为 `source_file`。不得覆盖唯一原稿。回退时复制对应 `source_original.pptx` 为新的工作版本并记录原因，不篡改历史哈希。最终提供版本清单（版本、来源、操作、哈希、渲染状态）。

## 输出与异常

`presentation.pptx/pdf`、逐页 `preview/`、`deck_spec.json`、`slide_map.json`、`speaker_notes.md`、源稿/计划/diff/版本记录、模板与渲染报告、`provenance.json` 和完整 `result.json`。原 `output_contract` 字段填实际值；缺页、证据/备注不足、意外改动、模板丢失或未渲染不得 complete。

核心脚本仅需 Python 3 标准库，图像适配可用 Pillow；真实渲染用 LibreOffice 或 PowerPoint。工具不可用时保留可编辑 deck 并标 partial，XML 可解析不代表视觉合格。最小示意见 `resources/example_minimal.md`。

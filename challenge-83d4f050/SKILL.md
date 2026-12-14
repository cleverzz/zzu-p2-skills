---
name: bio-pathway-draw
description: 从真实论文、机制文字、数据表或既有 SVG 生成与源保留编辑生物机制图/通路图；限定 figure03 等目标范围，复核基因/蛋白/复合物、激活/抑制/修饰/转运、方向与区室证据，交付可编辑 SVG、真实 PNG/PDF、来源映射和校验结果。遇到“根据材料画生物机制/通路”“编辑通路图”“保留来源和可编辑文件”时必须使用。
---

# Bio-Pathway-Draw

## 必须完成实际工作单

读取 `/input/case.json`、`/input/task.md` 和 `/input` 下全部真实材料，在 `/app/work` 写中间文件，在 `/app/output` 写最终图稿与 `result.json`。不要只给建议，也不要把整篇论文的缩写和机制堆进一张图。若指定 `figure03`，只使用其图注、引用段落和任务明确要求的材料；范围识别失败时由 Agent 定位，不能直接全选。

PDF 必须用 `pdftotext` 或 `pypdf/PyPDF2` 实际读取，扫描图用 OCR/渲染工具检查。实际输入和原论文是事实依据：不得凭领域常识补通路、数值、方向或区室。自动正则只产生候选，**Agent 对照材料的科学复核不可省略**。

## 900 秒内的交付优先级

- 只深入复核当前任务和目标 figure 所需材料，不把时间耗在全文无关闭系的整理上。按下方生成或源保留编辑分支，先走通一轮“实际图稿 → PNG/PDF → validation → finalize”，确保 `/app/output/result.json` 尽早存在。
- 首次完整交付后，再针对 `fail` 和 PNG 目检发现的问题做一轮集中修复；只重跑受影响的后续步骤，不反复全量抽取或重画已通过的内容。
- 工具缺失或科学问题无法解决时，保留真实 SVG/已有导出并运行 `finalize.py`，以 `partial` 和具体限制收尾；不得因追求零 warn 而耗尽预算或伪造完成状态。

## 先选择生成或源保留编辑

所有情况先运行：

```bash
SKILL_DIR=/skills/weekly-skill
mkdir -p /app/work /app/output
python3 "$SKILL_DIR/scripts/parse_case.py" /input/case.json /input/task.md --workdir /app/work
```

若输入含既有 SVG 且任务要求 edit/modify/reverse/recolor/编辑/修改，**不得运行 `build_pathway.py` 重画**，进入下方源保留编辑分支。只有生成新图，或源文件为无法恢复图层的位图/PDF时，才进入生成分支。

## 生成新机制图

```bash
python3 "$SKILL_DIR/scripts/extract_bio.py" /app/work --materials /input
```

打开 `/app/work/entities_relations.json`，对照原任务和材料逐项复核：

- `entities[]`：仅目标需要的项目设 `selected=true`。检查 `kind_detail`（gene/protein/complex/cell_type/biological_process/compartment）；同名基因与蛋白有歧义或候选带 `case_variants` 时拆分 ID 并用关系的 `from_id/to_id` 明确连接，或标 `ambiguity_resolved=true` 并记录理由。基因斜体、蛋白正体，别名不能擅自合并家族成员或大小写变体。命名遵循来源材料原文；材料给出来源物种时遵循相应书写规范（如人源基因全大写斜体、鼠源首字母大写斜体），不擅自改写材料未要求的名称。
- `relations[]`：`from` 是作用发出端，`to` 是接收端。`A 被 B 抑制` 与 `A is inhibited by B` 必须是 `from=B,to=A,type=inhibition`；binding 为 `undirected`，其余关系为 `forward`。符号与类型一一对应：激活=箭头、抑制=平头、结合=无向菱形、磷酸化/泛素化/乙酰化/甲基化/SUMO化分别带 P/Ub/Ac/Me/Su 徽标、切割与降解=平头（灰阶）、募集和转运与激活区分（虚线箭头）。漏项可补，但每项必须有 `evidence` 和 `source={file,span:[start,end]}`。
- `evidence_strength`：材料直接陈述的关系保持 `reported`；由材料间接推断或预测的关系（如"可能""提示""is predicted to"）设为 `inferred`，图中以点线渲染并出现在图例"inferred / predicted"项中，同时写入 `uncertainty`。不得把推断关系画成与直接证据同等的实线。
- 区室：只有材料明确支持时才填实体的 `compartment`（extracellular/membrane/cytoplasm/mitochondria/er/golgi/lysosome/peroxisome/nucleus）及 `compartment_source`。跨膜受体不能仅因名称含 receptor 就猜位置；转运到核不等于组成性核定位。无法确定保持 `compartment=null`，图面显示 unspecified。区室分区中 membrane 带渲染为脂质双分子层（两条平行线），`compartment=membrane` 且有来源的受体/通道节点居中横跨双分子层，不再落在普通虚线框内。
- 范围：目标图之外的候选保持 `selected=false`。无法判断的关系不要画，写入 `uncertainty` 或 `change_records`。
- 数值：`data_values[]` 只保留真实来源数值。需要颜色编码时，将 `data_encoding` 设为 `{"property":"fill","label":"...","values":{"e0":-1.0},"sources":{"e0":{"file":"data.csv","span":[20,35]}}}`；每个值必须对应选中实体、真实数值和来源，不根据显著性或表达量猜数。
- 标题写入顶层 `title`。复核完成后设 `reviewed=true`，并追加 `change_records`，说明选择、纠错和未解决项。

然后执行：

```bash
python3 "$SKILL_DIR/scripts/build_pathway.py" /app/work --out /app/output/pathway.svg
python3 "$SKILL_DIR/scripts/export_check.py" /app/output/pathway.svg \
  --formats png,pdf --params "$SKILL_DIR/resources/journal_presets.json" \
  --preset auto
python3 "$SKILL_DIR/scripts/validate_diagram.py" /app/work /app/output
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

布局按前向边拓扑分层；只有关闭已有路径的一条边作为反馈边外侧绕行，不能把整个环的每条边都标成反馈。明确区室使用分区通道，未知区室不默认胞质。跨区室边优先直连，只有会穿过无关节点时才比较外侧正交通道；仅作为转运终点的区室不强制把其他实体拆成分区列。`--preset auto` 依次检查85/174/300 mm的实际缩放字号和线宽并选择首个合规预设；任务明确指定期刊/栏宽时必须改用指定预设，不得用 auto 覆盖。最后打开 PNG/PDF 预览，检查箭头、文字、遮挡、跨区室连线与图例；`validation.json` 有 fail 时修复，或将最终状态如实降为 partial。

## 源保留编辑既有 SVG

先检查源 SVG 的真实元素 ID 和文本，在 `/app/work/source_edit_plan.json` 写最小操作计划。每项必须带任务或原文的 `source={file,span:[start,end]}`：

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

支持 `set_text`、`replace_text`、`set_attribute`、`recolor_marker`、`reverse_line`。改边颜色时同步相关 marker；`reverse_line` 支持直接 line 或 `<g id>` 内 line，path 不擅自改写。匹配不唯一会停止，禁止修改几何属性、增减元素或改变 ID。

```bash
python3 "$SKILL_DIR/scripts/edit_source.py" /app/work/source_edit_plan.json --materials /input --out /app/output/pathway.svg
python3 "$SKILL_DIR/scripts/export_check.py" /app/output/pathway.svg --formats png,pdf --params "$SKILL_DIR/resources/journal_presets.json" --preset auto
python3 "$SKILL_DIR/scripts/validate_source_edit.py" /app/work /app/output --base-name pathway
python3 "$SKILL_DIR/scripts/finalize.py" /app/work /app/output
```

额外保留 `source_original.svg`、`source_edit_plan.json`、`source_edit_report.json`，检查原图和编辑图的 ID、文字数和形状数一致。

## 交付物与结果契约

- `pathway.svg`：真实 `<text>/<tspan>`，按 compartments/edges/nodes/legend 和每个实体/关系分组，关键图元带来源注释。
- `pathway.png`、`pathway.pdf`：实际渲染的预览与导出件；PNG 记录尺寸、DPI 和 RGB，PDF 区分矢量与位图后备。
- `entities_relations.json`、`provenance.json`：实体类型、方向、区室、数值、来源、版本、复核和修改记录。
- `pathway_layout.json`、`pathway.export_report.json`、`validation.json`：布局、未解析关系、节点边界一致性、图例边界、直线/曲线/反馈路径交叉与穿节点、修饰徽标位置、导出参数及逐项检查。`source_anchor_integrity` 对选中实体/别名、关系证据、区室、data_values 和 data_encoding 执行实际材料 `file/span` 回读，并核对来源 SHA-256；缺来源、quote不在区间、数值缺失或材料解析后变更均为 fail。源编辑另有 `edit_source_anchor_integrity`，替换文本必须出现在所引任务/材料区间。
- `result.json`：包含 `case_id`、真实 `status`、`main_result`、`editable_source`、`exports`、`mapping`、`sources`、`uncertainty`、`change_records`，以及原 `output_contract` 的全部顶层字段。路径填实际文件名；空图、缺复核、缺导出不得标 complete。

## 依赖、异常与限制

核心脚本仅需 Python 3 标准库。PDF 文本提取使用 `pdftotext`，后备 `pypdf/PyPDF2`；SVG 渲染优先 `cairosvg`、`rsvg-convert` 或 Inkscape，PNG 可用 ImageMagick。PDF 还可用无头 Chromium（Edge/Chrome，可用 `SKILL_BROWSER` 指定）输出矢量、字体内嵌的页面，并检查 `/FontFile*`、内嵌位图、文本可选择、MediaBox 和 A4 正文高度；原 SVG 未声明字体时仅在导出临时 HTML 补默认字体栈，不改可编辑源文件。ImageMagick 的 PDF 后备是位图并标 `vector_verified=false`。工具不可用时保留 SVG 并如实报告失败，不声称已嵌入字体或完成视觉检查。

材料缺失、不可读、目标范围不明、实体歧义、来源冲突和数据矛盾分别记录；未知关系或区室不猜。图元过多时按任务的自然机制拆面板，不缩小到不可读。复杂三维结构只降级为有证据的二维关系，不虚构空间位置。

`resources/bio_lexicon.json` 只负责候选识别；`journal_presets.json` 定义通用 85/174/300 mm 及 Nature 89/183 mm、Cell 85 mm、Science 58 mm 输出预设，任务点名期刊时选择同名预设，不用 auto 覆盖。PDF 使用真实毫米页面并核对 MediaBox。最小输入、复核示例和示意输出见 `resources/example_minimal.md`；三个通路结构自测题集见 `resources/case_gallery.md`；交付前逐项核对 `resources/checklist.md`；方法改进与创新边界见 `resources/method_notes.md`。均为示例与规范，不是正式案例答案。

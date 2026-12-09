---
name: sci-diagram-craft
description: 从科研材料（文字、数据表、草图描述）生成和编辑可复用的科研示意图。提供实体-关系抽取、分层 SVG 源文件构建、图例与数据映射、期刊参数导出检查的全流程。适用于机制图、流程图、结构关系示意图的生成与修改；不替代统计方法选择。
---

# Sci-Diagram-Craft：科研示意图生成与编辑 Skill

## 用途与适用条件

本 Skill 帮助 Agent 把科研材料（论文段落、数据表、任务描述）转成**科学上可追溯、可继续编辑、导出合规**的示意图。覆盖机制图、信号通路图、实验流程图、结构关系图、概念示意图的生成与编辑。

适用：
- 输入是真实材料（文本 / CSV / PDF 提取文本 / case.json），图必须从材料中抽取的实体与关系推导。
- 交付要求同时包含**可编辑源文件**（分层 SVG）与**导出件**（PNG/PDF）。
- 需要来源记录：图中每个关键元素能回到材料出处。

不适用：统计图表的统计方法选择、海报/封面版式设计、艺术插画、论文写作。

## 核心原则（每个案例都必须遵守）

1. **先抽取、后画图**：禁止凭领域常识补造实体名、数值、单位、时间点。图中出现的每个实体/数值必须能在抽取清单（`entities_relations.json`）中找到来源定位；抽取不到就标注为 `assumption` 并在 result.json 的 `uncertainty` 中说明。
2. **结构正确优先于美观**：箭头方向（激活/抑制）、上下游、包含/并列关系必须与材料一致；画错关系比画得难看严重得多。方向词映射见 `resources/relation_lexicon.md`。
3. **图例与数据严格对应**：图例项数、配色、标记必须与数据表分类一致；数据驱动重绘（改数据 → 重跑脚本 → 图同步更新）。
4. **源文件与导出件并存**：SVG 中文字是 `<text>` 元素（可选中、可编辑），元素按语义分组（`<g id="...">`），禁止把文字转成路径。
5. **诚实记录**：状态、来源、不确定性、修改记录写入 result.json；部分完成要写明限制，不伪造。

## 调用方式

工作目录约定（评测沙盒）：输入在 `/input/case.json` 与 `/input/task.md`；中间产物在 `/app/work`；最终交付在 `/app/output`。

```bash
# 1. 读输入，解析任务类型（mechanism / flow / structure / chart-edit）
python3 scripts/parse_case.py /input/case.json /input/task.md --workdir /app/work

# 2. 从材料抽取实体与关系（输出抽取清单，逐项带来源定位）
python3 scripts/extract_entities.py /app/work --materials /input

# 3. 构建分层 SVG 源文件（布局 + 图例 + 标注）
python3 scripts/build_diagram.py /app/work --out /app/output/diagram.svg

# 4. 导出 PNG/PDF 并做期刊参数检查
python3 scripts/export_check.py /app/output/diagram.svg --formats png,pdf --params resources/journal_presets.json

# 5. 汇总来源记录与结构化结果
python3 scripts/finalize.py /app/work /app/output
```

每步失败时：保留已完成产物，把错误与已尝试的修复写入 `/app/output/result.json` 的 `status` / `change_records`，不要静默跳过。

## 输入输出

输入：`case.json`（任务说明、材料路径、输出契约 `output_contract`）、`task.md`、材料文件（文本/CSV/PDF）。

输出（写入 `/app/output`）：
- `diagram.svg` — 分层可编辑源文件（语义分组、`<text>` 文字、内联来源注释 `<!-- src: ... -->`）。
- `diagram.png` / `diagram.pdf` — 导出件（按目标期刊参数）。
- `entities_relations.json` — 实体-关系清单，每项含 `source`（文件+位置）与 `confidence`。
- `provenance.json` — 元素→来源→版本→人工确认状态映射。
- `export_report.json` — 分辨率、尺寸、字体嵌入、线宽、色彩空间检查结果。
- `result.json` — 按 case.json 的 `output_contract` 字段填全，含 `case_id`、`status`、`sources`、`uncertainty`、`change_records`。

## 异常处理

- 材料缺失/无法解析 → status=`blocked_material`，写明缺什么，仍输出抽取阶段已得结果。
- 材料互相矛盾（如两处浓度不一致）→ 两处都记录，图中采用任务说明指定的一处，矛盾写入 `uncertainty`。
- 数据表与图例不符 → 以数据表为准重绘图例，不符项写入 `change_records`。
- 字体缺失 → 导出检查报告列出缺失字体并用回退字体（Arial/Helvetica），源文件保留字体族声明供后续替换。
- 导出失败（无 cairosvg/rsvg）→ 保留 SVG，用 matplotlib 后备渲染 PNG，并在 export_report 标注渲染路径。

## 关键方法说明

- **实体-关系抽取**：词典+规则（`resources/relation_lexicon.md`）识别实体（基因/蛋白/化合物/装置部件/步骤）与关系（激活/抑制/包含/并列/时序/因果），每个候选必须带原文 span 定位；LLM 可做归一化但不得新增无来源实体。
- **布局**：分层有向布局（上游→下游纵向流，并列实体横向排布），自动避让与网格对齐，字号层级 ≥8pt（印刷后）。
- **图例映射**：图例项直接从数据表分类列生成，配色表见 `resources/palettes.json`（色盲友好，分类数 ≤10 循环）。
- **导出检查**：预设见 `resources/journal_presets.json`（单栏 85mm / 双栏 174mm，300dpi TIFF 或矢量 PDF，字体嵌入检查）。

## 限制

- 抽取依赖词典与规则，未见于词表的关系类型按原文动词原文保留，不猜测语义。
- 自动布局不保证零交叉；交叉引导线在 export_report 中计数并提示。
- 复杂三维结构示意图建议降级为二维层级表达并注明。

## 最小调用示例

见 `resources/example_minimal.md`（示意流程，非正式案例结果）。

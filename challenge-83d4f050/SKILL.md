---
name: bio-pathway-draw
description: 从机制文字/材料生成与编辑生物机制图与通路图。生物实体命名规范（基因斜体/蛋白正体、同义名归一）、相互作用语义映射（激活/抑制/磷酸化/泛素化/结合/募集/转运）、区室感知的通路布局（膜/胞质/核）、反馈环识别、图例与数据编码一致性校验、可编辑 SVG 源文件与期刊导出。
---

# Bio-Pathway-Draw：生物机制图与通路图 Skill

## 用途与适用条件

把机制描述（文字、表格、带注释的草图）转成**每个实体、每条边都可回溯、区室与方向正确、图例自洽、可继续编辑**的生物机制图/通路图。适用：信号通路、调控网络、分子机制示意图。不适用：统计分析、实验设计、论文写作。

## 核心原则

1. **实体命名规范**：基因符号（human 全大写）默认按*基因斜体*、蛋白按正体渲染；同义名/旧名归一到材料中最常出现的写法并在 `entities_relations.json` 记录别名映射；物种前缀（如 At/hsa）保留不删。消歧不了的同名实体拆成两个节点并标注 `ambiguous=true`。
2. **相互作用语义**：动词映射到箭头类型+端点样式（resources/bio_lexicon.json）：激活（实线箭头）、抑制（平头线）、磷酸化（P 圆标箭头）、泛素化（Ub 圆标）、结合（无向或双箭头）、募集（虚线箭头）、转运（跨区室箭头）。匹配不到的关系保留原文动词为证据，type=`other`，不猜测。
3. **通路方向与拓扑**：上下游按材料语序与已知因果链确定；布局自上而下：膜外/受体 → 膜 → 胞质 → 核；反馈边（指向祖先节点）自动走右侧回流通道并在图例中注明。
4. **图例与数据编码一致**：颜色/线宽/节点大小若编码数据（表达量、显著性、时间点），图例项必须由数据表生成，校验脚本核对三者一致。
5. **可编辑与导出**：SVG 真文字、按区室/系列分 `<g>`；导出 PNG/PDF 并附参数检查报告。

## 调用方式

```bash
python3 scripts/parse_case.py /input/case.json /input/task.md --workdir /app/work
python3 scripts/extract_bio.py /app/work --materials /input      # 实体归一 + 生物关系抽取
python3 scripts/build_pathway.py /app/work --outdir /app/output  # 区室布局 SVG + legend + 反馈环
python3 scripts/export_check.py /app/output/pathway.svg --formats png,pdf
python3 scripts/finalize.py /app/work /app/output
```

## 输入输出

`/app/output`：`pathway.svg`（分层源文件，含区室背景带）、`pathway.png/pdf`、`entities_relations.json`（实体+别名+边+证据强度）、`provenance.json`、`export_report.json`、`result.json`（output_contract 字段 + status/sources/uncertainty/change_records）。

## 异常处理

- 输入缺方向信息 → 边标 `direction=unknown`，图例注明，status 记 warning。
- 同名基因/蛋白歧义 → 拆分节点 + `ambiguous` 标记。
- 图元过多（>40 节点）→ 按材料中的自然段落拆分面板（多面板 SVG），报告记录。
- 字体/导出失败 → 同通用导出约定，保留 SVG 源文件。

## 关键方法

- **归一化**：大小写/别名表（resources/bio_lexicon.json `aliases`）+ 材料内共现频率；归一决定记录到 change_records。
- **区室布局**：区室关键词（membrane/cytoplasm/nucleus/膜/胞质/核）映射到横向背景带；节点按区室分配 y 层，跨区室的转运边穿过背景带边界。
- **反馈环检测**：对 DAG 层级做祖先查询，非树边标记为 feedback 并用贝塞尔右侧绕行。

## 限制

- 词典未覆盖的修饰类型按原文保留；证据强度默认 `reported`，材料未给定量证据不给数值。
- 自动布局不保证零交叉；交叉数写入 export_report。

## 最小调用示例

见 `resources/example_minimal.md`（示意，非正式案例结果）。

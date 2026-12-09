# 最小调用示例（示意流程，非正式案例结果）

输入：一段机制描述 `materials/mechanism.txt`

```text
AKT 激活 mTOR。PTEN 抑制 AKT。mTOR 促进蛋白合成。
```

执行：

```bash
python3 scripts/parse_case.py /input/case.json /input/task.md --workdir /app/work
python3 scripts/extract_entities.py /app/work --materials /input
python3 scripts/build_diagram.py /app/work --out /app/output/diagram.svg --title "示例机制图"
python3 scripts/export_check.py /app/output/diagram.svg --formats png,pdf
python3 scripts/finalize.py /app/work /app/output
```

示意输出（示例，非正式案例结果）：

- `diagram.svg`：三个节点 AKT / PTEN / mTOR，两条边 AKT→mTOR（activation，蓝色箭头）、PTEN→AKT（inhibition，红色平头线），节点带 `<!-- src: mechanism.txt#[span] -->` 注释。
- `diagram.png` / `diagram.pdf`：按 `single_column_300dpi` 预设导出，附 `diagram.export_report.json`。
- `entities_relations.json`：实体 3 个、关系 3 条候选，均带原文定位。
- `result.json`：`status=complete_with_warnings`（若有警告），`sources=[mechanism.txt]`。

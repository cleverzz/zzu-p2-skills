# 最小调用示例（示意，非正式案例结果）

输入为一篇论文 PDF、一个实际模板 PPTX，以及“面向同行，5 分钟，4 页”的工作单。

运行 parse/extract 后，Agent 将内容复核为：1 标题与研究问题；2 方法（保留剂量和时间）；3 核心结果（引用实际 Figure 3，保留单位）；4 结论与限制。每页写非重复备注和 `file#span`，设 `reviewed=true`。

随后 build/render/validate/finalize，示意输出为 4 页 `presentation.pptx`、真实 `presentation.pdf`、4 张逐页预览、`slide_map.json`、`speaker_notes.md` 和完整 `result.json`。缺模板、页数不符、证据缺失或渲染失败均如实报 partial。

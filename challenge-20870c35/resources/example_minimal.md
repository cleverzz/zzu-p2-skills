# 最小调用示例（示意，非正式案例结果）

输入：一篇论文、实际 `template.pptx`，任务为“面向答辩评委，8 分钟，准确 6 页，保留 Figure 3 和限制”。

依次运行 `parse_case.py`、`extract_figures.py`、`extract_story.py`、`plan_narrative.py`。复核后，计划可让结论页在方法页之前出现，但 Figure 3 仍绑定对应结果证据；六页时间合计 480 秒。每个非标题页有一个问答项，例如“哪项限制最可能改变解释？”答案只引用限制页的要点和原文区间。

复核数字、图表、角色和问答后设 `reviewed=true`，运行 build/render/validate/finalize。示意交付包括可编辑 PPTX、PDF/六页 PNG、逐页证据、非重复备注、听众与叙事计划、问答手册、渲染记录和 `result.json`。该示例说明接口，不代表正式案例输出或平台得分。

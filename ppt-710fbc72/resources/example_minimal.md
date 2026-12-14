# 最小调用示例（示意，非正式案例结果）

输入：`starting.pptx`（4页，含一段方法、一张 Figure 3 和每页备注）与 `target.pptx`（另一套母版、布局和主题）。

运行 `parse_case.py` 后运行：

```bash
python3 /skills/weekly-skill/scripts/adapt_deck.py /app/work --materials /input --outdir /app/output
```

复核自动候选的4页文字、备注、Figure 3 和源字符区间，确认目标内容布局含正文占位符，设 `reviewed=true`，再执行 build/render/validate/finalize。

示意结果：新 PPTX 仍为4页，源段落与备注保留，Figure 3 等比放入目标版心；目标母版/布局/主题字节一致，正文不小于16 pt。交付源稿、适配报告、PPTX/PDF、4页PNG、证据映射和真实 `result.json`。该示例不代表正式案例输出或平台得分。

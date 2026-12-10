# 最小调用示例（示意，非正式案例结果）

输入为论文、实际模板和既有 4 页 deck。第一轮按 shape id 将第 2 页标题改为“Controlled assay: 5 nM T for 24 h”，并更新备注；运行 edit/diff/render，确认只改第 2 页。

第二轮以第一轮 PPTX 为源，精确替换第 3 页图注措辞，保留 20% 数值；再次 diff，确认只改第 3 页且母版/布局/主题字节不变。任一版本都可用对应 `source_original.pptx` 回退。

示意交付包括最终 `presentation.pptx/pdf`、逐页预览、两轮计划与原稿、`deck_diff.json`、页级证据、备注、版本记录和真实 `result.json`。

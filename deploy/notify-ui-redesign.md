# 通知中心 UI 重做 · 产出与验收记录（2026-12-04）

改动范围：仅三处允许面（index.html 通知区标记、style.css 末尾 .notify-* 新段、app.js 两个渲染函数的展示模板）。业务逻辑零改动；受保护面未触碰。

---

## 一、设计口径

### 1. Token 对照（全部复用现有 token，未新增全局变量）

| Token | 来源 | 通知中心用途 |
|---|---|---|
| `--accent` / `--accent-rgb` / `--accent-soft` | 赛博段按板块映射（cyan 默认） | 未读左缘光条、未读背景微光、readall/铃铛 open 态、标题点、focus outline |
| `--cy-cyan-rgb` `--cy-magenta-rgb` `--cy-violet-rgb` `--cy-lime-rgb` | 赛博段霓虹色板 | 类型色块六类映射、暗色面板边框/滚动条/角标 |
| `--fx`（强度旋钮） | 赛博段 | 全部辉光走 `calc(*var(--fx))`，克制（≤0.55 alpha） |
| `--cut`（13px，窄屏 10px） | 赛博段 | 暗色面板切角 clip-path、head 顶部霓虹细线起点、空态图标小切角 |
| `--r-sm/md/lg`（赛博 3/4/6px） | token 层 | 铃铛/按钮/条目圆角随主题切换 |
| `--glass-bg/border/shadow(-hover)` | 亮色玻璃层 | 亮色面板浅玻璃语言 |
| `--ink/--ink-deep/--slate/--steel/--stone/--charcoal` | 文字层级 | 标题/正文/时间/占位灰阶 |
| `--warn`（暗 #ff4d6d / 亮 #e2603f） | 语义色 | task_not_checked 类型色、亮色角标底色 |
| `--font-tech` / `--font-num` | 等宽 | 时间、暗色 readall、角标数字 |
| `--ease` | 动效曲线 | 全部过渡 |

### 2. 暗色规范（赛博皮肤语言）

1. 面板与任务卡同一语言：`clip-path` 双切角（--cut）、1px 霓虹边框 rgba(cyan,0.2)、外深影用 `drop-shadow`（clip-path 会裁掉 box-shadow 外影，卡片同款处理）、内辉光 `inset`。
2. head 顶部 1px accent 渐变细线（与 .task 卡 ::before 同款），起点 left:var(--cut)。
3. 辉光全部经 `--fx`，未读光条/角标/标题点带 8~10px 微辉光。
4. 类型色固定六类映射：task_start=cyan、task_end_near=magenta、task_not_checked=#ff4d6d、plan_item=violet、plan_ready=lime、system=slate；未读强调仍用当前板块 --accent。
5. 时间右对齐、11px 等宽（--font-num），未读时升为 --slate；未读态=左缘 3px 辉光渐变条+背景微光+标题提亮三重信号。

### 3. 亮色规范（浅玻璃语言）

1. 无霓虹、无切角、无辉光：面板 rgba(255,255,255,0.96)+blur(20px)，radius 14px，`--glass-shadow-hover`。
2. 类型色换用亮色板块色板（#2f7ab8/#c0692a/#bf4630/#2b8b96/#2c9367/#5f6b76），色块 9% alpha 底+同色边框，对比度达 UI 3:1。
3. 边框统一 rgba(23,32,41,0.06~0.16) 灰系，hover 用 4% 黑叠加；角标 var(--warn) 暖胶囊白字。
4. 未读三重信号同构：3px 实色左条（--accent）+`--accent-soft` 背景+标题 --ink-deep。
5. 时间 rgba 灰阶右对齐 tabular。

### 4. 动效

- 面板入场 180ms（透明度+6px 位移，--ease）；条目/按钮过渡 140~180ms；铃铛 active scale 0.96。
- `@media (prefers-reduced-motion: reduce)`：入场动画与全部 transition/active transform 关闭（已验证规则注入）。
- 退出为瞬时（JS 以 `hidden` 属性切换，零逻辑改动约束下不做出场动画）。

---

## 二、改动文件与行号

| 文件 | 位置 | 内容 |
|---|---|---|
| index.html | L89-95 | panel 加 `role="region" aria-label="通知中心"`；title 内加 `.notify-title-dot`。所有 id 不变 |
| app.js | L5020-5028 | 新增 `NOTIFY_KIND_META` 六类内联 SVG 图标表（纯展示，未知类型回退 system） |
| app.js | L5038-5068 | `notifyRenderList` 模板重写：条目=类型图标+主内容+右上时间三列 grid；空态=图标+双行文案。数据字段与跳转属性原样 |
| style.css | L4461-4911 | 末尾追加「通知中心 v2」覆盖段（旧段未删，后序覆盖，可整体回滚） |

style.css v2 段内关键行：L4572 `.notify-panel[hidden]{display:none}`（修复）；L4800 起条目 grid；L4825-4846 未读三重信号；L4849 起六类类型色两主题映射。

## 三、过程中发现并修复的问题

`display: flex`（作者样式）覆盖 UA 的 `[hidden]{display:none}`，导致 `panel.hidden=true` 时面板仍在视觉上渲染（点击命中测试被通知条目拦截）。修复：v2 段显式补 `.notify-panel[hidden]{display:none}`。修复后复测：外点关闭 → hidden=true、computed display:none、aria-expanded=false。

## 四、截图对照

整改前未留存像素截图；旧版特征（可从旧 CSS 复述）：38px 圆角铃铛、橙红圆形角标（#e8806b）、16px 大圆角不透明灰面板、无类型图标、未读仅靠标题前 6px 小圆点、空态单行灰字、无滚动条样式。以下为新版截图（deploy/screenshots/）：

| 文件 | 内容 |
|---|---|
| notify-dark-unread-fullpage.jpg | 暗色·2 条未读全页（角标霓虹徽章、面板层次） |
| notify-dark-panel-unread.jpg | 暗色·面板特写（类型色块、未读微光、时间右上） |
| notify-dark-empty.jpg | 暗色·空态（切角虚线框图标+双行文案） |
| notify-light-panel-unread.jpg | 亮色·面板特写（浅玻璃、左缘光条、暖色角标） |
| notify-light-fullpage.jpg | 亮色·全页（与亮色主区协调） |
| regression-task-sheet-focus.jpg | 回归·添加任务弹窗聚焦=单层边框 |
| regression-calendar.jpg | 回归·日历板块无串扰 |

## 五、行为回归记录（全部通过）

| 项 | 结果 | 证据 |
|---|---|---|
| 30s 轮询 | PASS | Network：`GET /api/notifications?limit=20` 三连，间隔 30123ms / 29995ms，全部 200 |
| 点条目→已读+跳转+角标减一 | PASS | 锻炼板块点未读条目：badge 2→1、is-unread 2→1、data-section exercise→study |
| 「全部已读」→角标消失 | PASS | 键盘 Tab+Enter 触发：badge "0"+hidden=true、is-unread=0 |
| 面板外点击关闭 | PASS | 点主区统计卡：hidden=true、display:none、aria-expanded=false |
| 未登录/401 停轮询 | PASS | 登出后观察 36s：0 次 notifications 请求 |
| Console 无 error | PASS | console_messages 全量扫描：NONE |
| reduced-motion | PASS | document.styleSheets 含该 media 规则及 .notify-* 选择器 |
| 无串扰·弹窗聚焦 | PASS | .sheet-group computed：单层 0.667px 边框+赛博 inset 辉光（原样） |
| 无串扰·日历 | PASS | 35 格/徽标/切角卡片渲染正常（截图） |
| 无串扰·任务卡/统计卡 | PASS | 全页截图中样式无异常 |
| 主题切换 | PASS | 暗↔亮往返，面板/bell/角标两套主题各自成立 |
| 键盘可达 | PASS | bell→readall→条目 Tab 链路、Enter 触发、focus-visible outline 保留 |

语法：`node --check app.js` 通过；style.css 大括号 1189/1189 配对。

## 六、回滚方式

- style.css：删除 L4461-4911 的「通知中心 v2」段即可完全回到旧版视觉（旧段原样保留）。
- index.html/app.js：还原 L89-95 标记、删除 NOTIFY_KIND_META、还原 notifyRenderList 旧模板（见 git 历史或本文档对照）。

## 七、遗留项

- 面板出场为瞬时隐藏（约束 JS 零改动所致）；如需 ≤200ms 出场过渡，需在 notifyToggle 中延后设置 `hidden`（一行展示层改动，待确认后另行实施）。
- 测试数据（uid=20 的 ui-test-* 通知）已清理；browser_notify 账号历史通知也已在空态验证时清空。

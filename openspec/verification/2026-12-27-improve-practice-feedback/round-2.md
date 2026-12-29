# Verification Report: improve-practice-feedback

**独立验证第 2 轮，未通过。暂不建议同步正式规格或归档。** R01 与 R02 通过。R03 在提前作答跨越到期时刻后，会把后来完成的评分当成本轮新作答。

## Summary

| 维度 | 结论 |
| --- | --- |
| Completeness | 本地 `spec-driven`，`instructions apply` 显示 4/4 项已勾选，未缺跟踪文件。3 份增量共 4 条 ADDED，均已定位实现，未涉及修改、删除或重命名。任务 1.3 有未满足的验收条件。 |
| Correctness | 4 条要求和 11 个场景均有核对证据。3/4 条要求完全符合，10/11 个场景通过。「空库、归档、完成与失败」中的完成判定未通过。 |
| Coherence | 设计决策 1、2、4 符合。决策 3 的提前练习排除条件不完整。实现沿用 Vue 单文件组件、组合式函数、双语词典、棋局快照与既有传输模型。常规按钮高度有一项轻微偏差。 |

受验版本为工作区交付件，基础提交 `2aad810`，含未提交文件。送测副本 `frontend/src/features/study/useStudyCatalog.ts` 的 SHA-256 为 `6E08DA73520658D1529FE1BAF5D54DDD07815DD31B94839FFAEAC02AB2522A7A`。依据为《产品演进方案》第 5、10、12 节的 P0 相关条目、当前提案、设计、任务、增量规格，以及正式的界面、对局、计时、恢复、点目、关键手练习、着手评级、错题复练规格。

## Issues

### CRITICAL · 1

**C1　提前作答在到期后评分，错误触发「本轮已练完」。** 违反 `docs/product/evolution/README.md:142`、`openspec/changes/improve-practice-feedback/design.md:15` 和该变更 `specs/spaced-study/spec.md:29–31`。这会误导棋手判断当天是否实际复练。两次复现中，服务端作答时间和下一次排期都能正确读回。

1. **跨秒评分**　独立端口 58181，唯一题目，上海时间 12 月 25 日 21:00 收藏，原到期秒为 `1798290000`。次日 20:59:59 通过「提前练习」提交白 48 的 K10。真实 SQLite 历史已有 `at=1798289999, status=pending, revision=0`。保持估值等待，到期时前端定时读取目录，返回 `now=due=1798290000, revision=0`。放行估值，服务返回原记录 `advanced=true, advanced_at=1798290000`，题卡修订升至 1。返回列表并选择「今天再练」，实际出现「本轮已练完」。期间没有到期后的新作答。
2. **补评旧记录**　独立端口 65504，次日 09:00 提前作答，模型条件不符，持久化为 `at=1798246800, status=unscored`，排期未动。关闭复练。21:00 恢复原评分条件，进入到期题「查看对照」，只点旧作答的「补评」。响应仍为同一请求，`at=1798246800, advanced_at=1798290000`。返回列表再次误报本轮完成。此路径无需竞争请求或精确控制评分时长。
3. **对照组**　独立端口 52543，09:00 提前作答且当场获评，显示「暂无到期题」。下次到期时新作答并获评，显示「本轮已练完」。两条正常路径均正确。

原因见 `frontend/src/features/study/useStudyCatalog.ts:27–45,71–75`。当前按版本记录是否进入过到期列表，只核对评分推进与修订递增，未核对原始作答是否已到期。`frontend/src/features/study/StudyDialog.vue:191–210,243–255` 中新作答与补评都会进入该逻辑。`backend/src/ifgo/study/store.py:210–257` 已区分作答时间 `at` 和评分推进时间 `advanced_at`。

**建议**　记录本轮到期目标的版本、原修订和原到期秒，仅在版本、原修订相符、`attempt.at >= 原到期秒` 且该次作答实际推进对应修订时计入完成。保留现有提前练习与补评排期规则。为上述两种误报路径补浏览器回归，并保留准时新作答可完成的正例。

### WARNING · 1

**W1　普通复练按钮略低于产品方案的 40 px 基准。** `docs/product/evolution/README.md:238` 要求常规控件沿用 40 px。`frontend/src/features/study/StudyDialog.vue:569–573` 设置 36 px 最小高度，中英文 1366 × 768 和 1920 × 1080 下「停一手」「直接揭晓」「再练一次」实测约 38 CSS px。建议常规样式沿用 40 px，保留 `StudyDialog.vue:615–619` 的窄窗 44 px。未观察到因此遮挡或无法操作。

### SUGGESTION · 0

## Scenario Coverage

下表前端路径相对 `frontend/src/`，浏览器用例相对 `frontend/tests/`。

| 任务与场景 | 证据及判定 |
| --- | --- |
| 1.1 计时中查看题库 | 通过。`features/desk/Desk.vue:57–135,150`、`features/study/StudyClock.vue:10–53`、`screens/menu.ts:96–98,166–172`。独立端口 55144，两页 9 路快棋。白 05:00 变为 04:58，进入读秒 8 秒 × 2，棋盘保持键盘焦点。按回车回局，手数、轮次、余时和服务一致。受控 AI 等待期间黑 30:00 变为 29:56，返回落点 15 后轮白 30:00。练习页观测到 0 次 POST。 |
| 1.1 另一页改变对局 | 通过。另一页暂离后撤下回局入口，恢复后仍为白读秒 8 秒 × 2。双停后显示已停表，回局仍为 `scoring`、共 3 手。确认终局后撤下入口。`feedback_browser.py:13–88` 覆盖不限时、试下、历史滚动与终局。 |
| 1.1 棋钟暂不可核实 | 通过。`api.ts:33–41,55–79,98–125`、`features/study/StudyClock.vue:12–22`。受控 WebSocket 关闭后隐藏余时与入口，重连未收到快照时仍提示核对，重新接纳快照后显示新状态。`recovery_browser.py:713–760` 覆盖序号缺口、迟到帧和实例切换。 |
| 1.2 原谱第三点 | 通过。`practice.ts:225–260,332–356`、`features/practice/Impact.vue:6–30`、`features/practice/ComparisonTable.vue:7–41`。白 48 选 K10，主位相对 Q18 少 3.9 目，实战 S12 少 6.5 目。落子前白胜率 5.6%，三行变化分别为 −2.3、−3.0、+1.7 个百分点。揭晓前未展示对照。 |
| 1.2 同点、好手和停着 | 通过。`features/practice/feedback.ts:41–74` 按盘上坐标去重，保留每行身份，空值与 0 分开。`board-art.ts:159–182` 区分金色双环、朱红方标和圆标。`recovery_browser.py:2018–2083` 实测 0 点命中 A9，`feedback_browser.py:90–155` 和独立补评实测停一手、好选择提示。 |
| 1.2 未评分、直接揭晓或重试 | 通过。`practice.ts:245–265,332–398`、`features/practice/Impact.vue:16–29`。原谱估值不足时说明暂无法评分及原因，退出双盘后保留原因。重试重新遮住答案，直接揭晓仅列实战和一选。切语言后重开未带入旧选择。 |
| 1.2 复练独立选择与补评 | 通过。`features/study/StudyDialog.vue:191–225,243–255`、`features/practice/feedback.ts:27–39`。`feedback_browser.py:175–206` 将另一页 A19 排在历史首位，主位仍为本次 K10。独立实例同一题使用受控估值、实际写库，复练和原谱读数一致。补评成功后主位为目标作答。 |
| 1.2 未评分与历史隔离 | 通过。`features/study/StudyDialog.vue:22–37,133–162,441–481`、`features/study/AttemptHistory.vue:12–32`。发送中不报已记录，条件不符时显示已记录未评分与补评说明，补评失败不残留上一选择。历史和直接揭晓只有两行身份。中断与并发持久化由 `backend/tests/test_study.py:200–238` 覆盖。 |
| 1.3 收藏、重试和重复操作 | 通过。`features/practice/PracticeAnswer.vue:9–45`、`features/study/schedule.ts:7–37`、`backend/src/ifgo/study/store.py:164–188`。真实服务首次收藏显示 2026/12/26 21:00:00 和棋桌路径。另一页以 UTC 显示 13:00:00，题卡相同。已归档再收藏指向归档。模拟写失败后无成功提示，原位重试成功。 |
| 1.3 等待到期与提前练习 | 通过。`features/study/useStudyCatalog.ts:13–26,46–69,77–91`。到期前一秒与到期时刻分别为 0、1 道。提前作答前有排期说明。两页归档与恢复反序响应仍服从最新目录，未发生重复写。`feedback_browser.py:223–327` 覆盖跨页刷新和两个时区。 |
| 1.3 空库、归档、完成与失败 | 部分失败。`features/study/StudyDialog.vue:291–351` 空库可去复盘，全归档可跳转，读取错误单列且可重试，不假报零题。正常新作答可完成，重新打开不沿用完成状态。提前作答延迟评分会误报完成，见 C1。 |

## Integration

- 任务 2.1 在临时树 `ifgo-p0-r2-5f158dd51532` 中复制交付源码和测试，单独安装依赖。测试服务仅绑定动态分配的 `127.0.0.1` 端口，使用测试样谱、临时棋谱根、临时 SQLite 与新建浏览器上下文。独立试验前后样谱与分析缓存字节相同。未连接原有实例。
- Node 24.22.1、Python 3.12.9、Playwright 1.64.0。系统 npm 初次使用 Node 20 导致缺少 Rolldown 原生依赖，改用指定 Node 执行 npm CLI 并重新安装后，`npm test` 69/69，`npm run build`、`npm run test:recovery` 均退出 0。隔离套件包含故意断线、无引擎及存盘失败测试。部分浏览器关闭时可见 Windows 连接重置日志，未影响断言。
- `pytest -q tests/test_study.py tests/test_game.py tests/test_review.py tests/test_recovery.py tests/test_result_recovery.py` 共 174 项通过。涵盖排期、并发、题库迁移、备份与版本隔离。`openspec validate --all --strict` 为 21/21。双语说明见 `README.md:538–549`、`README.zh-CN.md:382–393` 和 `docs/engineering/study.md:5–10`。
- 独立端口 64071，简中与英文各在 1366 × 768、1920 × 1080、1093 × 614、768 × 1024、390 × 844、320 × 700 检查原谱与复练。每组揭晓前后棋盘边界相同，四角交叉点可命中，无水平溢出。390 宽的复练反馈、读秒、补评和再练在首屏可见，320 宽的英文需要纵向滚动。方向键、回车、Esc、取消删除与返回入口焦点均有抽查。删除确认默认聚焦取消。

## Limits

使用测试引擎提供可控应答、估值和延迟，实际计时、WebSocket、HTTP、版本与排期由交付服务运行。没有测量真实 KataGo 搜索速度或真人试用效果。缩放采用 Chromium 1.25 设备比例与 1093 × 614 等效视口，强制颜色采用浏览器模拟，未改用户 Windows 缩放或系统配色。未穷举所有尺寸与强制颜色组合。上述范围不影响 C1 的复现。

## Final Assessment

1 项阻断问题，1 项警告。建议先修复 C1 并补充跨到期评分和旧作答补评用例，再由新的独立上下文复验。本轮未同步、未归档。

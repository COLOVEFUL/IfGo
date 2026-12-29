# `improve-strength-report` 独立验收报告

2026-12-29，Windows，Python 3.12.9，Node 24.22.1，Chromium。按 `spec-driven` 变更工件和 `docs/product/strength-report/design.html` 的 P0、P1 验收。查询数采用已确认的十四档预算。

**结论为通过，可以同步正式规格并归档。** 未发现阻断问题，有一处低优先级文案建议。

| 维度 | 验收结果 |
|---|---|
| 完整性 | `openspec instructions apply` 返回 8/8 项已完成，核对了全部 8 条需求，其中修改 5 条、新增 3 条 |
| 正确性 | 8/8 条需求、26/26 个场景均有实现及测试或独立复现证据 |
| 一致性 | 分段、原位重下、十四档统计、按色任务、快照与轻量进度符合设计。使用既有棋盘、评级、练习、协议生成和引擎调度路径 |

## 分项证据

| 需求及场景 | 核验结果 |
|---|---|
| 隔离的人类选点概率，3 个场景 | `backend/src/ifgo/review/strength.py:438–493`、`engine_process.py:323–377`、`engine_protocol.py:51–76`。实测临时副本中的 KataGo v1.19.0 Eigen、g170e-b10c128 和 Human SL b18c384nbt-humanv0。在第 8 手停着、第 11 手落左上角的构造谱逐档调用，14 档均返回有效实战点概率，合计 19.54 秒。`backend/tests/test_difficulty.py:131–150` 及 `test_review_strength.py:354–409,454–520` 覆盖 1 visit、8 个方向、历史、轮次、损坏策略及错误处理。对弈预设仍是 5 级、原 5 个段位及最强档。 |
| 本局人类棋风档及稳定性，5 个场景 | `backend/src/ifgo/review/scale.py:5–26`、`profile.py:73–128`、`wire/review.py:284–366`。独立用整数分值、无序分组组合及多项式权重、分数计票复算 240 组输入，端点或拒报结果全部一致。`backend/tests/test_review_strength.py:101–224,622–627` 及 `frontend/tests/hints.test.mjs:703–735` 覆盖跨级段、非相邻峰、并列、边界、无信息、新增 2D/4D/6D/8D 单档及相邻档，拒绝旧标尺、错误端点和不完整样本。 |
| 可取消、可复核的评估任务，3 个场景 | `backend/src/ifgo/review/strength.py:228–345,402–437`、`review/jobs.py:297,385`、`application.py:86`。同谱共享、异谱冲突、旧任务取消、原谱替换与删除、分析内容变化、权重替换、引擎切换、重算及退出均有隔离测试。独立双页实测在途断线、重连、切换英文再刷新，始终只有一次启动 POST，最终共 896 次，两个页面均收到完成提示。 |
| 按谱面手数分段查看表现，2 个场景 | `frontend/src/features/review/performance.ts:21–100`、`StrengthSegments.vue:9–66`。另造 181 手谱，第 60 手停着、第 181 手缺一选。全局黑方可评 90/91，白方 89/90。末段显示 0/1 和 0/0，均损无值，不出题。相邻两段同为 0.0% 一选率，均损 2.0 与 4.0 目，提示吻合。切段、换色和重下前未触发模型查询。短谱、小棋盘覆盖见 `frontend/tests/hints.test.mjs:737–765`。 |
| 按色任务、复用与进度，3 个场景 | `backend/src/ifgo/review/strength.py:347–400,438–474`、`frontend/src/features/review/useStrength.ts:36–77,134–244`。独立浏览器先估白得到 8D，再补黑得到 2D，各 448 次，每方每档恰好 32 次，重复开关与切段后仍为 896 次。关闭面板并保持任务在途 2.25 秒，新增快照读取为 0。`backend/tests/test_review_strength.py:521–539,629–783`、`frontend/tests/hints.test.mjs:767–787` 覆盖先黑后白、取消及失败保留黑、整单共享、禁止扩单、16 份上限、进度限频、序号缺口及失效。 |
| 原谱双方棋力报告，5 个场景 | `frontend/src/features/review/StrengthProfiles.vue:13–154`、`StrengthDialog.vue:98–160`、`strength.css`。运行 `frontend/tests/strength_browser.py`，核对模型引导、重合与包含区间、宽区间与边界、区分度不足、方法、推荐更新、键盘与焦点、正式棋钟及只导航回局。中英文 1366×768、1093×614、390×844、320×700 与强制高对比度回归通过。另查看构造谱截图，320 像素下重下入口首屏可见，高 44 像素，长姓名截断，十四档端点与文字可辨。 |
| 由本局表现回到一手棋，3 个场景 | `frontend/src/key-moves.ts:23–59`、`features/review/StrengthBoard.vue:10–27`、`StrengthDialog.vue:72–87`、`practice.ts:139–160`。第二段首题为黑 61，切换后为白 80。盲练截图仅显示到黑 79，揭晓后下一题禁用，未跳到第三段白 174。返回原谱停在第 80 手。另验证同名换谱阻止旧题，重读回第 0 手。既有回归覆盖看谱、收藏、无题、原筛选保持及修改分析内容阻止旧目标。 |
| 棋力报告的阅读与后台入口，2 个场景 | `frontend/src/features/review/ReviewView.vue:21–22,38–40,187–193`、`StrengthProfiles.vue:55–90`、`useStrength.ts:255–263`。关闭不取消、后台完成不抢焦点、重开后可补算、取消前说明跨页影响、默认焦点在继续估算，Esc 逐层返回，确认后两页同步且可重试。失联期间停止沿用旧结果，提示文案见下。 |

## 集成与文档

- 在临时副本执行 `ruff check .`、`ty check src`、`pytest -q`，静态检查通过，615 项测试通过。`npm run contracts:check`、`npm test`、`npm run build` 通过，前端 74 项测试通过。`npm run test:recovery` 输出 53 组通过，`openspec validate --all --strict` 通过 22/22。
- `backend/src/ifgo/wire/review.py:267–383`、`wire/events.py:63`、`review/routes.py:64–77` 和生成契约一致。双语 README、`docs/engineering/ai-analysis.md:180–192`、`docs/product/README.md:3` 已说明十四档、复用和新预算，区分原型与实际程序。`AGENTS.md` 为 11,978 字节。
- 独立构造谱在 1366×768 下测 30 次，从点击至第二个动画帧，打开 P95 为 50.0 毫秒，切段 P95 为 44.1 毫秒。该样本达到 200/100 毫秒目标，使用本机已发布构造整谱及受控策略响应。

## 问题等级

- **CRITICAL 0，WARNING 0。**
- **SUGGESTION 1。** `frontend/src/features/review/StrengthProfiles.vue:25` 断线时两方标题使用 `study.verifying`。独立复现中，无正式棋的报告也显示“正在核对棋钟…”，英文对应 `Checking game clock…`。建议改用已有的 `strength.checking`，保留正式棋钟自己的提示，并补充无计时局断线时的标题断言。重连、结果接纳和任务调度正常。

## 验证边界

未独立完成真实引擎整盘 448/896 次多次计时、跨后端冷暖启动、单方与双方中位耗时比、前台并发 P95 上限、真人试用或棋站校准。真实模型验证限于同一局面十四档，整任务计数与并发使用受控响应。上述扩展测量不在本次任务要求的隔离样本验证之外另作达标声明。

未操作日常棋谱或服务，未改交付件、正式规格或归档。自动审批策略拒绝递归删除本轮临时副本，未给出更细原因，`%TEMP%\ifgo-vfy-strength-j3e6gf8k` 留有隔离源码、依赖、CPU 模型副本及验收材料。

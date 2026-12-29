# 独立验收报告 · add-review-strength-estimation · 第一轮

2026-12-28，Windows，当前工作树。**本轮未通过，暂缓同步及归档。** 有 1 项阻断问题、3 项警告和 1 项交付建议。

## Summary

| 维度 | 结果 |
| --- | --- |
| 完整性 | 仓库本地 spec-driven 变更，`status` 及 `instructions apply` 显示任务 15/15 勾选。3 份增量规格共 9 个 ADDED 需求、22 个场景，均找到实现。无修改、删除或重命名要求。 |
| 正确性 | 映射 9/9 个需求，逐项核查 22 个场景。4 个需求存在部分偏差，涉及受限时停止提交、一选命中数、焦点、更新后恢复。既有自动检查全部通过，附加验证能复现下列问题。 |
| 一致性 | 估算服务、调度、来源、评级、Vue 组件、双语词典、生成契约和本地存储边界与现有结构一致。设计第 2、5 节有偏差。已有构建产物与源代码不完全同步。 |

## Issues

### CRITICAL

1. **确认模型已受限后仍连续发出余下查询，原任务也不可取消。** 对应 ai-engine「后台评估与来源变更」及设计第 5 节。用临时 76 手谱和可控引擎阻塞第一条查询，将同路径临时模型从 `model-1` 改为等长的 `model-2`。GET 已返回 `blocked`、`strength.weights`，但服务的 active 仍在。带原始正确 job_id、basis 和两个版本发出取消，得到 409 `strength.stale`。放行第一条后总调用数仍达 **640**，最后才以 `error/strength.stale` 收尾。未发布错误档位，但受限后继续消耗算力、占用唯一估算任务。原因见 `backend/src/ifgo/review/strength.py:233–262,285–341`，读到不同依据时只隐藏快照，逐手仅核对谱与分析字节，直到终态前才复核人类权重。建议获知当前来源不可用时立即停止对应任务，并在没有读请求的情况下也能在每手边界发现失效。补两种情况下的调用次数、任务释放、跨谱重试和无档位断言。现有 `backend/tests/test_review_strength.py:359–425` 的 weights 分支只检查最终错误。

### WARNING

1. **一选命中次数未呈现。** review-strength「独立的黑白整谱统计」要求分别给出命中数与比率。`frontend/src/features/review/performance.ts:11–19` 已算出 hits，`frontend/src/features/review/StrengthDialog.vue:145–157` 只显示百分数。独立 76 手测试谱两方各可评 38 手，黑命中 36、白命中 35，实见 94.7% 和 92.1%，看不到 36 和 35。建议同格列分子和比例，并补双语、窄窗及空分母检查。
2. **分析更新后的重开提示无法恢复。** 在隔离 Chromium 中完成估算后，只改有效分析文件里第 21 手后的一选目差，同谱、同预算、同指纹。点击「看原谱」正确阻止旧跳转并提示「分析已更新，请重新打开报告」。按提示 Esc 关闭后重新打开仍显示同一句话。记录到两次 GET strength，未重新读取详情，旧版本不会改变。见 `frontend/src/screens/review.ts:162–175,350–365`、`frontend/src/features/review/useStrength.ts:56–78,99–116,183–190`。建议在重开或显式重新核对时只读更新原谱详情与整谱状态，在同一文件、同一谱版本下接纳新分析。原谱也换版时明确引导重开棋谱。补测试验证过期题不能打开且按提示操作能恢复。
3. **Tab 焦点会离开弹窗。** 设计第 2 节要求焦点仅在弹窗内移动。`frontend/src/features/review/StrengthDialog.vue:86–99` 使用原生模态框，未处理首尾环绕。在 1366×768 的 Chromium 中，标题获焦后按 Shift+Tab，或从标题连续正向 Tab 八次，均观测到 `document.activeElement.tagName === "BODY"` 且对话框不包含当前焦点。正向再按一次回到关闭按钮。建议让标题、首尾可见且启用的操作以及展开说明都参与正反向环绕，验证任务状态使按钮消失时的焦点。Esc 和正常关闭回焦已通过。

### SUGGESTION

1. **交付前重建前端。** 检查时工作树 `frontend/dist/assets/start-CqQVy5Kv.css` 和 `start-DwYqA3Jo.js` 对应较早构建。独立 Node 24.22.1 两次构建均生成 `start-BhAif8-m.css`、`start--dUF5_jB.js`。CSS 比对确认旧包缺少 `frontend/src/features/review/StrengthDialog.vue:224–225` 的窄窗均衡换行。修复后重新构建并以新资源验证。

## 需求、场景与证据

| 增量需求 | 逐场景核查 |
| --- | --- |
| review-strength · 独立的黑白整谱统计 | ① 黑白方向及分母。Node 验证白实战 4、可评 2、命中 1、50.0%、均损 1.5 目。界面有警告 1。② 无可评手与问题手去重。黑空集返回 null，两手同一选在全部问题手中均保留，精选仅一项。一选停着仍可评。③ 整谱暂不可用。旧曲线缺指纹、无效缓存、同名换谱均不生成可用版本，进行中与暂停状态不展示统计。见 `frontend/tests/hints.test.mjs:682–703`、`frontend/src/key-moves.ts:23–67`、`frontend/src/features/review/useStrength.ts:40–47,183–190`、`backend/src/ifgo/records/source.py:60–80`、`backend/tests/test_review.py:1301–1328`。 |
| review-strength · 棋风参考的适用局面 | ① 31/32/64 的计数、全选和奇数下标均有逐项断言。② 10/11/170/171 手、5%/95% 及外侧数值按落子前筛选。③ 特殊局面。9/13 路、摆子、让子、白先、非标准贴目受限，野狐 375 归一到 7.5。另测双方 30/31 手返回 blocked，POST 409 strength.ineligible。见 `backend/src/ifgo/review/profile.py:31–67`、`backend/tests/test_review_strength.py:29–85`。 |
| review-strength · 棋手身份与估计隔离 | ① 本机人机谱与外部副本。新旧私有标记及 imported 路径隔离，本机人类执白时黑为 AI、总预算 320。② 标签与胜负。独立替换姓名、BR/WR、胜方及缺失胜负，逐次更新谱版本和分析版本，固定响应共完成 1,920 次，三份黑白结果逐项相同，原谱和完整分析字节未变。未知胜负与外部身份有单独说明。见 `backend/src/ifgo/records/source.py:83–84`、`backend/src/ifgo/sgf.py:325–356`、`backend/tests/test_review_strength.py:71–86,319–335`、`frontend/src/features/review/StrengthDialog.vue:173–180`。 |
| review-strength · 本局人类棋风档及稳定性 | ① 相近档、跨级段、精确 0.02、刚超界和下溢用固定向量验证。对 trial.json 独立以四组及删一组的算术均值重算，黑五次依次 5K、5K、5K、1K、1K，白五次为 1K/1D、1K/1D、1K/1D、1D、1K/1D。最终黑 5K～1K，白 1K～1D。② 峰值分离和端点。另测 5K/1D、连续三档均返回空，单端 20K、9D 分别保留，界面含端点提示。见 `backend/src/ifgo/review/profile.py:17–20,70–93`、`backend/tests/test_review_strength.py:89–140`、`frontend/src/features/review/StrengthDialog.vue:55–64`。 |
| review-strength · 可取消、可复核的评估任务 | ① 双页与取消。普通情况下同源共享、异谱忙、关闭继续、精确取消、重复取消及旧任务不误伤、16 项淘汰通过。② 重算、同名删改与分析内容替换阻止旧结果，受限模型仍持续调度见阻断 1。③ 中断与重连。浏览器测试覆盖棋钟核对与只读恢复，另测切英文和刷新后复用，仍只有一次启动 POST 和 640 条查询。新 AppState 无旧终态。见 `backend/src/ifgo/review/strength.py:178–283`、`backend/tests/test_review_strength.py:234–444`、`frontend/src/features/review/useStrength.ts:81–182`、`frontend/tests/strength_browser.py:68–146,154–211`。 |
| game-review · 原谱双方棋力报告 | ① 首开无额外查询，缺模型可手动进入管理，短谱不诱导安装。② 黑 1K～1D、白 1D～3D 出现重合提示，单方可估有单方操作。③ 中英、1366×768、1093×614、390×844、320×700、强制颜色、关闭还焦、棋盘尺寸、正式局 01:25 转读秒、断线核对和只导航回局通过。另测 320×700 中英文报告横向溢出均为 0，弹窗操作高 44 px。焦点环绕见警告 3。见 `frontend/src/features/review/ReviewView.vue:29–38,174–190`、`frontend/src/features/review/StrengthDialog.vue:27–65,94–181`、`frontend/tests/strength_browser.py:58–211`。 |
| game-review · 由本局表现回到一手棋 | ① 严重程度、损目、胜率损失、手号排序复用 bySeverity。浏览器验证看谱定位、重下白 22 时答案隐藏、揭晓后 K10、收藏、下一题 44、回谱、黑方筛选保持。② 无题侧有说明，换版后阻止跳转，后续恢复见警告 2。见 `frontend/src/key-moves.ts:47–55`、`frontend/src/practice.ts:139–175`、`frontend/src/features/review/StrengthDialog.vue:78–85,158–170`、`frontend/tests/strength_browser.py:91–148`。 |
| ai-engine · 隔离的人类选点概率 | ① 坐标与概率。真实 Eigen 实例用含停着的前缀检查第 11 手点 0，十档人类策略各查 1 visit，全部返回有限自然对数值，合计 1.623 秒。② 缺数组、形状、数值、非法实战点、错误行棋方及队列超时受控验证均不出档，不用主网兜底。见 `backend/src/ifgo/review/strength.py:344–359`、`backend/src/ifgo/engine_process.py:325–375,475–484`、`backend/src/ifgo/engine_protocol.py:49–77,146–179`、`backend/tests/test_review_strength.py:128–140,265–315,359–425`。 |
| ai-engine · 后台评估与来源变更 | ① 用户恢复对局。优先级 −100，最多一个在途，现有二槽、防饥饿、取消与切换回归通过。② 同名替换或退出。启动前后独立检查人类模型，切换或退出清除结果，正常取消无未决请求。模型已受限仍继续发送，见阻断 1。见 `backend/src/ifgo/engine_process.py:98–170,394–425,465–473`、`backend/src/ifgo/application.py:79–86`、`backend/src/ifgo/lifecycle.py:85`、`backend/src/ifgo/review/jobs.py:297,385`、`backend/tests/test_analysis_queue.py:22–118`。 |

## 任务与独立检查

- 1.1–1.3、2.1–2.4 已核对同字节校验、跨端契约、抽样、算法、真实 CPU 及双语说明。分析专题见 `docs/engineering/ai-analysis.md:180–188`。命中数和来源受限边界见上。
- 3.1–3.3 已核对生命周期、GET 无排队、POST 校验、异谱冲突、同源复用、版本冲突、终态淘汰和重启隔离。ASGI 检查覆盖 400、403、404、409、422、503，GET 为 no-store。见 `backend/src/ifgo/review/routes.py:64–77`、`backend/src/ifgo/wire/review.py:266–321`。临时实例中的固定原谱与完整分析在成功估算前后字节一致。
- 4.1–4.3 运行隔离浏览器回归并另建随机本机端口、临时源代码、构建目录和临时棋谱库进行补充验证。用户操作和限制见 `README.md:108–118`、`README.zh-CN.md:69–71`。产品入口见 `docs/product/README.md:3`。正式界面显示实验性人类棋风参考，无平台标尺选项。
- 5.1–5.2 执行 `python -B tools/check.py`，退出码 0。交付测试 5 项、稳定性工具测试 4 项、Ruff、ty、后端 596 项、contracts:check、前端 71 项、类型与构建、隔离 Chromium 回归均通过。独立再次执行 `openspec validate --all --strict` 得 21/21。另启动临时工作目录、临时日志的 KataGo v1.19.0 Eigen，主网 g170e-b10c128，b18c384nbt-humanv0 摘要为 `637746e44f0efe00ad1245a50aa9bbf0716efe364c43965ead97bd6835d84ab5`。普通任务的精确取消实测 67 毫秒，任务已完成，未决请求 0，本测试引擎已停止。未连接日常服务或读写用户棋谱。

## 未独立复测的范围

- `docs/engineering/performance.md:140–158` 包含设计要求的 CPU、TensorRT 测量记录、版本、预算、复测方法和未测平台。本轮独立运行了真实 CPU 十档与取消、小规模受控并发，未重跑整组真实 CPU/GPU 冷热耗时、实战 P95 或 OpenCL。浏览器 125% 使用等效 CSS 视口，未改变系统缩放。
- 20 盘独立性能分位、300 盘授权真人校准、30 盘多轮稳定性和 8 人可用性试验属于设计中默认推荐前的后续验证。当前证据不能用于声明平台准确率或默认推荐。

## Final Assessment

**未通过。** 1 项阻断、3 项警告、1 项建议。先修复模型受限后仍继续调度的路径，补充报告次数、焦点与来源恢复检查，重建前端后再由全新独立上下文复验。

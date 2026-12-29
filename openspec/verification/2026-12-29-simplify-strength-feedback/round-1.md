# simplify-strength-feedback 独立验收 · 第 1 轮

2026-12-29，验收对象为当前工作树中的棋力报告前端、中英文说明与对应测试。以 `openspec/changes/simplify-strength-feedback/` 中的 proposal、design、game-review 变更规格和 tasks 为准。

## Summary

| 维度 | 结果 |
| --- | --- |
| 完整性 | 任务 1/1 完成。规格有 1 项 MODIFIED，已覆盖。无新增、删除或改名要求。 |
| 正确性 | 「原谱双方棋力报告」实现符合要求，5/5 个场景均有证据。两种语言、三种窗口、七类完成结果共 42 组通过。 |
| 一致性 | 符合设计与项目惯例。复用现有本地化词条，保留状态通知和逐方档序校验。 |

## 验收方法

- `openspec status --change simplify-strength-feedback --json` 确认采用 spec-driven，四项交付件齐全。`openspec instructions apply --change simplify-strength-feedback --json` 返回 1 项任务、已完成 1 项、剩余 0 项。`openspec validate --all --strict` 通过 22 项，失败 0 项。
- 将前端源文件、测试、构建配置及后端源码复制到单独的临时目录。复核报告组件、组合式函数、两份词典和两个相关测试文件，六份副本 SHA-256 均与工作树一致。Node 24.22.1 下用 npm 离线按锁文件安装，执行 `npm run build`，vue-tsc 和 Vite 8.4.6 构建通过。执行 `node --test --test-name-pattern "双方报告|双方估算|棋力报告" tests/hints.test.mjs`，3 项通过。
- 使用临时源码实例、临时棋谱及无头 Chromium 156.0.8078.4。先在本机临时端口 52690 运行交付的 `strength_report` 和 `clock_in_report`，用可控模型响应走真实 HTTP 与任务流程。另在临时端口 55765、52261 用独立脚本控制棋力快照，检查页面渲染、键盘、不同状态和双语文案。未连接 8900，未访问用户棋谱目录。浏览器未报告页面异常。

## 任务和规格证据

任务 1.1 的实现见 `frontend/src/features/review/StrengthDialog.vue:127-146`。状态容器保留 `role="status"`，完成分支只取 `strength.finished`。词条见 `frontend/src/locales/zh.ts:67`、`frontend/src/locales/en.ts:69`。报告、相关组合式函数和两份词典中没有额外的两方交集判断或比较词条。`frontend/src/features/review/useStrength.ts:14-48` 逐方检查档序、样本量与来源，仍拒绝反序、重复端点、覆盖全部档位及旧版快照。`frontend/tests/hints.test.mjs:682-734` 覆盖统计分母、快照和档序。双语说明见 `README.zh-CN.md:69-71`、`README.md:108-121`，均描述并列显示单档或区间。

| game-review 场景 | 实际观察及交付件证据 |
| --- | --- |
| 初次打开与安装引导 | 打开即有双方统计与「估算双方棋力」，未触发估算写请求。缺模型时可进引擎管理。独立受控快照另确认中英文单方入口和模型错误均能显示，没有误报完成。见 `frontend/tests/strength_browser.py:82-111,230-239` 和 `frontend/src/features/review/StrengthDialog.vue:29-37,138-160`。 |
| 两方区间重叠 | 黑 1K–1D、白 1D–3D 端点相接时，双方各有执色和结果。完成状态逐字等于「估算完成」或「Estimate complete」。单方仅 31 手时仍有原因和另一方结果。见 `frontend/tests/strength_browser.py:132-138,158-177`。 |
| 双语、窄窗与焦点 | 在 1366×768、390×844、320×700 检查键盘打开、展开方法、关闭及恢复焦点和原手数，页面与报告均无横向溢出，常规布局棋盘位置及尺寸不变。交付测试还验证进度期间焦点、正式局计时、失联核对、重新连接与回局不发对局写请求。见 `frontend/tests/strength_browser.py:91-114,159-177,245-294`。 |
| 区间内部重合与宽区间 | 复核黑 5K–1D 与白 1K–3D、黑 5K–1D 包含白 1K、黑 20K–15K 与白 7D–9D 分离、双方同为 1D。各组状态栏均只有完成提示。宽区间仍提示结合更多棋局，取样数与上下界说明可见。见 `frontend/src/features/review/StrengthDialog.vue:53-65`、`frontend/tests/strength_browser.py:192-215`。 |
| 查看方法与无区分度 | 黑方区分度不足时显示 32 手样本，白方保留 7D–9D 与上界。展开可见来源、预算、取样范围、8 个方向与 256 种组合及限制。推荐增量期间报告和估算状态稳定。见 `frontend/src/features/review/StrengthDialog.vue:161-200`、`frontend/tests/strength_browser.py:97-111,216-227`。 |

上述 42 组均对完成状态做精确文本断言，并另查报告全文无「重合」「重叠」「谁更强」或英文对应比较提示。两侧说明、统计、重下与看谱操作保留。单方入口和模型错误作为额外非完成状态检查，未计入 42 组。

## 问题与范围

| 等级 | 结果 |
| --- | --- |
| CRITICAL | 0 |
| WARNING | 0 |
| SUGGESTION | 0 |

本次约定的验收项均已执行。未使用真实 KataGo 模型，未做全量后端回归或其他浏览器内核测试。结果仅适用于本次前端变更。

## 结论

独立验收通过，可同步规格并归档。本轮仅出具报告。

# Proposal

## Why

棋手希望直接阅读黑白双方的棋力区间。报告完成时无需再说明区间重合或判断谁更强。

## What Changes

- 中英文报告统一显示现有完成状态，去掉双方比较提示。
- 保留双方结果、样本、统计和各自的说明。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `game-review` 简化双方棋力报告的完成提示。

## Impact

仅涉及报告前端、双语说明和回归测试，不改变计算、接口或缓存。

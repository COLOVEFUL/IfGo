# Proposal

## Why

M20 复盘、棋桌与对局控制器混合长寿命请求、业务状态和页面监听，测试需要搭建整个页面。

## What Changes

- 从复盘提取可独立构造的加载、游标、任务、推荐和接管逻辑。将对局命令、棋桌管理及推荐面板逻辑按职责拆分。
- 副作用通过回调或小接口注入。保持现有 Vue 及 Canvas 所有权，测试并发、过期、轮询和清理。

## Capabilities

### New Capabilities

### Modified Capabilities

## Impact

前端控制器、功能模块和测试。无协议或操作变化。

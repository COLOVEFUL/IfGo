# Proposal

## Why

M18 同名权重或搜索配置改变后，历史结果仍可能跳过重算。

## What Changes

- 引擎启动时记录实际权重、程序及配置的内容摘要，加入实际后端、版本和查询规则。生成一次后随实例冻结，避免每手读模型。
- 完整结果和中间文件共同校验。旧曲线可暂显，缺少可信来源不自动续算，不在不同条件下补评或续算推演。

## Capabilities

### New Capabilities

### Modified Capabilities

- `game-review` 整谱分析的持久来源

## Impact

复盘服务、引擎启动、练习和传输模型。SGF 与会话格式不变。

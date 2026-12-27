# Proposal

## Why

M19 复盘作业共用可变字典，业务代码直接依赖 HTTP 错误，修改引擎与会话时难以单测。

## What Changes

- 将引擎响应解析、选点、包选择与管理、会话保存和回合、传输模型按职责拆分。用有类型的复盘任务对象表达状态。
- 棋谱、作业与练习抛业务错误，HTTP 适配层统一映射。保持接口、棋规和会话写入顺序，增加边界测试。

## Capabilities

### New Capabilities

### Modified Capabilities

## Impact

后端包、依赖图与契约测试。现有规格不变。

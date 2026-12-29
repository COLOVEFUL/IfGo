# Proposal

## Why

单局统计难以判断近期可比对局的差异。棋手需要能追溯汇总中的每一盘。

## What Changes

- 在棋谱库主动挑选记录、确认执色，按同条件去重分组。
- 最近最多十局显示均损分布，样本足够时比较前后五局及首尾六十手，能返回原局并练习。

## Capabilities

### New Capabilities

### Modified Capabilities

- `review-strength` R13 个人近况与多谱比较

## Impact

涉及棋谱只读详情、棋谱库和复盘。采用会话内数据，保留棋力区间和单局统计原有含义。

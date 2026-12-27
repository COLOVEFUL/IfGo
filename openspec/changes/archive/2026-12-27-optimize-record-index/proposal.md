# Proposal

## Why

M24 五万谱重验耗时较长。批次更新时重复整理全库会增加前台负载。需要保留全量内容校验，并区分冷建、游标变化与未变重验的成本。

## What Changes

- 分阶段记录盘点、读取解析、排序和写入。对批量刷新和游标更新减少重复全量处理，保留版本复核。
- 以固定合成库验证首批可用、全库完成、分页顺序和前台响应，提供可复测对照。

## Capabilities

### New Capabilities

### Modified Capabilities

- `game-records` 大库增量排序与刷新

## Impact

棋谱索引、隔离测量工具和性能记录。保留 SGF 和独立游标。

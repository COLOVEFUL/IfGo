# Proposal

## Why

0.2.0 历史野狐快估区间宽，5K 到 1K 标签漏得多。需要独立验证集上的量化改进和清楚的局限说明。

## What Changes

- 快速估算和野狐历史样本校准

## Capabilities

### New Capabilities

### Modified Capabilities

- `review-strength` 快速估算和野狐历史样本校准

## Impact

仅升级野狐历史快估，保留 Human SL 与十四档评估边界。离线生成、盲测与在线推理分离。

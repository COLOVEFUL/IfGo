# Proposal

## Why

Windows 托管检查使用短目录名作为临时路径。发行测试以这个别名替换启动器已规范化的根目录，导致检查提前失败，无法覆盖中断修复与离线准备。

## What Changes

- 让发行测试与实际启动器使用一致的规范目录。
- 同时用普通临时路径和短路径执行测试，保留原有失败与重试断言。

## Capabilities

### New Capabilities

### Modified Capabilities

## Impact

只涉及 `tools/test_delivery.py`，沿用既有发行规格和产品行为。

# Proposal

## Why

M21 仅有单机 CPU 性能历史样本，无法比较不同后端等待与资源变化。首次编译、普通查询和反复退出需要分开测量，并能识别指定配置没有成功启动的情况。

## What Changes

- 建立隔离实测入口，分组测量 CPU、OpenCL 和 TensorRT 的启动、前缀搜索、峰值内存和显存。
- 重复切谱与开关，启停独立服务并核对进程、端口与资源趋势，输出匿名原始样本和失败信息。

## Capabilities

### New Capabilities

- `engine-benchmark` 引擎与服务的重复测量

### Modified Capabilities

## Impact

开发工具和本机测量记录。复用已安装的模型副本，禁止使用用户棋谱。

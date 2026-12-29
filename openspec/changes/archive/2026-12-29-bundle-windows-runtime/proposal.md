# Proposal

## Why

首次联网准备依赖和 uv 仍是新机器上使用程序的一道门槛。

## What Changes

- 在既有轻量发行方式外添加自包含 Windows x64 打包模式，包含独立 CPython、锁定运行依赖与许可。
- 解压后本地 CPU 首启、退出及备份、恢复不需要安装 Python、uv、Node 或联网准备。

## Capabilities

### New Capabilities

### Modified Capabilities

- `engine-packages` Windows 自包含离线目录包

## Impact

涉及发行工具、启动器、清单、说明、离线验收和本地候选包，保持源码版与轻量包可用。

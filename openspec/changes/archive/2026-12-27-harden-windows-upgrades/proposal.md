# Proposal

## Why

M22 准备依赖时中断、空间不足或更换版本，可能使安装误报就绪。以往只在两个同源构建间演练，对上一版实际安装包的恢复与回退缺少证据。

## What Changes

- 检查安装空间和准备完成标识，在失败和重试时保护现有程序与数据。增加前版实包升级、离线恢复与故障演练。
- 提供干净 Windows 普通用户的可复验流程与断网检查，分别记录隔离实测、故障注入及需要独立系统的外部发行证据。

## Capabilities

### New Capabilities

### Modified Capabilities

- `engine-packages` 发行准备与升级的失败恢复

## Impact

Windows 启动器、打包和演练。按独立目录准备，保留旧包。

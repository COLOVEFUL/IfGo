# Third-Party Notices

IfGo 自身代码以 MIT 许可发布（见仓库根 LICENSE）。以下为 IfGo 依赖或分发的
第三方组件及其许可证。IfGo's own code is MIT-licensed (see LICENSE).

## 分发的组件（打包进发行版 / 按需下载）

| 组件 | 用途 | 许可证 | 文本 |
|---|---|---|---|
| [KataGo v1.19.0](https://github.com/lightvector/KataGo/releases/tag/v1.19.0)（TensorRT / OpenCL / Eigen 官方发行 exe） | 围棋 AI 引擎，作为独立子进程调用（不链接其代码） | MIT | `KATAGO-ENGINE-LICENSE.txt` |
| [g170e-b10c128-s1141046784-d204142634](https://katagoarchive.org/g170/neuralnets/index.html) | CPU 轻量网络，支持 9、13、19 路 | [KataGo g170](https://katagotraining.org/network_license/) | [CC0](https://creativecommons.org/publicdomain/zero/1.0/) |
| [kata1-tf3-b11c768-s12802M-d6703M 与 kata1-b18c384nbt](https://katagotraining.org/networks/) | Transformer 和经典卷积网络权重 | [KataGo Neural Network License](https://katagotraining.org/network_license/) | `KATAGO-NETWORK-LICENSE.txt` |
| [NVIDIA TensorRT 10.16.1.11](https://pypi.nvidia.com/tensorrt-cu13-libs/) | 可选 Windows 运行库，按需下载，发行包不含 | NVIDIA | 下载包内的 `*.dist-info/LICENSE.txt` |
| [NVIDIA CUDA Runtime 13.2.86](https://pypi.org/project/nvidia-cuda-runtime/13.2.86/) | 可选 Windows 运行库，按需下载，发行包不含 | NVIDIA | 下载包内的 `*.dist-info/licenses/License.txt` |
| [b18c384nbt-humanv0](https://github.com/lightvector/KataGo/releases/tag/v1.15.0) 人类棋风网络 | 20K～9D 人类策略，按需下载约95MB | KataGo Neural Network License（MIT 式） | `KATAGO-NETWORK-LICENSE.txt` |
| [KaTrain](https://github.com/sanderland/katrain) Calibrated Rank 算法 | 旧版快速练习参考的候选数与关键着规则，保留原许可 | MIT | `KATRAIN-LICENSE.txt` |

引擎与模型不入 Git。源码开发使用 `backend/engines/`。发行包内含指定 CPU 资源，可选组件写入独立数据根。

## 前端运行时

Vue 3.5.48 用于复盘任务和关键手列表，随本地构建产物分发。打包时从锁定安装复制 MIT 许可至 `docs/licenses/VUE-LICENSE.txt`。

## Python 运行时依赖（backend，随 uv 安装）

| 组件 | 许可证 |
|---|---|
| FastAPI / Starlette | MIT |
| Pydantic | MIT |
| uvicorn | BSD-3-Clause |
| （完整传递依赖清单见 `backend/uv.lock`） | 多为 MIT/BSD/Apache 类宽松许可 |

## 前端构建工具链（仅构建期使用，不随发行版分发）

| 组件 | 许可证 |
|---|---|
| Vite | MIT |
| TypeScript | Apache-2.0 |

构建工具本身无需在用户机器上安装。

## 棋子音效

`frontend/src/sounds/stones.wav` 随前端离线分发。以下录音均以 [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) 发布，取自 Freesound 的公开 Ogg 试听文件，经剪辑、叠混、均衡、音量调整和淡出处理。

- billhails2 的 [GoStoneSounds.ogg](https://freesound.org/people/billhails2/sounds/588317/) 录下云子敲击两种木棋盘的声音。四种落子声都保留了这份录音的木盘共鸣。
- FOSSarts 的 [small stones dropped on wooden table 1](https://freesound.org/people/FOSSarts/sounds/740544/) 录下小石子落在木桌上的碰撞声，用于「轻碰」。
- taure 的 [Board Game Pieces.WAV](https://freesound.org/people/taure/sounds/555190/) 提供木制棋子接触和滑动的声音，用于「厚木」「清脆」「轻柔」「木响」和「轻扫」。
- KaleidacousticsAudio 的 [Marbles_Bouncing on wooden floor 1.wav](https://freesound.org/people/KaleidacousticsAudio/sounds/628994/) 提供玻璃珠撞击木面的声音，用于「厚木」和「珠落」。
- IENBA 的 [Chess Pieces Drop](https://freesound.org/people/IENBA/sounds/755250/) 用于「木响」。Solar01 的 [Glass Marbles Rolling on Wood.wav](https://freesound.org/people/Solar01/sounds/661650/) 用于「珠落」。

## 其他

- 字体使用操作系统自带字体栈（KaiTi / SimSun / Microsoft YaHei / Georgia 等），未分发字体文件

## 自包含 Windows 目录包 · Standalone Windows distribution

使用 uv 单独获取 python-build-standalone Windows x64 的 CPython 3.12.14。Python 的许可随运行时置于 `runtime/LICENSE.txt`。运行依赖按 `backend/uv.lock` 选择，发行清单列出实际安装版本，保留各 wheel 自带的许可文件、版权声明和元数据。构建工具 uv、Node、npm 与开发依赖不随包交付。

The standalone package includes CPython 3.12.14 for Windows x64 from python-build-standalone. See `runtime/LICENSE.txt` and each installed distribution's `runtime/packages/*.dist-info` directory for license texts and notices. The runtime inventory is recorded in `manifest.json`.

## Windows 桌面窗口

Windows x64 自包含版另附 [Microsoft.Web.WebView2 1.0.2903.40](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.2903.40) 的 WinForms、Core 及 x64 加载器。发行包附带 SDK 原文 `WebView2-LICENSE.txt` 和 `WebView2-NOTICE.txt`。WebView2 Runtime 与 .NET Framework 使用系统组件。

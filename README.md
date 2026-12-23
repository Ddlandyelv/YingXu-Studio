<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/readme/hero-dark.svg">
  <img src="assets/readme/hero-light.svg" alt="映序工坊，在 Windows 上按字幕剪视频。图中三段文字来自一次真实导出的成片字幕。" width="100%">
</picture>

# 映序工坊 · YingXu Studio

**在 Windows 上像改稿一样剪口播视频。** 导入一段视频和字幕，删掉重复的话，把最有力的一句挪到开头。导出时会得到一份 MP4 和一份与成片同步的 SRT，原始字幕仍然保留。

[快速开始](#快速开始) · [剪第一条视频](使用说明.md) · [构建与测试](docs/BUILD.md) · [发布前审查](docs/REVIEW.md) · [MIT 许可](LICENSE)

本项目基于 **[zinan92/park-studio](https://github.com/zinan92/park-studio/tree/4f4aa50b0d5985ac31396a20acf24bfd55d95b06)** 的公开源码独立开发，基线为上游 0.6.1。Windows 桌面窗口使用 **C#、WinForms 和 WebView2**，本地服务由 **Python、FastAPI 和 SQLite** 驱动，剪辑使用 **FFmpeg**。本仓库由社区独立维护，与上游分别发布。

## 一句话改完，两个时间轴都能用

下面是用本地测试片段打开的校对窗口。改完第一句后，可以分别导出供审稿的完整字幕和供后期继续剪辑的成片字幕。

<img src="assets/readme/subtitle-editor.png" width="100%" alt="手动校对窗口，共两句。第一句改成“显卡算力翻倍，速度呢？”，左侧仍显示原时间范围。">

| 你要做的事 | 在哪里操作 | 会得到什么 |
| --- | --- | --- |
| 把校对稿交给同事 | 剪辑台 → 手动校对 → 导出字幕 | 原片时间码，包含打算剪掉的句子，另存新文件 |
| 剪出短版，再交给其他软件 | 标记删句、前置开场、调整停顿 → 一键粗剪 | 独立目录中的 MP4 和 `成片字幕.srt`，关闭字幕烧录也会生成 |
| 从头再剪一个版本 | 修改画幅或剪辑选择，再次渲染 | 上次成片保留，界面提示当前改动尚未渲染 |

[查看这次校对导出的原片字幕](examples/原片校对.srt) · [对照成片字幕](examples/成片字幕.srt)

## 快速开始

公开仓库提供源码和 Windows 构建脚本。准备 Windows x64、.NET Framework 4.8、[WebView2 运行时](https://developer.microsoft.com/microsoft-edge/webview2/)、[uv](https://docs.astral.sh/uv/) 和 [FFmpeg、ffprobe](https://www.ffmpeg.org/download.html)。确保 `uv`、`ffmpeg`、`ffprobe` 可在 PowerShell 中运行。可用 Git 克隆，也可以下载 [源码 ZIP](https://github.com/Ddlandyelv/YingXu-Studio/archive/refs/heads/main.zip) 后解压。

```powershell
git clone https://github.com/Ddlandyelv/YingXu-Studio.git
cd YingXu-Studio
.\windows\build.ps1 -Verify
& '.\build\YingXu\映序工坊.exe'
```

首次构建会按需下载固定版本的依赖和 WebView2 SDK，执行 `-Verify` 时会用合成片段完成一次真实剪辑。只需保留整个 `build\YingXu` 目录即可运行。准备好本地依赖时可使用[离线构建参数](docs/BUILD.md#使用本地依赖)。

第一次启动选 **仅本地创作，直接导入**，再选视频和同名 SRT。此流程无需平台账号或 AI 密钥。想从音频生成字幕，可按[模型说明](docs/BUILD.md#追加离线转写)配置本地 Whisper。首次获取模型可能需要网络，识别结果请自行校对。

> [!NOTE]
> 公开版有 8 条内置创作示例。语音模型、上游第三方案例、参考视频、个人工作区和已编译的运行时均未放入 Git 仓库。你可以在素材库中指定自己的资料目录。

## 从 Park Studio 到 Windows

移植时用 [REA](https://github.com/morluto/rea) 7.2.0 分析了上游静态目录中的 10 个 JavaScript 文件，再对照公开 Python 源码梳理桌面接口和工作流。Windows 入口与运行时包装在本分支实现，未反编译 macOS 安装包。

| 层次 | 在 Windows 上的做法 | 代码入口 |
| --- | --- | --- |
| 桌面 | WinForms 承载 WebView2，接入原生文件选择器、窗口缩放和单实例控制 | [Studio.cs](windows/Studio.cs) |
| 本地服务 | 嵌入 CPython 3.12，FastAPI 监听本机地址，窗口用临时会话连接，退出时关闭服务 | [desktop.py](src/yingxu_studio/desktop.py) |
| 媒体 | FFmpeg、ffprobe 处理音视频与字幕，Pillow 生成三种比例封面，faster-whisper 可选转写 | [cutter.py](src/yingxu_studio/cutter.py) · [videocut.py](src/yingxu_studio/videocut.py) |
| 工程 | SQLite 管理剪辑状态和发布单，独立输出目录保留各次导出，重启可接续编辑 | [项目管理](src/yingxu_studio/projects.py) · [工作流](src/yingxu_studio/workflow.py) |
| 界面与扩展 | HTML、CSS、JavaScript 组织六个工作台，通过 MCP 暴露选题、制作和状态查询等工具 | [前端](src/yingxu_studio/static) · [MCP](src/yingxu_studio/mcp_server.py) |

## 开源前还改了什么

- **防止误交原片。** 自动制作会实际执行剪辑，并检查输出。制作失败时保留待处理状态。外部动效任务只接收本次指定的成片。
- **避免覆盖。** 同名工程分开落盘。转写期间换片，或在旧校对窗口提交时，程序会检查工程版本。
- **明确发布范围。** 批量辅助填表必须明确选中平台。空选不会扩展到所有平台。外部账号操作前请核对平台、文案、视频和封面。
- **保护本机数据。** 后台巡检默认关闭。可识别的便携默认目录会随工作区迁移，配置损坏时暂停写入并显示恢复提示。

<details>
<summary>中控、选题、剪辑、发布、复盘和运营还能做什么</summary>

选题池可整理对标账号、知识库、稿件与提词内容。发布台可以生成 3:4、4:3、16:9 封面并管理各平台文案。复盘与运营页提供作品指标、评论、咨询和客户记录。当前保留 12 个平台的配置入口，各家可用能力取决于平台、账号和本机工具。

外部 AI、Editroom、平台登录及浏览器辅助填表需要另行配置。部分操作会上传内容或产生服务费用。公开版验收未在真实平台发布，详见[验收范围](docs/REVIEW.md)。

</details>

## 参与开发

先看[构建与测试](docs/BUILD.md)和[发布前审查](docs/REVIEW.md)。欢迎提交带复现步骤的 Issue，或附回归测试的 PR。请使用合成或已获授权的样本，提交前移除密钥、登录状态、私有路径和客户素材。

## 来源与许可

保留 [Park Studio 原始 MIT 许可](LICENSE)和原作者声明 © 2026 Park (zinan92)。本仓库的代码修改也采用 MIT 许可。第三方组件、模型和素材各自适用其许可，详见[第三方说明](第三方说明.md)。

README 视觉采用 [beauty-readme-skill](https://github.com/byteee-com/beauty-readme-skill) 的设计流程。[封面设计与实测依据](assets/readme/DESIGN.md)

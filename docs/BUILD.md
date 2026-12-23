# 从源码构建 Windows 便携版

在仓库根目录打开 Windows PowerShell 5.1 或 PowerShell 7。准备 64 位 Windows、.NET Framework 4.8、[WebView2 运行时](https://developer.microsoft.com/microsoft-edge/webview2/)、[uv](https://docs.astral.sh/uv/) 和可独立运行的 Windows x64 FFmpeg、ffprobe。FFmpeg 需要支持 libx264、AAC、libass 和 loudnorm。建议使用完整的静态构建，动态链接的 FFmpeg 可能需要额外 DLL。

## 首次构建

```powershell
.\windows\build.ps1 -Verify
```

脚本会生成 `build\YingXu\映序工坊.exe`。请保留整个程序目录，运行时依赖旁边的 `Runtime`、`App`、`Tools` 和 `WebView`。可直接运行下列命令。

```powershell
& '.\build\YingXu\映序工坊.exe'
```

- 默认包含 `portable.flag`。正常启动后，工程、配置和临时文件存放在程序目录旁边的 `Workspace`。构建过程不会读取已有工作区。
- 首次构建优先使用 uv 管理的 CPython 3.12.13 x64。没有可用版本时，脚本安装到 `build\python`，不写 Windows 注册表，不向系统 PATH 添加 Python。
- Python 运行依赖来自 [锁定文件](../windows/requirements-lock.txt)。构建器检查安装目录里的发行包名称和版本。请使用专用依赖目录，避免混入开发工具、个人文件或本机虚拟环境。
- 首次构建会按需联网取回依赖和 [WebView2 SDK 1.0.3856.49](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3856.49)。下载后的 SDK 压缩包 SHA-256 应为 `BC0F76EB911B569838DC4AA8F8D325269B966BEDB592863D26211AEF3A099F1A`。手动指定已解压 SDK 时检查版本与必需文件。
- 窗口使用 .NET Framework 的 C# 编译器和仓库中的 `windows\Studio.ico`。构建不要求安装 Visual Studio、Node.js 或额外的绘图工具。
- 默认包含 3 条图片示例、3 条动效示例和 2 条视频模板。参考视频、上游资料目录和语音模型均不在默认构建中。

## 使用本地依赖

已有 uv 管理的 CPython 3.12.13 x64 时，以下命令可使用本地文件完成构建和验收。请按实际位置替换示例路径。安装目录必须为空或尚未创建。

```powershell
.\windows\build.ps1 -OutDir '.\build\本地测试' -Packages 'D:\构建缓存\packages' -Sdk 'D:\构建缓存\webviewsdk' -Tools 'D:\工具\FFmpeg\bin' -Verify
```

| 参数 | 作用 |
| --- | --- |
| `-OutDir` | 指定输出目录。未指定时使用仓库下的 `build\YingXu`。 |
| `-Packages` | 指定用 uv 的 `--target` 安装好的运行依赖目录，目录根部应能看到各包的 `.dist-info`。 |
| `-Sdk` | 指定解压的 WebView2 SDK 根目录，包含 `Microsoft.Web.WebView2.nuspec`、`lib` 和 `runtimes`。 |
| `-Tools` | 指定同时包含 `ffmpeg.exe` 和 `ffprobe.exe` 的目录。省略时从 PATH 查找。 |
| `-Model` | 把指定的 Whisper Base 模型加入构建。 |
| `-Quick` | 更新已有公开版中的 Python、前端、说明和 C# 窗口。保留其运行时和既有模型。 |
| `-Verify` | 用已打包的解释器和工具运行本地集成验收。 |
| `-Voice` | 供验收使用的中文 WAV，配合 `-Verify` 使用。 |
| `-Reference` | 供验收显式挂载的外部参考库，配合 `-Verify` 使用。不会复制到输出目录。 |

仅修改程序逻辑或界面后，先关闭窗口，再运行增量构建。

```powershell
.\windows\build.ps1 -Quick -Verify
```

增量复制不会删除旧文件。删除过源码文件、更新过依赖或需要去掉已附加的语音模型时，请指定新的空目录完整构建。若缓存目录缺少依赖或混有其他版本，使用 `-Packages` 提供重新生成的干净目录。

## 独立验收

```powershell
$run = '.\build\YingXu\Runtime\python.exe'
& $run -I -B -X utf8 .\windows\verify.py .\build\YingXu
```

验收脚本会在构建目录旁创建独立的 `验收 空间-*` 目录，保留运行日志、测试数据库、合成视频、字幕、MP4 和三种比例的封面。可用 `--work-dir` 指定其他可写位置。脚本会设置隔离的用户、数据、工程与临时目录，关闭后台巡检和模型联网下载，使用本机回环地址，不执行真实投稿。

未提供语音样本时，脚本自动生成测试音轨。默认检查空数据库、会话隔离、八条示例、MCP、同名 SRT 导入、手动校对、冲突拒绝、字幕另存、镜头表、带音轨的粗剪成片、三种封面、分段读取与重启持久化。脚本会列出未验证的项目。它不操作桌面窗口，窗口显示和文件选择器需要另行检查。

### 追加离线转写

请准备约 10 秒的中文口播 WAV。测试内容可朗读“今天我们来测试视频剪辑，为什么显卡的算力翻倍，生成视频的速度却没有翻倍”。使用 [Whisper Base 多语种转换版](https://huggingface.co/Systran/faster-whisper-base/tree/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66)，目录中应有 `model.bin`、`config.json`、`tokenizer.json` 和 `vocabulary.txt`。构建和验收都会核对权重文件 SHA-256。

```powershell
& $run -I -B -X utf8 .\windows\verify.py .\build\YingXu 'D:\测试\口播.wav' --model 'D:\模型\whisper-base'
```

`verify.py --model` 只在这次验收中使用模型。如需将模型放入自己的程序目录，可使用 `build.ps1 -Model`。已带模型时，验收只需额外指定 WAV。模型和样本未同时就绪时，验收走 SRT 剪辑并明确提示未检查语音识别。自动检查只验证转写存在及部分关键词，术语、数字和时间轴仍需人工核对。

### 追加外部参考库

可选完整库验收使用固定的对照数据，要求 `catalog` 和 `static` 两个子目录，共 2,656 条记录、438 个 MP4 文件。该选项只适合拥有相应资料且可用于本地验证的开发者。不同规模的自有库请在应用中另行配置和核对。

```powershell
& $run -I -B -X utf8 .\windows\verify.py .\build\YingXu --reference 'D:\测试\Reference'
```

脚本先验收八条默认示例，再把外部目录写入本次隔离配置，检查分项数量、预览地址、示例图片和视频分段读取。可与 `--model` 及口播 WAV 同时使用。

## 源码回归

在完成默认构建后，可复用其依赖。测试包独立安装，不应混入 `build\packages`。

```powershell
$py = (Resolve-Path '.\build\YingXu\Runtime\python.exe').Path
uv pip install --python $py --target '.\build\dev' pytest==9.2.0
& $py -B -X utf8 -c "import sys, pathlib; sys.path[:0] = [str(pathlib.Path(p).resolve()) for p in ('src', 'build/dev')]; import pytest; raise SystemExit(pytest.main(['-q', '-p', 'no:cacheprovider']))"
```

默认跳过两项依赖完整外部参考库的对照测试。需要验证全部 438 个预览文件可解析时，在运行测试前将 `$env:YINGXU_TEST_REFERENCE` 设置为完整参考库根目录。指定缺失或不完整的目录将导致测试失败。

## 分发前检查

仅打包程序输出目录。请排除 `Workspace`、验收目录、配置与备份、浏览器资料和任何私有素材。构建不会为程序签名。请保留 [原始许可](../LICENSE)，并按 [第三方说明](../第三方说明.md) 核对 FFmpeg、运行库及自行加入的模型与资料的分发条件。

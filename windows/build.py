"""用独立的 CPython、锁定依赖和 WebView2 SDK 生成 Windows x64 便携目录。"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = ROOT / "windows"
SOURCE = ROOT / "src/yingxu_studio"
SDK_VERSION = "1.0.3856.49"
MODEL_SHA256 = "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9"
MODEL_FILES = ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")
WEB_LIBS = ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll")
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".pytest_cache")


def require_file(path: Path) -> Path:
    if not path.is_file():
        raise FileNotFoundError(f"缺少构建文件 {path}")
    return path


def verify_dependencies(packages: Path) -> None:
    def norm(name):
        return re.sub(r"[-_.]+", "-", name).lower()

    lock = (WINDOWS / "requirements-lock.txt").read_text("utf-8-sig").splitlines()
    required = {norm(key): value for line in lock if line and not line.startswith("#")
                for key, value in [line.strip().split("==", 1)]}
    installed = {norm(d.metadata["Name"]): d.version
                 for d in importlib.metadata.distributions(path=[str(packages)])}
    changes = sorted(name for name in installed.keys() | required.keys()
                     if required.get(name) != installed.get(name))
    if changes:
        raise ValueError("本地依赖不符合 requirements-lock.txt，请重新安装到空目录。差异为 " + "、".join(changes))


def check_tools(folder: Path | None) -> dict[str, Path]:
    tools = {}
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        location = str(folder / name) if folder else shutil.which(name)
        if not location:
            raise FileNotFoundError(f"请将 {name} 添加到 PATH，或通过 --tools 指定其目录。")
        exe = require_file(Path(location).resolve())
        version = subprocess.check_output([str(exe), "-version"], timeout=20)
        print(version.splitlines()[0].decode("utf-8", "replace"), flush=True)
        tools[name] = exe
    return tools


def check_sdk(sdk: Path) -> None:
    spec = ElementTree.parse(require_file(sdk / "Microsoft.Web.WebView2.nuspec"))
    if spec.findtext(".//{*}version") != SDK_VERSION:
        raise ValueError(f"请使用 Microsoft.Web.WebView2 SDK {SDK_VERSION}。")
    for name in WEB_LIBS:
        require_file(sdk / "lib/net462" / name)
    for name in ("LICENSE.txt", "NOTICE.txt", "runtimes/win-x64/native/WebView2Loader.dll"):
        require_file(sdk / name)


def check_model(model: Path) -> None:
    for name in MODEL_FILES:
        require_file(model / name)
    with (model / "model.bin").open("rb") as src:
        if hashlib.file_digest(src, "sha256").hexdigest() != MODEL_SHA256:
            raise ValueError("Whisper Base 权重校验失败，请核对模型版本。")


def copy_runtime(target: Path, packages: Path, sdk: Path, tools: dict[str, Path]) -> None:
    runtime = target / "Runtime"
    runtime.mkdir()
    home = Path(sys.base_prefix)
    for name in ("python.exe", "python312.dll", "python3.dll", "vcruntime140.dll",
                 "vcruntime140_1.dll", "LICENSE.txt"):
        shutil.copy2(require_file(home / name), runtime / name)
    shutil.copytree(home / "DLLs", runtime / "DLLs", ignore=IGNORE)
    shutil.copytree(home / "Lib", runtime / "Lib", ignore=shutil.ignore_patterns(
        "site-packages", "__pycache__", "*.pyc", "test", "tests", "idlelib", "tkinter", "ensurepip"))
    shutil.copytree(packages, runtime / "Lib/site-packages", ignore=shutil.ignore_patterns(
        "__pycache__", "*.pyc", "bin", "Scripts", "*.exe.config"))
    (runtime / "python312._pth").write_text(".\nLib\nDLLs\nLib/site-packages\n../App\nimport site\n", "ascii")
    (target / "Tools").mkdir()
    for name, exe in tools.items():
        shutil.copy2(exe, target / "Tools" / name)
        for extra in ("LICENSE", "README.txt"):
            for folder in (exe.parent, exe.parent.parent):
                if (folder / extra).is_file():
                    shutil.copy2(folder / extra, target / "Tools" / extra)
                    break
    (target / "WebView").mkdir()
    for name in WEB_LIBS:
        shutil.copy2(sdk / "lib/net462" / name, target / "WebView" / name)
    for name in ("LICENSE.txt", "NOTICE.txt"):
        shutil.copy2(sdk / name, target / "WebView" / name)
    shutil.copy2(sdk / "runtimes/win-x64/native/WebView2Loader.dll", target / "WebView2Loader.dll")
    (target / "映序工坊.exe.config").write_text("""<?xml version="1.0" encoding="utf-8"?>
<configuration><startup><supportedRuntime version="v4.0" sku=".NETFramework,Version=v4.8"/></startup>
<runtime><assemblyBinding xmlns="urn:schemas-microsoft-com:asm.v1"><probing privatePath="WebView"/></assemblyBinding></runtime>
</configuration>""", encoding="utf-8")


def copy_program(target: Path, compiler: Path) -> None:
    # 公开构建只带程序内的八条示例。外部资料库由使用者运行时手动选择。
    dst = target / "App/yingxu_studio"
    shutil.copytree(SOURCE, dst, dirs_exist_ok=True, ignore=shutil.ignore_patterns(
        "bundled_catalog", "__pycache__", "*.pyc", "*.pyo", "native", "park-avatar.webp", "previews",
        ".pytest_cache", ".env", "config.yaml", "config.yaml.bak", "studio.db*"))
    shutil.copytree(WINDOWS / "licenses", target / "Licenses", dirs_exist_ok=True)
    shutil.copy2(WINDOWS / "requirements-lock.txt", target / "Licenses/python-packages.txt")
    for name in ("LICENSE", "使用说明.md", "第三方说明.md", "NOTICE", "NOTICE.md"):
        if (ROOT / name).is_file():
            shutil.copy2(ROOT / name, target / name)
    subprocess.run([str(compiler), "/nologo", "/codepage:65001", "/target:winexe", "/optimize+",
                    "/platform:x64", "/win32icon:" + str(WINDOWS / "Studio.ico"),
                    "/out:" + str(target / "映序工坊.exe"),
                    *["/reference:" + str(target / "WebView" / name) for name in WEB_LIBS],
                    str(WINDOWS / "Studio.cs")], check=True)
    (target / "portable.flag").touch(exist_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--packages", type=Path, help="已按锁文件安装到独立目录的依赖")
    parser.add_argument("--sdk", type=Path, help="已解压的固定版本 WebView2 SDK")
    parser.add_argument("--tools", type=Path, help="包含 ffmpeg.exe、ffprobe.exe 的目录")
    parser.add_argument("--model", type=Path, help="可选的本地 Whisper Base 权重目录")
    parser.add_argument("--quick", action="store_true", help="仅更新已有构建的程序和桌面窗口")
    args = parser.parse_args()
    if sys.version_info[:3] != (3, 12, 13) or os.name != "nt" or sys.maxsize < 2**32:
        parser.error("请使用 Windows x64 的 CPython 3.12.13。")
    target = args.out.resolve()
    compiler = require_file(Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe")
    require_file(WINDOWS / "Studio.ico")
    require_file(WINDOWS / "Studio.cs")
    for source in (SOURCE, Path(sys.base_prefix), args.packages, args.sdk, args.model):
        if source and target.is_relative_to(source.resolve()):
            parser.error(f"输出目录不能位于构建输入目录中。请另选空目录，避开 {source}。")
    if args.quick:
        for name in ("Runtime/python.exe", "WebView2Loader.dll", "App/yingxu_studio/__init__.py"):
            require_file(target / name)
        if (target / "Reference").exists() or (target / "App/yingxu_studio/bundled_catalog").exists():
            parser.error("增量目标含旧资料库，请改用一个空目录完整构建公开版。")
        check_tools(target / "Tools")
    else:
        if not args.packages or not args.sdk:
            parser.error("完整构建需要 --packages 和 --sdk。")
        if target.exists() and (not target.is_dir() or any(target.iterdir())):
            parser.error("完整构建请指定空目录，已存在的目录可用 --quick 更新。")
        verify_dependencies(args.packages)
        check_sdk(args.sdk)
        tools = check_tools(args.tools)
    if args.model:
        check_model(args.model)
    target.mkdir(exist_ok=True, parents=True)
    if not args.quick:
        copy_runtime(target, args.packages, args.sdk, tools)
    if args.model:
        dest = target / "Models/whisper-base"
        dest.mkdir(parents=True, exist_ok=True)
        for name in (*MODEL_FILES, "README.md"):
            if (args.model / name).is_file() and (args.model / name).resolve() != (dest / name).resolve():
                shutil.copy2(args.model / name, dest / name)
    copy_program(target, compiler)
    print("已生成", target / "映序工坊.exe")


if __name__ == "__main__":
    main()

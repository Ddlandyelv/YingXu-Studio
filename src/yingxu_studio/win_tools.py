"""Windows 工具定位和参数传递。固定使用本程序的 Python 运行时。"""
from __future__ import annotations

import importlib.util
import os
import re
import shutil
import sys
from pathlib import Path


def _paths() -> list[str]:
    raw = os.getenv("PATH", "").split(os.pathsep)
    if os.name == "nt":
        exe_dir = Path(sys.executable).parent
        appdata = os.getenv("APPDATA")
        localdata = os.getenv("LOCALAPPDATA")
        raw += [str(exe_dir), str(exe_dir / "Scripts"), str(Path.home() / ".local/bin")]
        if appdata:
            raw.append(str(Path(appdata) / "npm"))
        if localdata:
            raw.append(str(Path(localdata) / "Microsoft/WinGet/Links"))
        # 不从当前工程或相对路径解析工具，避免误执行导入目录中的同名程序。
        return list(dict.fromkeys(s.strip('"') for s in raw if os.path.isabs(s.strip('"'))))
    return list(dict.fromkeys(s for s in raw + [str(Path.home() / ".local/bin"),
                              "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"] if s))


def child_env() -> dict[str, str]:
    return {**os.environ, "PATH": os.pathsep.join(_paths()), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def python_argv() -> list[str]:
    """pythonw.exe 不提供常规标准流，子任务使用同一目录的 python.exe。"""
    if getattr(sys, "frozen", False) or not sys.executable:
        return []
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        exe = exe.with_name("python.exe")
    return [str(exe)] if exe.is_file() else []


def has_python_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def find_tool(name: str) -> str:
    if not name or Path(name).name != name:
        return ""
    paths = _paths()
    if os.name != "nt":
        return shutil.which(name, path=os.pathsep.join(paths)) or ""
    ext = Path(name).suffix.lower()
    suffixes = ("",) if ext else (".exe", ".com", ".cmd", ".bat")
    for folder in paths:
        for suffix in suffixes:
            candidate = Path(folder) / (name + suffix)
            if candidate.is_file():
                return str(candidate)
    return ""


# 只解析 npm 生成的 Node 入口。命令文本、路径、中文提示词从不拼入批处理脚本。
_NPM_SCRIPT = re.compile(r'"(?:%dp0%|%~dp0)[\\/]*(?P<entry>[^"%\r\n]+\.[cm]?js)"\s+%\*', re.I)


def command_argv(argv: list[str]) -> list[str]:
    if not argv or os.name != "nt" or Path(argv[0]).suffix.lower() not in (".cmd", ".bat"):
        return argv
    shim = Path(argv[0])
    with shim.open("r", encoding="utf-8", errors="replace") as f:
        match = _NPM_SCRIPT.search(f.read(32768))
    if match:
        script = (shim.parent / match["entry"]).resolve()
        node = shim.with_name("node.exe")
        binary = str(node) if node.is_file() else find_tool("node")
        if binary and script.is_file():
            return [binary, str(script), *argv[1:]]
    raise RuntimeError(f"无法直接调用 {shim.name}，请安装原生可执行文件或标准 npm 版本并确认已安装 Node.js。")

"""macOS launchd 后台守护进程生成与状态检测（开机自启 + 崩溃自动拉起）。"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as _xml_esc

from . import config

LABEL = "com.yingxu.studio.server"


def plist_path() -> Path:
    return Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def render_plist(port: int = 8792) -> str:
    py = sys.executable or shutil.which("python3") or "/usr/local/bin/python3"
    src_dir = str(Path(__file__).resolve().parent.parent)
    log_dir = config.data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    home = str(Path.home())
    default_path = f"{home}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    cur_path = os.environ.get("PATH", "")
    merged_parts = list(dict.fromkeys([p for p in (cur_path.split(":") + default_path.split(":")) if p]))
    env_vars: dict[str, str] = {
        "PYTHONPATH": src_dir,
        "PATH": ":".join(merged_parts),
    }
    # 继承本机已配置的 API Key / 代理环境变量，保证 launchd 后台与终端能力完全一致
    for k in ("GOOGLE_API_KEY", "GEMINI_API_KEY", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        v = os.environ.get(k, "").strip()
        if v:
            env_vars[k] = v
    env_xml = "\n".join(
        f"    <key>{_xml_esc(k)}</key>\n    <string>{_xml_esc(v)}</string>"
        for k, v in env_vars.items()
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>{LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{_xml_esc(py)}</string>
    <string>-m</string>
    <string>yingxu_studio.server</string>
    <string>serve</string>
    <string>--host</string>
    <string>127.0.0.1</string>
    <string>--port</string>
    <string>{port}</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
{env_xml}
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>{_xml_esc(str(log_dir / "server.out.log"))}</string>
  <key>StandardErrorPath</key>
  <string>{_xml_esc(str(log_dir / "server.err.log"))}</string>
</dict>
</plist>
"""


def daemon_status() -> dict[str, Any]:
    if os.name == "nt":
        return {"os": "Windows", "label": "映序工坊", "plistPath": "", "installed": False,
                "loaded": False, "supported": False, "mode": "desktop"}
    path = plist_path()
    installed = path.is_file()
    loaded = False
    if platform.system() == "Darwin" and installed:
        try:
            r = subprocess.run(["launchctl", "list", LABEL], capture_output=True, text=True, timeout=2, check=False)
            loaded = r.returncode == 0
        except Exception:
            loaded = False
    return {
        "os": platform.system(),
        "label": LABEL,
        "plistPath": str(path),
        "installed": installed,
        "loaded": loaded,
    }


def install_launchd(port: int = 8792, *, load: bool = False) -> dict[str, Any]:
    if platform.system() != "Darwin":
        raise RuntimeError("当前系统不是 macOS，无法生成 launchd 配置")
    path = plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_plist(port=port), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    if load:
        subprocess.run(["launchctl", "unload", str(path)], capture_output=True, check=False)
        subprocess.run(["launchctl", "load", "-w", str(path)], capture_output=True, check=False)
    return daemon_status()

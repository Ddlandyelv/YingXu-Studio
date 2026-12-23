"""Windows 原生窗口使用的专属本机服务。标准输入关闭时随窗口退出。"""
from __future__ import annotations

import asyncio
import hmac
import json
import os
import secrets
import socket
import subprocess
import sys
from pathlib import Path

import uvicorn
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import config


class LocalSession:
    def __init__(self, app, port, key):
        self.app = app
        self.host = f"127.0.0.1:{port}"
        self.key = key

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        origin = request.headers.get("origin")
        key = request.headers.get("x-yingxu-session", "")
        if (request.headers.get("host") != self.host or
                origin not in (None, "http://" + self.host) or
                not hmac.compare_digest(key.encode(), self.key.encode())):
            return await JSONResponse({"detail": "请从映序工坊桌面窗口打开。"}, 403)(scope, receive, send)

        async def reply(message):
            if message["type"] == "http.response.start":
                message["headers"] = list(message["headers"]) + [
                    (b"x-frame-options", b"DENY"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"content-security-policy", b"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; media-src 'self' blob: data: https:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"),
                ]
            await send(message)
        await self.app(scope, receive, reply)


def prepare_windows():
    os.environ.update(YINGXU_DESKTOP="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if stream:
            stream.reconfigure(encoding="utf-8", errors="replace")
    base = Path(sys.executable).resolve().parent.parent
    model = base / "Models" / "whisper-base"
    if (model / "model.bin").exists():
        os.environ.setdefault("YINGXU_WHISPER_MODEL", str(model))
    tools = base / "Tools"
    if tools.is_dir():
        os.environ["PATH"] = os.pathsep.join([str(tools), os.environ["PATH"]])
    if os.name == "nt":
        class QuietChild(subprocess.Popen):
            def __init__(self, *args, **kwargs):
                if not kwargs.get("creationflags", 0) & (subprocess.CREATE_NEW_CONSOLE | subprocess.DETACHED_PROCESS):
                    kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
                if (kwargs.get("text") or kwargs.get("universal_newlines")) and not kwargs.get("encoding"):
                    kwargs.update(encoding="utf-8", errors="replace")
                super().__init__(*args, **kwargs)
        subprocess.Popen = QuietChild


async def run():
    from .app import create_app
    session = config.data_dir() / "desktop-session.json"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind(("127.0.0.1", 18792))
        except OSError:
            listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        key = secrets.token_hex(32)
        app = LocalSession(create_app(), port, key)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False,
                               proxy_headers=False, timeout_graceful_shutdown=2, ws="none"))
        # 通过管道状态感知父窗口退出。Windows 阻塞读标准输入会影响本机扩展在子线程中加载。
        import ctypes
        import msvcrt
        from ctypes import wintypes
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(sys.stdin.fileno()))
        peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
        peek.argtypes = (wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                         wintypes.LPDWORD, wintypes.LPDWORD, wintypes.LPDWORD)
        peek.restype = wintypes.BOOL

        async def lifetime():
            available = wintypes.DWORD()
            while not server.should_exit:
                if not peek(handle, None, 0, None, ctypes.byref(available), None) or available.value:
                    from .events import BUS
                    BUS.publish("_desktop_exit")
                    server.should_exit = True
                    return
                await asyncio.sleep(0.25)
        monitor = asyncio.create_task(lifetime())
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            while not server.started and not task.done():
                await asyncio.sleep(0.03)
            if server.started:
                tmp = session.with_suffix(".tmp")
                tmp.write_text(json.dumps(dict(port=port, key=key)), encoding="utf-8")
                tmp.replace(session)
                print(f"READY {port} {key}", flush=True)
            await task
        finally:
            monitor.cancel()
            if session.exists() and key in session.read_text("utf-8"):
                session.unlink(missing_ok=True)


def main() -> None:
    prepare_windows()
    # 3.11 的 asyncio.run 尚不接受 loop_factory，Runner 在 3.11 和 3.12 上均可用。
    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(run())


if __name__ == "__main__":
    main()

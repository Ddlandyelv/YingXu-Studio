"""Windows 后端的离线回归测试。所有文件均使用测试临时目录。"""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from yingxu_studio import ai, benchmarks, cdp, cutter, deps, proactive, win_tools

pytestmark = pytest.mark.skipif(os.name != "nt", reason="只适用于 Windows")


def test_tools_find_flags_and_skip_cwd(tmp_path: Path, monkeypatch) -> None:
    folder = tmp_path / "带 空格的工具"
    folder.mkdir()
    monkeypatch.chdir(tmp_path)
    (tmp_path / "my-test-app.exe").touch()
    monkeypatch.setenv("PATH", ".;" + str(folder))
    assert not win_tools.find_tool("my-test-app")
    tool = folder / "my-test-app.exe"
    tool.touch()
    assert win_tools.find_tool("my-test-app") == str(tool)
    assert win_tools.child_env()["PATH"].split(";")[0] == str(folder)
    assert win_tools.child_env()["PYTHONUTF8"] == "1"


def test_npm_shim_literal_prompt_no_shell(tmp_path: Path) -> None:
    shim = tmp_path / "测试 工具.cmd"
    source = tmp_path / "node_modules/echo-test/main.js"
    source.parent.mkdir(parents=True)
    source.write_text("process.stdout.write(process.argv[2])", encoding="utf-8")
    shim.write_text(r'"%_prog%" "%dp0%\node_modules\echo-test\main.js" %*', encoding="ascii")
    node = win_tools.find_tool("node")
    if not node:
        pytest.skip("未安装 Node.js")
    prompt = '中文 "提示词" %PATH% & | < > !\n多行'
    argv = win_tools.command_argv([str(shim), prompt])
    assert argv == [node, str(source), prompt]
    result = subprocess.run(argv, capture_output=True, encoding="utf-8", timeout=10, check=True)
    assert result.stdout == prompt
    shim.write_text("@echo %*", encoding="ascii")
    with pytest.raises(RuntimeError, match="无法直接调用"):
        win_tools.command_argv([str(shim), prompt])


def test_browser_detect_x86_and_user_install(tmp_path: Path, monkeypatch) -> None:
    for key in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA"):
        monkeypatch.setenv(key, str(tmp_path / key))
    monkeypatch.setattr(win_tools, "find_tool", lambda name: "")
    edge = tmp_path / "ProgramFiles(x86)/Microsoft/Edge/Application/msedge.exe"
    edge.parent.mkdir(parents=True)
    edge.touch()
    assert cdp.find_chrome_binary() == deps._detect_chrome() == str(edge)
    chrome = tmp_path / "LOCALAPPDATA/Google/Chrome/Application/chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.touch()
    assert deps._detect_chrome() == str(chrome)


def test_windows_notice_respects_quiet_and_never_interpolates(monkeypatch) -> None:
    dt = datetime(2024, 2, 1, 13, 5)
    captured = []
    monkeypatch.setattr(subprocess, "run", lambda args, **kwargs: captured.append((args, kwargs)))
    cfg = {"proactiveNotifyMac": True, "feishuEnabled": False}
    assert not proactive.send_notifications("标题", "正文", cfg, now=dt.replace(hour=22))["windowsSent"]
    assert not proactive.send_notifications("标题", "正文", {**cfg, "proactiveNotifyMac": False}, now=dt)["windowsSent"]
    assert not captured
    body = "中文 '\" $env:USERPROFILE <tag> &"
    assert proactive.send_notifications("提醒", body, cfg, now=dt)["windowsSent"]
    cmd, kwargs = captured[0]
    assert "USERPROFILE" not in cmd[-1]
    assert json.loads(kwargs["input"])["body"] == body
    assert not kwargs.get("shell")


def test_pythonw_uses_console_interpreter(tmp_path: Path, monkeypatch) -> None:
    py = tmp_path / "python.exe"
    py.touch()
    monkeypatch.setattr(win_tools.sys, "executable", str(tmp_path / "pythonw.exe"))
    monkeypatch.setattr(deps, "_can_import", lambda name: name == "yt_dlp")
    assert deps.ytdlp_argv() == [str(py), "-m", "yt_dlp"]


def test_transcript_reads_segments(monkeypatch) -> None:
    def fake_run(argv, **kwargs):
        output = ""
        if "--dump-single-json" in argv:
            output = json.dumps({"title": "测试", "description": "视频简介"})
        elif "bestaudio/best" in argv:
            Path(argv[argv.index("-o") + 1].replace("%(ext)s", "m4a")).touch()
        return subprocess.CompletedProcess(argv, 0, stdout=output, stderr="")

    monkeypatch.setattr(deps, "ytdlp_argv", lambda: ["测试下载器"])
    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(cutter, "check_env", lambda cfg: {"transcribe": "faster_whisper"})
    monkeypatch.setattr(cutter, "transcribe_video", lambda path, cfg: {"segments": [{"text": "甲"}, {"text": "乙"}]})
    result = benchmarks.fetch_url_transcript("https://example.invalid/test")
    assert result["transcript"] == "甲\n乙"


def test_custom_cut_command_requires_approval() -> None:
    cfg = {"cutAgentBackend": "custom", "cutAgentCmd": "test-cmd"}
    with pytest.raises(ai.AIError, match="尚未授权"):
        ai.run_cut_prompt("测试", cfg=cfg, runner=lambda *a, **kw: pytest.fail("未授权时不应执行命令"))


def test_preflight_bounds_slow_windows_drive(monkeypatch, tmp_path: Path) -> None:
    import threading

    from yingxu_studio import publisher

    finished = threading.Event()

    def delayed_probe(path):
        finished.wait(timeout=2)
        return {"exists": True}

    monkeypatch.setattr(publisher, "check_mp4_faststart", delayed_probe)
    try:
        result = publisher.preflight_episode({"videoPath": str(tmp_path / "样片.mp4")}, use_cache=False, timeout_s=0.05)
        assert not result["video"]["exists"]
        assert "超时" in result["video"]["note"]
    finally:
        finished.set()

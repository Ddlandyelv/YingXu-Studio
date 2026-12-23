"""上游工作流测试使用示例数据库。桌面程序默认空白。"""
import pytest

@pytest.fixture(autouse=True)
def example_state(monkeypatch, tmp_path):
    monkeypatch.setenv("YINGXU_STUDIO_DEMO", "1")
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "state"))
    monkeypatch.setenv("YINGXU_STUDIO_PROACTIVE", "0")
    from yingxu_studio import config
    monkeypatch.setitem(config.DEFAULT_CONFIG,"projectRoot",str(tmp_path/"工程"))
    monkeypatch.setitem(config.DEFAULT_CONFIG,"watchDir",str(tmp_path/"工程"/"Inbox"))
    monkeypatch.setitem(config.DEFAULT_CONFIG,"obsidianPath",str(tmp_path/"笔记"))

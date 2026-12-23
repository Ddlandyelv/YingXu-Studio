"""公开版配置和 Windows 启动回归。仅使用 pytest 分配的临时工作区。"""
from __future__ import annotations

import asyncio
from pathlib import Path
import shutil

import pytest
import yaml

from yingxu_studio import config, desktop


@pytest.fixture(autouse=True)
def isolated_workspace(monkeypatch):
    monkeypatch.delenv("YINGXU_PROJECT_ROOT", raising=False)


def _portable(monkeypatch, root: Path) -> None:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(root / "Data"))
    monkeypatch.setenv("YINGXU_PROJECT_ROOT", str(root / "Projects"))


def _defaults(root: Path) -> dict[str, str]:
    return {"projectRoot": str(root / "Projects"), "watchDir": str(root / "Projects/Inbox"),
            "chromeProfile": str(root / "Data/chrome-profile")}


def test_portable_move_and_resave(tmp_path, monkeypatch):
    old = tmp_path / "移动前" / "Workspace"
    new = tmp_path / "迁移后 工作区" / "Workspace"
    _portable(monkeypatch, old)
    assert _defaults(old).items() <= config.load_config().items()
    config.save_config({"owner": "本地作者"})
    raw = yaml.safe_load(config.config_path().read_bytes())
    assert not (raw.keys() & _defaults(old).keys())
    new.parent.mkdir()
    old.rename(new)
    _portable(monkeypatch, new)
    current = config.load_config()
    assert _defaults(new).items() <= current.items()
    assert current["owner"] == "本地作者"
    assert _defaults(new).items() <= config.save_config({"weeklyVideoGoal": 8}).items()
    assert not old.exists()


@pytest.mark.parametrize("custom", [None, "projectRoot", "watchDir", "chromeProfile"])
def test_legacy_default_paths_rebase_without_overwriting_custom_paths(tmp_path, monkeypatch, custom):
    old = tmp_path / "原始位置" / "Workspace"
    new = tmp_path / "当前位置" / "Workspace"
    _portable(monkeypatch, new)
    saved = _defaults(old)
    expected = _defaults(new)
    if custom:
        saved[custom] = expected[custom] = str(tmp_path / "外部资料" / custom)
    before = yaml.safe_dump(saved, allow_unicode=True).encode()
    path = config.config_path()
    path.write_bytes(before)
    assert expected.items() <= config.load_config().items()
    assert path.read_bytes() == before
    assert expected.items() <= config.save_config({"owner": "迁移试用"}).items()
    assert expected.items() <= config.load_config().items()
    assert path.with_suffix(".yaml.bak").read_bytes() == before
    assert not old.exists()


def test_intentional_paths_and_single_ambiguous_match_stay_unchanged(tmp_path, monkeypatch):
    external = tmp_path / "特意指定" / "Workspace"
    active = tmp_path / "当前" / "Workspace"
    _portable(monkeypatch, active)
    path = config.config_path()
    custom = _defaults(external)
    path.write_text(yaml.safe_dump({"watchDir": custom["watchDir"]}), encoding="utf-8")
    assert config.load_config()["watchDir"] == custom["watchDir"]
    config.save_config(custom)
    assert custom.items() <= config.load_config().items()
    monkeypatch.delenv("YINGXU_PROJECT_ROOT")
    assert custom.items() <= config.load_config().items()


def test_nonportable_mode_does_not_relocate_legacy_paths(tmp_path):
    legacy = _defaults(tmp_path / "Workspace")
    config.config_path().write_text(yaml.safe_dump(legacy), encoding="utf-8")
    assert legacy.items() <= config.load_config().items()


@pytest.mark.parametrize("invalid", [
    b"", b"[broken", b"undefined", b"[]", b"---\n", b"\xff\xff",
    b"weeklyVideoGoal: .nan", b"modules: &self {loop: *self}", b"watchDir: []", b"modules: 5", b"watchEnabled: 'false'", b"apiKey: [SENSITIVE",
])
def test_invalid_settings_never_overwrite_original_or_valid_backup(invalid):
    config.save_config({"owner": "作者甲"})
    config.save_config({"owner": "作者乙"})
    path = config.config_path()
    backup = path.with_suffix(".yaml.bak")
    good = backup.read_bytes()
    path.write_bytes(invalid)
    active = config.load_config()
    assert not active["proactiveEnabled"] and not active["watchEnabled"]
    assert not active["cutAgentAllowExec"] and active["onboardingDone"]
    status = config.config_status()
    assert not status["ok"] and status["backupAvailable"]
    assert "config.yaml.bak" in status["warning"] and "SENSITIVE" not in status["warning"]
    with pytest.raises(config.ConfigError) as exc:
        config.save_config({"owner": "不能覆盖"})
    assert "SENSITIVE" not in str(exc.value)
    assert path.read_bytes() == invalid and backup.read_bytes() == good
    shutil.copyfile(backup, path)
    assert config.config_status()["ok"]
    assert config.load_config()["owner"] == "作者甲"


def test_transient_read_error_prevents_overwrite(monkeypatch):
    path = config.config_path()
    config.save_config({"owner": "原配置"})
    original = path.read_bytes()
    read_bytes = Path.read_bytes

    def simulate_lock(target):
        if target == path:
            raise PermissionError("文件被占用")
        return read_bytes(target)

    with monkeypatch.context() as guard:
        guard.setattr(Path, "read_bytes", simulate_lock)
        assert not config.config_status()["ok"]
        assert not config.load_config()["watchEnabled"]
        with pytest.raises(config.ConfigError):
            config.save_config({"owner": "临时改动"})
    assert path.read_bytes() == original and not path.with_suffix(".yaml.bak").exists()


def test_failed_write_preserves_valid_main_config_and_removes_temporary_files(monkeypatch):
    path = config.config_path()
    config.save_config({"owner": "原配置"})
    before = path.read_bytes()
    replace = config.os.replace

    def simulate_denied(src, dst):
        if dst == path:
            raise PermissionError("测试写入失败")
        return replace(src, dst)

    monkeypatch.setattr(config.os, "replace", simulate_denied)
    with pytest.raises(config.ConfigError):
        config.save_config({"owner": "新版本"})
    assert path.read_bytes() == path.with_suffix(".yaml.bak").read_bytes() == before
    assert not list(path.parent.glob(".config-*.tmp"))


def test_missing_main_with_backup_requires_restore():
    path = config.config_path()
    config.save_config({"owner": "上版"})
    config.save_config({"owner": "新版"})
    path.unlink()
    assert not config.load_config()["watchEnabled"]
    assert config.config_status()["backupAvailable"]
    with pytest.raises(config.ConfigError):
        config.save_config({"owner": "不应写入"})
    assert not path.exists()


def test_desktop_entry_runs_selector_loop_without_starting_server(monkeypatch):
    loops = []

    async def fake_server():
        loops.append(asyncio.get_running_loop())

    monkeypatch.setattr(desktop, "prepare_windows", lambda: None)
    monkeypatch.setattr(desktop, "run", fake_server)
    desktop.main()
    assert len(loops) == 1 and isinstance(loops[0], asyncio.SelectorEventLoop)
    assert loops[0].is_closed()

def test_initial_creation_failure_is_reported_and_subsequently_clears(monkeypatch):
    path = config.config_path()

    def fail_write(*args, **kwargs):
        raise PermissionError("测试目录不可写")

    with monkeypatch.context() as guard:
        guard.setattr(config, "_atomic_write", fail_write)
        assert not config.load_config()["watchEnabled"]
        assert not config.config_status()["ok"]
        assert not path.exists()
    assert config.load_config()["watchEnabled"]
    assert config.config_status()["ok"] and path.is_file()

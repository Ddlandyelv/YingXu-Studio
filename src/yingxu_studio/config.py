"""本地配置、便携工作区默认路径和上一个有效版本的备份。"""
from __future__ import annotations

from copy import deepcopy
import json
import os
import tempfile
import threading
from functools import wraps
from pathlib import Path, PureWindowsPath
from typing import Any

import yaml

_lock = threading.RLock()
_init_failure: tuple[Path, str] | None = None
_DEFAULT_DATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "YingXuStudio" if os.name == "nt" else Path.home() / ".yingxu-studio"
_DEFAULT_PROJECTS = Path(os.environ.get(
    "YINGXU_PROJECT_ROOT", Path.home() / ("Videos" if os.name == "nt" else "Movies") / "YingXuStudio"
))

def _synchronized(fn):
    @wraps(fn)
    def call(*args, **kwargs):
        with _lock:
            return fn(*args, **kwargs)
    return call

DEFAULT_CONFIG: dict[str, Any] = {
    "owner": "创作者",
    "aiBackend": "gemini",          # gemini | claude | codex | api
    "aiModel": "neon",              # Gemini CLI 默认模型（留空则走 CLI 默认）
    "cutAgentBackend": "inherit",   # inherit（跟随全局）| gemini | claude | codex | custom
    "cutAgentModel": "",            # 独立剪辑 Agent 模型（留空跟随该引擎默认）
    "cutAgentCmd": "",              # 自定义剪辑 CLI / Skill 命令（选 custom 时使用）
    "cutAgentAllowExec": False,     # 是否授权剪辑 Agent 在当前视频工程目录内读写文件并执行剪辑/封面脚本
    "editEngine": "auto",           # auto（中/重动效且 Editroom 在线时直连）| ffmpeg | editroom
    "editroomMcpUrl": "http://127.0.0.1:47920/mcp",
    "platformTransportMode": "cli_first",  # cli_first（官方 CLI 优先，未就绪自动回退 Chrome CDP）| cdp_only
    "proactiveEnabled": False,       # Milestone 2 主动性引擎总开关
    "watchEnabled": True,           # 原片目录自动监听开关
    "watchDir": str(_DEFAULT_PROJECTS / "Inbox"),
    "watchPollSec": 8,              # 目录监听轮询间隔（秒）
    "signalPollSec": 900,           # 24h/72h 爆款与 KPI 信号巡检间隔（秒）
    "proactiveQuietStart": "17:30", # 静默开始时间（不弹系统通知与飞书，仅静默写入收件箱）
    "proactiveQuietEnd": "11:00",   # 静默结束时间（默认仅在 11:00-17:30 主动推送）
    "proactiveNotifyMac": True,
    "proactiveNotifyFeishu": True,
    "viralMultiplier": 1.8,         # 24h/72h 播放达历史中位数多少倍触发爆款信号
    "apiBaseUrl": "https://api.deepseek.com/v1",
    "apiKey": "",
    "apiModel": "deepseek-chat",
    "geminiApiKey": "",
    "teardownMode": "standard",     # lite | standard | deep | custom
    "teardownModules": ["mainline", "opening", "segments", "angles7"],
    "teardownCustomPrompt": "",
    "benchmarkAutoTeardown": True,  # 每日同步抓到近 7 天新对标视频后自动转写并拆解（历史老片不批量拆）
    "benchmarkAutoTeardownDays": 7,
    "benchmarkAutoTeardownMaxPerDay": 5,
    "onboardingDone": False,
    "weeklyVideoGoal": 3,           # 每周目标发布条数 KPI
    "reach30dGoal": 1000000,        # 30 天目标触达人数（全平台播放量）
    "uiLang": "auto",               # auto | zh | en
    "platformStrategy": {
        "douyin":    {"lang": "zh", "format": "video"},
        "xhs":       {"lang": "zh", "format": "video"},
        "bilibili":  {"lang": "zh", "format": "video"},
        "channels":  {"lang": "zh", "format": "video"},
        "youtube":   {"lang": "zh", "format": "video"},
        "wechat":    {"lang": "zh", "format": "image_text"},
        "instagram": {"lang": "en", "format": "image_text"},
        "meta":      {"lang": "en", "format": "image_text"},
        "linkedin":  {"lang": "en", "format": "text"},
        "x":         {"lang": "en", "format": "text"},
        "threads":   {"lang": "en", "format": "text"},
        "tiktok":    {"lang": "en", "format": "image_text"},
    },
    "obsidianPath": "~/Documents/Obsidian",
    "newsletterItemsPath": "",
    "obsidianFolders": {
        "newsletter": "006_ai daily newsletter",
        "saved": "002_个人收藏",
        "clippings": "002_clippings",
        "benchmarks": "002_对标内容",
        "pete": "011_pete",
        "writing": "003_原始输出",
        "kline": "007_kline daily newsletter",
    },
    "kbEnabledFolders": [],
    "catalogDir": "",
    "catalogStaticDir": "",
    "makePreviewsDir": "",
    "devRepos": [],
    "positioningFile": "",
    "profileFile": "",
    "personaDir": "",
    "projectRoot": str(_DEFAULT_PROJECTS),
    "transcribeEngine": "faster-whisper",
    "tikhubOptionalKey": "",
    "chromePort": 19333,
    "chromeProfile": str(Path(os.environ.get("YINGXU_STUDIO_DATA", _DEFAULT_DATA)) / "chrome-profile"),
    "feishuEnabled": False,
    "feishuWebhook": "",
    "feishuLogin": False,
    "wechatIlinkEnabled": False,
    "siteEnabled": False,
    "siteName": "",
    "siteUrl": "",
    "siteAdminPath": "/admin",
    "siteDashApi": "/api/admin/dashboard",
    "communityKey": "",
    "sharedBenchmarkOptIn": False,
    "telemetryOptIn": False,
    "coverStyleDir": "",            # 自定义封面风格参考目录（留空则自动检查 ~/.yingxu-studio/cover-styles/）
    "codexCoverModel": "",          # 棚拍封面 image_gen 使用的 Codex 模型（留空则走本机 Codex 默认）
    "defaultPlatformTags": {},      # 各平台默认固定话题预设（如 {"douyin": ["抖音精选app", ...]}）
    "learnLinks": True,
    "modules": {
        "source": True,
        "clients": True,
        "site": True,
        "kline": False,
        "conversion": True,
    },
}


def data_dir() -> Path:
    raw = os.environ.get("YINGXU_STUDIO_DATA", str(_DEFAULT_DATA))
    p = Path(raw).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_path() -> Path:
    return data_dir() / "config.yaml"


def projects_dir() -> Path:
    p = data_dir() / "projects"
    p.mkdir(parents=True, exist_ok=True)
    return p


class ConfigError(ValueError):
    """配置无法安全读取或更新。异常中不得包含原始配置内容。"""


def _deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(base)
    for k, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], value)
        else:
            out[k] = deepcopy(value)
    return out


def _portable_paths() -> dict[str, str]:
    # 只在窗口明确提供便携工程根目录时启用。普通安装和开发环境保留原路径。
    root = os.environ.get("YINGXU_PROJECT_ROOT")
    if not root:
        return {}
    projects = Path(root).expanduser()
    data = Path(os.environ.get("YINGXU_STUDIO_DATA") or _DEFAULT_DATA).expanduser()
    return {"projectRoot": str(projects), "watchDir": str(projects / "Inbox"),
            "chromeProfile": str(data / "chrome-profile")}


def _legacy_defaults(raw: dict[str, Any]) -> set[str]:
    # 旧版曾把三个绝对路径全部写入 YAML。至少两项指向同一标准工作区才算匹配。
    # 用纯路径比较，避免访问旧盘、网络共享或意外创建旧目录。
    suffixes = {"projectRoot": ("Projects",), "watchDir": ("Projects", "Inbox"),
                "chromeProfile": ("Data", "chrome-profile")}
    matches: dict[PureWindowsPath, set[str]] = {}
    for key, parts in suffixes.items():
        if not raw.get(key):
            continue
        value = PureWindowsPath(raw[key])
        if len(value.parents) < len(parts):
            continue
        base = value.parents[len(parts) - 1]
        if base.name.casefold() == "workspace" and value == base.joinpath(*parts):
            matches.setdefault(base, set()).add(key)
    return next((keys for keys in matches.values() if len(keys) >= 2), set())


def _effective(raw: dict[str, Any]) -> dict[str, Any]:
    portable = _portable_paths()
    overrides = dict(raw)
    version = overrides.pop("_portablePathsVersion", None)
    if portable and version is None:
        for key in _legacy_defaults(overrides):
            overrides.pop(key)
    return _deep_merge({**DEFAULT_CONFIG, **portable}, overrides)


def _for_storage(cfg: dict[str, Any]) -> dict[str, Any]:
    # 默认路径根据当前工作区动态生成，只将用户选择的其他路径写入文件。
    stored = dict(cfg)
    portable = _portable_paths()
    if portable:
        stored["_portablePathsVersion"] = 1
        for key, value in portable.items():
            if stored.get(key) and PureWindowsPath(stored[key]) == PureWindowsPath(value):
                stored.pop(key)
    return stored


def _validate(raw: Any) -> None:
    if not isinstance(raw, dict) or not all(isinstance(k, str) for k in raw):
        raise ConfigError("配置应为一组设置项。")
    # API 要以 JSON 返回设置，拒绝循环引用、日期对象和非有限数字。
    try:
        json.dumps(raw, allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        raise ConfigError("配置包含无法读取的字段或递归引用。") from None
    for k, v in raw.items():
        default = DEFAULT_CONFIG.get(k)
        if isinstance(default, (dict, list, bool, str)) and not isinstance(v, type(default)):
            raise ConfigError(f"配置项 {k} 的值类型不正确。")
        if isinstance(default, (int, float)) and not isinstance(default, bool):
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                raise ConfigError(f"配置项 {k} 应为数字。")


def _read_file(path: Path) -> tuple[dict[str, Any], bytes | None]:
    try:
        contents = path.read_bytes()
    except FileNotFoundError:
        return {}, None
    except OSError:
        raise ConfigError("无法读取本地配置，请检查文件占用和读取权限。") from None
    try:
        raw = yaml.safe_load(contents.decode("utf-8-sig"))
    except (yaml.YAMLError, UnicodeError, ValueError, RecursionError):
        raise ConfigError("配置文件无法解析，请检查文件编码和 YAML 格式。") from None
    _validate(raw)
    return raw, contents


def _read_current(path: Path) -> tuple[dict[str, Any], bytes | None]:
    raw, contents = _read_file(path)
    if contents is None and path.with_suffix(".yaml.bak").exists():
        raise ConfigError("主配置文件缺失，已保留备份。")
    return raw, contents


def _atomic_write(path: Path, contents: bytes) -> None:
    fd, temp = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


@_synchronized
def config_status() -> dict[str, Any]:
    """向界面提供恢复指引，不回传异常栈、密钥或配置原文。"""
    path = config_path()
    try:
        _, backup = _read_file(path.with_suffix(".yaml.bak"))
    except ConfigError:
        backup = None
    warning = ""
    try:
        _, contents = _read_current(path)
        if contents is None and _init_failure and _init_failure[0] == path:
            raise ConfigError(_init_failure[1])
    except ConfigError as exc:
        remedy = ("可将同目录下的 config.yaml.bak 复制为 config.yaml 恢复上一版。"
                  if backup is not None else "请检查并修复 config.yaml，或从个人备份恢复。")
        warning = f"{exc}当前使用临时默认设置，已暂停后台巡检和配置写入。请退出程序后先保留原文件。{remedy}"
    return {"ok": not warning, "warning": warning, "backupAvailable": backup is not None, "path": str(path)}


@_synchronized
def load_config() -> dict[str, Any]:
    global _init_failure
    path = config_path()
    try:
        raw, contents = _read_current(path)
        if contents is None:
            try:
                result = save_config({})
            except ConfigError as exc:
                _init_failure = (path, str(exc))
                raise
            _init_failure = None
            return result
        return _effective(raw)
    except ConfigError:
        # 不自动载入旧凭据、监控旧文件夹或触发首次引导，等待用户确认恢复。
        return _effective({"proactiveEnabled": False, "watchEnabled": False, "onboardingDone": True,
                           "benchmarkAutoTeardown": False, "cutAgentAllowExec": False})


@_synchronized
def save_config(patch: dict[str, Any]) -> dict[str, Any]:
    path = config_path()
    raw, previous = _read_current(path)
    _validate(patch)
    merged = _deep_merge(_effective(raw), patch)
    merged.pop("_portablePathsVersion", None)
    stored = _for_storage(merged)
    payload = yaml.safe_dump(stored, allow_unicode=True, sort_keys=False).encode("utf-8")
    if payload == previous:
        return merged
    try:
        if previous is not None:
            _atomic_write(path.with_suffix(".yaml.bak"), previous)
        _atomic_write(path, payload)
    except OSError:
        raise ConfigError("无法写入配置或备份，请检查目录权限、文件占用与可用空间。") from None
    return merged

"""映序工坊 ↔ Editroom 轻量化桥接层（可选专业多轨时间轴引擎）。

定位与边界：
- 零 Swift 耦合：不内置 Editroom 源码，只通过本机探测 + 标准化 editSpec + MCP 协作接通。
- 只在 SOP 最后的 `produce`（实际剪辑/装配）阶段介入，绝不提前到 Spec Table 策划阶段。
- 默认走「无感直连 + 异常降级」：`editEngine=auto` 时，若用户选了 medium/heavy 且本机 Editroom 在线，
  Agent 直接按 `editSpec` 调 Editroom MCP 摆好时间轴，交由用户在 Editroom GUI 微调后导出，
  再经 `sync_editroom_export` 把成片回流给 映序工坊 续跑封面生成与多平台发布。
"""
from __future__ import annotations

import json
import os
import re
import socket
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

DEFAULT_EDITROOM_URL = "http://127.0.0.1:47920/mcp"
EDITROOM_APP_CANDIDATES = (
    Path("/Applications/Editroom.app"),
    Path.home() / "Applications" / "Editroom.app",
) if os.name != "nt" else ()


def _parse_host_port(url: str) -> tuple[str, int]:
    parsed = urlparse((url or DEFAULT_EDITROOM_URL).strip())
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 47920
    return host, int(port)


def probe_editroom(cfg: dict[str, Any] | None = None, *, timeout_s: float = 0.35) -> dict[str, Any]:
    """快速探测本机 Editroom 安装状态与本地 MCP 服务（127.0.0.1:47920）是否在线。"""
    url = str((cfg or {}).get("editroomMcpUrl") or DEFAULT_EDITROOM_URL).strip() or DEFAULT_EDITROOM_URL
    host, port = _parse_host_port(url)

    app_path = ""
    mcp_binary = ""
    for cand in EDITROOM_APP_CANDIDATES:
        if cand.exists():
            app_path = str(cand)
            bin_cand = cand / "Contents" / "MacOS" / "Editroom"
            if bin_cand.is_file():
                mcp_binary = str(bin_cand)
            break

    online = False
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            online = True
    except OSError:
        online = False

    if online:
        hint = "Editroom 已在线，中/重动效剪辑可直接调用 Editroom MCP 摆时间轴供你微调"
    elif app_path:
        hint = "打开 Editroom 即可直连 MCP，未启动时将自动回退 FFmpeg"
    elif os.name == "nt":
        hint = "Windows 默认使用 FFmpeg。需要多轨剪辑时，可连接已配置的 Editroom MCP 服务。"
    else:
        hint = "未安装 Editroom（可选 macOS 多轨精剪引擎，可从 github.com/robbietilton/Editroom 下载）"

    return {
        "installed": bool(app_path),
        "appPath": app_path,
        "mcpBinary": mcp_binary,
        "online": online,
        "endpoint": url,
        "host": host,
        "port": port,
        "hint": hint,
    }


def resolve_edit_engine(
    cfg: dict[str, Any] | None = None,
    *,
    requested: str = "",
    motion_level: str = "medium",
    probe: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """根据用户设置、本次指定与 Editroom 在线状态，决定实际剪辑执行引擎。"""
    st = probe if probe is not None else probe_editroom(cfg)
    req = (requested or "").strip().lower()
    pref = str((cfg or {}).get("editEngine") or "auto").strip().lower()
    mode = req if req in ("auto", "ffmpeg", "editroom") else (pref if pref in ("auto", "ffmpeg", "editroom") else "auto")
    lvl = (motion_level or "medium").strip().lower()

    if mode == "ffmpeg":
        return {
            "engine": "ffmpeg",
            "mode": mode,
            "online": st["online"],
            "needsLaunch": False,
            "reason": "使用 映序工坊 内置 ffmpeg 引擎一键出片",
        }

    if mode == "editroom":
        if st["online"]:
            return {
                "engine": "editroom",
                "mode": mode,
                "online": True,
                "needsLaunch": False,
                "reason": "Editroom 在线，直连 Editroom MCP 摆好时间轴后供人工微调导出",
            }
        return {
            "engine": "editroom",
            "mode": mode,
            "online": False,
            "needsLaunch": True,
            "reason": "未连接到指定的 Editroom MCP 服务，请检查服务地址和端口，或选择 FFmpeg 直接出片。",
        }

    # auto：light 走极速内置 ffmpeg；medium / heavy 且 Editroom 在线时无感直连 Editroom
    if lvl in ("medium", "heavy") and st["online"]:
        return {
            "engine": "editroom",
            "mode": "auto",
            "online": True,
            "needsLaunch": False,
            "reason": f"auto 策略：{lvl} 档位且 Editroom 在线，直连 Editroom MCP 装配多轨时间轴",
        }
    return {
        "engine": "ffmpeg",
        "mode": "auto",
        "online": st["online"],
        "needsLaunch": False,
        "reason": (
            "auto 策略：light 档位优先走内置 ffmpeg 极速出片"
            if lvl == "light"
            else "当前未连接 Editroom，将用 FFmpeg 出片。"
        ),
    }


def snap_to_frame(seconds: float, fps: float) -> float:
    """将时间点对齐到整数帧，避免 Editroom 转场报 'Nothing ends where this clip starts'。"""
    rate = fps if fps and fps > 0 else 30.0
    frames = round(max(0.0, float(seconds)) * rate)
    return round(frames / rate, 4)


def _parse_ts_range(ts_text: str) -> tuple[float, float] | None:
    """将 '00:05-00:25' 解析为 (5.0, 25.0)。"""
    m = re.match(r"^\s*(\d+):(\d+(?:\.\d+)?)\s*[-–~]\s*(\d+):(\d+(?:\.\d+)?)\s*$", str(ts_text or ""))
    if not m:
        return None
    s = int(m.group(1)) * 60 + float(m.group(2))
    e = int(m.group(3)) * 60 + float(m.group(4))
    return (s, e) if e > s else None


def build_edit_spec(
    *,
    title: str,
    video_path: str,
    video_info: dict[str, Any] | None = None,
    lines: list[dict[str, Any]] | None = None,
    drop_idx: list[int] | None = None,
    ab_roll_plan: list[dict[str, Any]] | None = None,
    hook_approved: str = "",
    motion_level: str = "medium",
    loudness_lufs: float = -14.0,
) -> dict[str, Any]:
    """把 映序工坊 的 Spec Table 编译为可直接喂给 Editroom MCP 的帧对齐剪辑规范。

    内置 5 条实测避坑护栏：
    1. 所有切点与片段时长对齐整数帧，防止转场报 'Nothing ends where this clip starts'。
    2. 显式给出真实素材时长与源帧率，防止同轨素材超长 1 帧撞车被吞。
    3. 位置坐标强制用画面比例（0=居中，-0.25=左半，+0.25=右半），严禁用像素值。
    4. 主轨音频建议独立分轨（A1）处理，避免并发多光标放片导致音轨丢块。
    5. 装配完保留可编辑时间轴交由人类在 Editroom GUI 微调，确认后再导出并回流路径。
    """
    vinfo = video_info or {}
    fps_raw = float(vinfo.get("fps") or 0)
    fps = round(fps_raw, 3) if fps_raw > 0 else 30.0
    width = int(vinfo.get("width") or 1920)
    height = int(vinfo.get("height") or 1080)
    duration = float(vinfo.get("duration") or vinfo.get("durationSec") or 0.0)
    drops = set(int(x) for x in (drop_idx or []))

    # 1. 由转写句列表合并出保留的 A-roll 片段（帧对齐）
    keep_segments: list[dict[str, Any]] = []
    for ln in (lines or []):
        idx = ln.get("i")
        if idx is not None and int(idx) in drops:
            continue
        s = float(ln.get("s") or ln.get("start") or 0.0)
        e = float(ln.get("e") or ln.get("end") or 0.0)
        if e <= s:
            continue
        s_snap = snap_to_frame(s, fps)
        e_snap = snap_to_frame(e, fps)
        if e_snap <= s_snap:
            continue
        if keep_segments and s_snap - keep_segments[-1]["sourceEnd"] <= (2.0 / fps + 0.08):
            keep_segments[-1]["sourceEnd"] = e_snap
            keep_segments[-1]["duration"] = round(e_snap - keep_segments[-1]["sourceStart"], 4)
            keep_segments[-1]["text"] = (keep_segments[-1]["text"] + " " + str(ln.get("text") or "")).strip()[:160]
        else:
            keep_segments.append({
                "sourceStart": s_snap,
                "sourceEnd": e_snap,
                "duration": round(e_snap - s_snap, 4),
                "text": str(ln.get("text") or "").strip()[:160],
            })

    if not keep_segments and duration > 0:
        d_snap = snap_to_frame(duration, fps)
        keep_segments.append({
            "sourceStart": 0.0,
            "sourceEnd": d_snap,
            "duration": d_snap,
            "text": title[:120],
        })

    # 为每个片段分配连续的 timelineStart（严格整数帧无缝衔接）
    cursor = 0.0
    for seg in keep_segments:
        seg["timelineStart"] = snap_to_frame(cursor, fps)
        seg["duration"] = snap_to_frame(seg["duration"], fps)
        cursor = snap_to_frame(seg["timelineStart"] + seg["duration"], fps)

    # 2. A/B-roll 与覆盖层建议映射到具体轨道
    overlays: list[dict[str, Any]] = []
    for item in (ab_roll_plan or []):
        rng = _parse_ts_range(str(item.get("ts") or ""))
        roll = str(item.get("roll") or "A-roll").strip()
        note = str(item.get("note") or "").strip()
        entry: dict[str, Any] = {
            "ts": str(item.get("ts") or ""),
            "roll": roll,
            "track": "V2" if "b" in roll.lower() else "V1",
            "note": note,
        }
        if rng:
            entry["start"] = snap_to_frame(rng[0], fps)
            entry["end"] = snap_to_frame(rng[1], fps)
            entry["duration"] = snap_to_frame(entry["end"] - entry["start"], fps)
        overlays.append(entry)

    aspect = "vertical" if height > width else "original"
    return {
        "version": 1,
        "title": title,
        "sourceVideo": video_path,
        "motionLevel": motion_level,
        "hookApproved": hook_approved,
        "sequence": {
            "fps": fps,
            "width": width,
            "height": height,
            "measuredDurationSec": round(duration, 4),
            "exportShape": aspect,
            "loudnessTargetLufs": loudness_lufs,
        },
        "tracks": {
            "V1": "主口播 A-roll（按 keepSegments 顺序无缝落轨）",
            "V2": "B-roll / 录屏 / 动效贴片（按 overlays 放置）",
            "V3": "前 3 秒 Hook 大字与章节标题",
            "A1": "主口播独立干净人声轨（建议从原片分离或串行放轨防丢块）",
            "A2": "可选 BGM（人声期间自动压低）",
        },
        "keepSegments": keep_segments,
        "overlays": overlays,
        "coordinateSystem": {
            "unit": "normalized_ratio",
            "center": 0.0,
            "leftHalfCenter": -0.25,
            "rightHalfCenter": 0.25,
            "note": "Editroom 位置参数是画面比例而非像素，严禁传 960/540 等像素值",
        },
        "pitfallsGuard": [
            "所有片段起止时长已按整数帧对齐，调用 add_clip 时务必显式传入 duration",
            "开工前确保当前是干净工程（避免混入上次自动恢复的旧轨道）",
            "带音频的视频片段串行放轨或独立放至 A1，避免多光标并发写入造成音轨丢块",
            "时间轴装配完成后停在 Editroom GUI 供人类扫一眼微调，导出成片后调用 studio_sync_editroom_export 回流",
        ],
        "mcpChecklist": [
            "1. 调用 Editroom `import_media` 导入 sourceVideo 及可选 B-roll 素材",
            "2. 调用 `set_sequence` 对齐帧率与画幅，按 keepSegments 顺序调用 `add_clip` 摆上 V1",
            "3. 若有 hookApproved，在片头 V3 调用 `add_title` 叠加前 3 秒大字；按 overlays 在 V2 放置 B-roll",
            "4. 调用 `set_captions` 生成同步字幕，并按 -14 LUFS 统一响度（`set_audio`）",
            "5. 提示用户在 Editroom 时间轴审阅/微调；用户满意后调 `export`（或让用户导出）并调 `studio_sync_editroom_export` 回流成片路径",
        ],
    }


def get_editroom_mcp_config(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """生成 Editroom MCP 的标准客户端配置片段（兼容 Antigravity / Claude / Codex / Cursor）。"""
    st = probe_editroom(cfg)
    binary = st["mcpBinary"]
    stdio_entry = {"command": binary, "args": ["--mcp"]} if binary else None
    http_entry = {"url": st["endpoint"]}
    entry = stdio_entry or http_entry
    toml = "\n".join(f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in entry.items())
    return {
        "serverName": "editroom",
        "status": st,
        "stdioEntry": stdio_entry,
        "httpEntry": http_entry,
        "jsonSnippet": json.dumps({"mcpServers": {"editroom": entry}}, ensure_ascii=False, indent=2),
        "tomlSnippet": f"[mcp_servers.editroom]\n{toml}\n",
    }


def install_editroom_mcp_config(target: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """安全合并写入本机 Antigravity / Claude / Codex / Cursor 的 Editroom MCP 配置。"""
    info = get_editroom_mcp_config(cfg)
    entry = info["stdioEntry"] or info["httpEntry"]
    tgt = (target or "").strip().lower()
    if tgt == "claude" and "url" in entry:
        entry = {"type": "http", **entry}

    if tgt in ("claude", "antigravity", "cursor"):
        path_map = {
            "claude": Path.home() / ".claude.json",
            "antigravity": Path.home() / ".gemini" / "antigravity" / "mcp_config.json",
            "cursor": Path.home() / ".cursor" / "mcp.json",
        }
        p = path_map[tgt]
        p.parent.mkdir(parents=True, exist_ok=True)
        existing: dict[str, Any] = {}
        if p.is_file():
            try:
                existing = json.loads(p.read_text(encoding="utf-8-sig"))
            except (ValueError, OSError) as exc:
                raise ValueError("原有配置无法读取，请检查文件内容后再试，已保留原配置") from exc
        if not isinstance(existing, dict):
            raise ValueError("原有配置结构无效，已保留原配置")
        servers = existing.get("mcpServers", {})
        if not isinstance(servers, dict):
            raise ValueError("原有 mcpServers 配置结构无效，已保留原配置")
        servers["editroom"] = entry
        existing["mcpServers"] = servers
        p.write_text(json.dumps(existing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"ok": True, "target": tgt, "path": str(p), "server": "editroom", "status": info["status"]}

    if tgt == "codex":
        p = Path.home() / ".codex" / "config.toml"
        p.parent.mkdir(parents=True, exist_ok=True)
        txt = p.read_text(encoding="utf-8") if p.is_file() else ""
        block = info["tomlSnippet"]
        if "[mcp_servers.editroom]" in txt:
            txt = re.sub(r"(?m)^\[mcp_servers\.editroom\][\s\S]*?(?=\n\[|\Z)", lambda _: block.strip(), txt)
        else:
            txt = (txt.rstrip() + "\n\n" + block) if txt.strip() else block
        tomllib.loads(txt)
        p.write_text(txt, encoding="utf-8")
        return {"ok": True, "target": "codex", "path": str(p), "server": "editroom", "status": info["status"]}

    raise ValueError(f"不支持的客户端类型：{target}（可选：antigravity / claude / codex / cursor）")

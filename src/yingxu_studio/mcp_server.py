"""映序工坊 标准 MCP Server（JSON-RPC 2.0 over stdio，零额外外部依赖）。

支持 Antigravity / Claude Code / Codex / Cursor 等任意 MCP 客户端接入：
- 所有操作优先转发到本机运行中的 映序工坊 HTTP 服务（默认 http://127.0.0.1:8792），
  触发 SSE 实时事件流，让桌面上开着的 映序工坊 窗口边聊边刷新预览！
- 同时提供 `get_mcp_client_config()` 与 `install_mcp_config(target)` 一键写入各 Agent 客户端配置。
"""
from __future__ import annotations

import json
from . import __version__
import os
import sys
from pathlib import Path
from typing import Any

import httpx

DEFAULT_API_BASE = os.environ.get("YINGXU_STUDIO_URL", "http://127.0.0.1:8792").rstrip("/")

SERVER_INSTRUCTIONS = (
    "你是接入 映序工坊 的主动内容制片 Agent，负责驱动创作者的多平台内容流水线。"
    "必须严格遵守人机边界："
    "1) 严禁替用户挑题或代写初稿——核心选题与口播稿必须由用户亲手完成；"
    "2) 拿到用户拍好的原片后，调用 studio_ingest_video 完成转写、判断口播/非口播、A/B-roll 建议、生成帧对齐 editSpec、前 3 秒 Hook 建议和 6 个标题备选（此时绝不调用 Editroom）；"
    "3) 向用户展示前 3 秒建议和 6 个标题，只让用户确认：标题（6 选 1 或自写）、Hook、动效档位（light/medium/heavy）和封面一句话想法（cover_input），绝不要让用户逐镜头选动效；"
    "4) 用户拍板后调用 studio_apply_decisions + studio_produce_package：若返回 handoff='editroom'（Editroom 在线且走中/重精剪），直接按 editSpec 调用 Editroom MCP 摆好时间轴，停在 Editroom GUI 供用户微调导出，随后调用 studio_sync_editroom_export 接回成片并自动出 3 比例封面与全平台文案；否则直接走内置出片与打包；"
    "5) 调用 studio_prepare_publish 启动专用 Chrome 并行填表（带断点续传、流式等封面与发布防误触保护），最终多平台发布必须由用户逐一 Approve 发出。"
)

TOOLS: list[dict[str, Any]] = [
    {
        "name": "studio_get_status",
        "description": "获取 映序工坊 当前全局状态：唯一在制产品、所处 SOP 工位、下一步该引导用户做什么、每周发布 KPI（X/3）、过去 30 天触达进度与倒推公式，以及已接入/未接入平台列表。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "studio_list_workflows",
        "description": "列出 映序工坊 内置的 3 套标准内容 SOP 模板（口播视频主流程、非口播/录屏混剪、纯图文/英文短帖）及每步的人机归属。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "studio_start_item",
        "description": "登记用户自己定好的选题与口播稿，开启一条新的在制内容项（严禁代写初稿，title 与 script 必须来自用户本人）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "用户自己确定的视频/内容标题"},
                "workflow": {
                    "type": "string",
                    "enum": ["talk_video", "screen_or_broll", "text_card"],
                    "default": "talk_video",
                    "description": "选用的 SOP 流程模板",
                },
                "script": {"type": "string", "description": "用户自己写好的口播稿或核心观点（可选）"},
            },
            "required": ["title"],
        },
    },
    {
        "name": "studio_ingest_video",
        "description": "接管用户拍好的本机原片视频（.mp4/.mov）：自动离线转写、标口误、判断口播/非口播与 A/B-roll 切换建议，并生成前 3 秒 Hook 建议与 6 个不同动机的标题 candidates，同时让桌面面板实时弹出预览等用户拍板。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "video_path": {"type": "string", "description": "本机原片视频绝对路径（.mp4 / .mov）"},
                "title": {"type": "string", "description": "可选，本期内容标题（留空沿用当前在制标题或文件名）"},
                "workflow": {"type": "string", "enum": ["talk_video", "screen_or_broll"], "description": "可选流程模板"},
                "skip_transcribe": {"type": "boolean", "default": False, "description": "是否跳过离线转写（仅在已有稿件时可选）"},
            },
            "required": ["video_path"],
        },
    },
    {
        "name": "studio_apply_decisions",
        "description": "录入用户的拍板决定：采用 6 选 1 标题（或用户自写标题）、前 3 秒 Hook 确认、动效档位（light/medium/heavy）、封面一句话想法（cover_input）以及可选剪辑引擎偏好。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "最终选定或用户自写的标题"},
                "title_index": {"type": "integer", "description": "可选：从 6 个候选标题中选择的索引（0-5）"},
                "hook_approved": {"type": "string", "description": "用户审定后的前 3 秒 Hook 文本"},
                "motion_level": {
                    "type": "string",
                    "enum": ["light", "medium", "heavy"],
                    "default": "medium",
                    "description": "动效档位：light（轻）/ medium（中）/ heavy（重）",
                },
                "cover_input": {"type": "string", "description": "用户给的封面主视觉/大字一句话想法"},
                "edit_engine": {
                    "type": "string",
                    "enum": ["auto", "ffmpeg", "editroom"],
                    "description": "可选剪辑执行引擎：auto（中/重且 Editroom 在线时直连）/ ffmpeg / editroom",
                },
            },
        },
    },
    {
        "name": "studio_produce_package",
        "description": "按用户拍板执行最终出片与包装：若解析为 editroom 且在线则交棒 Editroom MCP 摆时间轴供人类 GUI 微调；否则直接生成 3 比例封面（3:4 / 4:3 / 16:9）并按平台策略适配中英文文案/图文卡。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "burn_subs": {"type": "boolean", "default": True},
                "generate_covers": {"type": "boolean", "default": True},
                "localize_copy": {"type": "boolean", "default": True},
                "edit_engine": {"type": "string", "enum": ["auto", "ffmpeg", "editroom"], "description": "可选覆盖剪辑引擎"},
                "output_video_path": {"type": "string", "description": "可选：已导出成片绝对路径"},
            },
        },
    },
    {
        "name": "studio_sync_editroom_export",
        "description": "回流用户在 Editroom GUI 微调并导出的最终成片 .mp4 路径，自动绑定到发布期次并续跑 映序工坊 3 比例封面生成与全平台文案适配。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "output_path": {"type": "string", "description": "Editroom 导出的成片绝对路径（.mp4 / .mov）"},
                "generate_covers": {"type": "boolean", "default": True},
                "localize_copy": {"type": "boolean", "default": True},
            },
            "required": ["output_path"],
        },
    },
    {
        "name": "studio_prepare_publish",
        "description": "启动本机专用 Chrome 并行填好用户明确选中的平台表单（并行上传 + 串行 UI 队列 + 断点续传 + 流式等封面 + 防误触守卫）并截图留档，严格停在发布前一步等待用户逐平台 Approve 发出。",
        "inputSchema": {
            "type": "object",
            "required": ["platforms"],
            "properties": {
                "platforms": {
                    "type": "array", "minItems": 1,
                    "items": {"type": "string"},
                    "description": "请明确列出本次填表的平台，空列表不会执行。",
                },
                "resume": {"type": "boolean", "default": True, "description": "是否启用断点续传（已校验就绪且文件指纹一致的平台自动复用跳过）"},
                "await_cover": {"type": "boolean", "default": True, "description": "是否启用流式等封面（后台并行生成 映序工坊 封面，各平台只等自己所需画幅）"},
            },
        },
    },
    {
        "name": "studio_mark_published",
        "description": "将某个平台标记为已发布（并可写回作品链接）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "platform": {"type": "string", "description": "平台标识，如 douyin / xhs / bilibili / channels / youtube / x / linkedin"},
                "url": {"type": "string", "description": "可选：已发布作品链接"},
                "state": {"type": "string", "enum": ["published", "scheduled"], "default": "published"},
            },
            "required": ["platform"],
        },
    },
    {
        "name": "studio_archive_item",
        "description": "将当前已发完或不再推进的内容项移出当前推进（已发归入复盘，废弃移入回收站），让流水线回到 Clean Slate。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["done", "drop"], "default": "done", "description": "done=已发进复盘，drop=移入回收站"}
            },
        },
    },
    {
        "name": "studio_collect_metrics",
        "description": "触发本机专用 Chrome 采集全平台最新粉丝数与视频播放触达数据，刷新每周 KPI 与 30 天触达进度。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "studio_get_inbox",
        "description": "读取 映序工坊 首页主动收件箱未读提醒（新原片入库、24h/72h 爆款信号、KPI 节拍与停滞待拍板）以及原片目录监听/静默时段状态。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_done": {"type": "boolean", "default": False, "description": "是否包含已处理/已忽略的历史提醒"}
            },
        },
    },
    {
        "name": "studio_scan_proactive",
        "description": "立即扫描原片监听目录（~/Videos/YingXuStudio/Inbox）与 24h/72h 爆款/KPI 信号，刷新首页收件箱（静默时段内严禁外发弹窗或飞书）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "scan_folder": {"type": "boolean", "default": True},
                "scan_signals": {"type": "boolean", "default": True},
                "notify": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "studio_cli_adapters_status",
        "description": "查看各平台官方 CLI 适配器（如抖音 douyin-open-cli）的安装态、授权态与路由策略（官方 CLI 优先 → Chrome CDP 自动回退）。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "studio_commit_cli_publish",
        "description": "仅在向用户展示最终视频文件、自定义封面、完整标题/话题与可见范围并获得用户明确确认后，通过平台官方 CLI（如 douyin-open-cli）执行官方上传视频+封面+投稿。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "platform": {"type": "string", "description": "平台标识，例如 douyin"},
                "confirmed": {"type": "boolean", "description": "必须为 true（代表用户已核对方案并明确授权本次投稿）"},
                "private_status": {"type": "integer", "enum": [0, 1, 2], "default": 0, "description": "0=公开可见，1=仅自己可见（安全预览），2=好友可见"},
            },
            "required": ["platform", "confirmed"],
        },
    },
]


def _call_backend(method: str, path: str, body: dict[str, Any] | None = None, *, base_url: str = DEFAULT_API_BASE, timeout: float = 180.0) -> dict[str, Any]:
    headers = {}
    if os.environ.get("YINGXU_DESKTOP_CLIENT") == "1":
        from .config import data_dir
        try:
            info = json.loads((data_dir() / "desktop-session.json").read_text("utf-8"))
            base_url = f"http://127.0.0.1:{int(info['port'])}"
            headers["X-YingXu-Session"] = info["key"]
        except (OSError, ValueError, KeyError) as exc:
            raise RuntimeError("请先打开映序工坊桌面程序。") from exc
    url = f"{base_url}{path}"
    try:
        with httpx.Client(timeout=timeout, trust_env=False, headers=headers) as client:
            if method == "GET":
                r = client.get(url)
            else:
                r = client.post(url, json=body or {})
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail") or r.text
            except Exception:
                detail = r.text
            raise RuntimeError(f"映序工坊 API 错误 ({r.status_code}): {detail}")
        return r.json()
    except httpx.ConnectError as exc:
        raise RuntimeError(
            f"无法连接本机 映序工坊 后端（{base_url}）。请先打开「映序工坊.exe」或在终端运行 `yingxu-studio serve`。"
        ) from exc


def dispatch_tool(name: str, args: dict[str, Any] | None = None, *, base_url: str = DEFAULT_API_BASE) -> dict[str, Any]:
    a = args or {}
    if name == "studio_get_status":
        return _call_backend("GET", "/api/workflow/status", base_url=base_url, timeout=30.0)
    if name == "studio_list_workflows":
        return _call_backend("GET", "/api/workflow/templates", base_url=base_url, timeout=15.0)
    if name == "studio_start_item":
        return _call_backend("POST", "/api/workflow/start", {
            "title": a.get("title", ""),
            "workflow": a.get("workflow", "talk_video"),
            "script": a.get("script", ""),
        }, base_url=base_url, timeout=30.0)
    if name == "studio_ingest_video":
        return _call_backend("POST", "/api/workflow/ingest-video", {
            "video_path": a.get("video_path", ""),
            "title": a.get("title", ""),
            "workflow": a.get("workflow", ""),
            "skip_transcribe": bool(a.get("skip_transcribe", False)),
        }, base_url=base_url, timeout=300.0)
    if name == "studio_apply_decisions":
        return _call_backend("POST", "/api/workflow/decide", {
            "title": a.get("title", ""),
            "title_index": a.get("title_index"),
            "hook_approved": a.get("hook_approved", ""),
            "motion_level": a.get("motion_level", "medium"),
            "cover_input": a.get("cover_input", ""),
            "edit_engine": a.get("edit_engine", ""),
        }, base_url=base_url, timeout=30.0)
    if name == "studio_produce_package":
        return _call_backend("POST", "/api/workflow/produce", {
            "burn_subs": bool(a.get("burn_subs", True)),
            "generate_covers": bool(a.get("generate_covers", True)),
            "localize_copy": bool(a.get("localize_copy", True)),
            "edit_engine": a.get("edit_engine", ""),
            "output_video_path": a.get("output_video_path", ""),
        }, base_url=base_url, timeout=180.0)
    if name == "studio_sync_editroom_export":
        return _call_backend("POST", "/api/workflow/sync-editroom-export", {
            "output_path": a.get("output_path", ""),
            "generate_covers": bool(a.get("generate_covers", True)),
            "localize_copy": bool(a.get("localize_copy", True)),
        }, base_url=base_url, timeout=180.0)
    if name == "studio_prepare_publish":
        return _call_backend("POST", "/api/workflow/prepare-publish", {
            "platforms": a.get("platforms"),
            "resume": bool(a.get("resume", True)),
            "await_cover": bool(a.get("await_cover", True)),
        }, base_url=base_url, timeout=300.0)
    if name == "studio_mark_published":
        st = _call_backend("GET", "/api/workflow/status", base_url=base_url, timeout=20.0)
        ep_id = (st.get("activeItem") or {}).get("episodeId")
        if not ep_id:
            raise RuntimeError("当前在制内容尚未生成发布单，请先调用 studio_produce_package")
        return _call_backend("POST", f"/api/publish/{int(ep_id)}/mark", {
            "platform": a.get("platform", ""),
            "state": a.get("state", "published"),
            "url": a.get("url", ""),
        }, base_url=base_url, timeout=30.0)
    if name == "studio_archive_item":
        return _call_backend("POST", "/api/workflow/clear", {
            "action": a.get("action", "done"),
        }, base_url=base_url, timeout=30.0)
    if name == "studio_collect_metrics":
        f_res = _call_backend("POST", "/api/collect/followers", {}, base_url=base_url, timeout=180.0)
        m_res = _call_backend("POST", "/api/collect/metrics", {}, base_url=base_url, timeout=240.0)
        st = _call_backend("GET", "/api/workflow/status", base_url=base_url, timeout=30.0)
        return {
            "ok": True,
            "followersCollected": f_res.get("collected", 0),
            "worksCollected": m_res.get("collected", 0),
            "status": st,
        }
    if name == "studio_get_inbox":
        inc = "true" if a.get("include_done") else "false"
        return _call_backend("GET", f"/api/inbox?include_done={inc}", base_url=base_url, timeout=20.0)
    if name == "studio_scan_proactive":
        return _call_backend("POST", "/api/proactive/scan", {
            "scan_folder": bool(a.get("scan_folder", True)),
            "scan_signals": bool(a.get("scan_signals", True)),
            "notify": bool(a.get("notify", True)),
        }, base_url=base_url, timeout=180.0)
    if name == "studio_cli_adapters_status":
        return _call_backend("GET", "/api/cli-adapters", base_url=base_url, timeout=20.0)
    if name == "studio_commit_cli_publish":
        st = _call_backend("GET", "/api/workflow/status", base_url=base_url, timeout=20.0)
        ep_id = (st.get("activeItem") or {}).get("episodeId")
        if not ep_id:
            raise RuntimeError("当前在制内容尚未生成发布单，请先调用 studio_produce_package")
        return _call_backend("POST", f"/api/publish/{int(ep_id)}/commit-cli", {
            "platform": a.get("platform", ""),
            "confirmed": bool(a.get("confirmed", False)),
            "private_status": int(a.get("private_status", 0)),
        }, base_url=base_url, timeout=360.0)
    raise ValueError(f"未知的 MCP 工具：{name}")


def handle_jsonrpc(msg: dict[str, Any], *, base_url: str = DEFAULT_API_BASE) -> dict[str, Any] | None:
    """处理单条 MCP JSON-RPC 2.0 请求，返回响应 dict（notification 返回 None）。"""
    method = msg.get("method")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "notifications/initialized" or (req_id is None and str(method or "").startswith("notifications/")):
        return None

    try:
        if method == "initialize":
            client_proto = str(params.get("protocolVersion") or "2024-11-05")
            result = {
                "protocolVersion": client_proto,
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "yingxu-studio", "version": __version__},
                "instructions": SERVER_INSTRUCTIONS,
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            tname = str(params.get("name") or "")
            targs = params.get("arguments") or {}
            try:
                out = dispatch_tool(tname, targs, base_url=base_url)
                result = {
                    "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}],
                    "isError": False,
                }
            except Exception as exc:
                result = {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                }
        elif method == "resources/list":
            result = {
                "resources": [
                    {
                        "uri": "yingxu-studio://status",
                        "name": "映序工坊 Live Status & KPIs",
                        "description": "当前唯一在制产品、SOP 进度、每周 KPI 与 30 天触达目标",
                        "mimeType": "application/json",
                    },
                    {
                        "uri": "yingxu-studio://workflows",
                        "name": "映序工坊 SOP Workflow Templates",
                        "description": "3 套标准内容生产 SOP 模板与人机分工规则",
                        "mimeType": "application/json",
                    },
                ]
            }
        elif method == "resources/read":
            uri = str(params.get("uri") or "")
            if uri == "yingxu-studio://status":
                data = _call_backend("GET", "/api/workflow/status", base_url=base_url, timeout=20.0)
            elif uri == "yingxu-studio://workflows":
                data = _call_backend("GET", "/api/workflow/templates", base_url=base_url, timeout=15.0)
            else:
                raise ValueError(f"未知资源 URI：{uri}")
            result = {
                "contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(data, ensure_ascii=False, indent=2)}]
            }
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as exc:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32603, "message": str(exc)},
        }


def run_stdio_server(base_url: str = DEFAULT_API_BASE) -> None:
    """运行标准 MCP stdio 服务（兼容 newline-delimited JSON）。"""
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle_jsonrpc(msg, base_url=base_url)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


def get_mcp_client_config(base_url: str = DEFAULT_API_BASE) -> dict[str, Any]:
    """生成可直接写入 Antigravity / Claude Code / Codex 的标准 MCP 配置片段。"""
    pkg_root = Path(__file__).resolve().parent.parent
    py_exec = sys.executable or "python3"
    if Path(py_exec).name.lower() == "pythonw.exe":
        py_exec = str(Path(py_exec).with_name("python.exe"))
    entry = {
        "command": py_exec,
        "args": ["-m", "yingxu_studio.mcp_server"],
        "env": {
            "PYTHONPATH": str(pkg_root),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "YINGXU_DESKTOP_CLIENT": os.environ.get("YINGXU_DESKTOP", "0"),
            **({"YINGXU_STUDIO_DATA": os.environ["YINGXU_STUDIO_DATA"]} if os.environ.get("YINGXU_STUDIO_DATA") else {}),
            "YINGXU_STUDIO_URL": base_url,
        },
    }
    return {
        "serverName": "yingxu-studio",
        "entry": entry,
        "jsonSnippet": json.dumps({"mcpServers": {"yingxu-studio": entry}}, ensure_ascii=False, indent=2),
        "tomlSnippet": (
            '[mcp_servers.yingxu-studio]\n'
            f'command = {json.dumps(py_exec, ensure_ascii=False)}\n'
            'args = ["-m", "yingxu_studio.mcp_server"]\n'
            "env = { " + ", ".join(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in entry["env"].items()) + " }\n"
        ),
        "toolsCount": len(TOOLS),
        "tools": [{"name": t["name"], "description": t["description"]} for t in TOOLS],
    }


def install_mcp_config(target: str, *, base_url: str = DEFAULT_API_BASE) -> dict[str, Any]:
    """安全合并写入本机 Claude Code / Antigravity / Codex 的 MCP 配置文件（不覆盖其他已配服务）。"""
    cfg = get_mcp_client_config(base_url=base_url)
    entry = cfg["entry"]
    tgt = (target or "").strip().lower()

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
                existing = json.loads(p.read_text(encoding="utf-8"))
            except Exception as exc:
                raise ValueError(f"无法解析原配置，保留原文件 {p}") from exc
        servers = existing.get("mcpServers")
        if not isinstance(servers, dict):
            servers = {}
        servers["yingxu-studio"] = entry
        existing["mcpServers"] = servers
        p.write_text(json.dumps(existing, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"ok": True, "target": tgt, "path": str(p), "server": "yingxu-studio"}

    if tgt == "codex":
        p = Path.home() / ".codex" / "config.toml"
        p.parent.mkdir(parents=True, exist_ok=True)
        txt = p.read_text(encoding="utf-8") if p.is_file() else ""
        block = cfg["tomlSnippet"]
        if "[mcp_servers.yingxu-studio]" in txt:
            import re
            txt = re.sub(r"\[mcp_servers\.yingxu-studio\][\s\S]*?(?=\n\[|\Z)", lambda _: block.strip(), txt)
        else:
            txt = (txt.rstrip() + "\n\n" + block) if txt.strip() else block
        p.write_text(txt, encoding="utf-8")
        return {"ok": True, "target": "codex", "path": str(p), "server": "yingxu-studio"}

    raise ValueError(f"不支持的客户端类型：{target}（可选：antigravity / claude / codex / cursor）")


if __name__ == "__main__":
    run_stdio_server()

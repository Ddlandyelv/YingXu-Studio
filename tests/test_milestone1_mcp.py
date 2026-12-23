"""Milestone 1 测试：SOP 状态机 + SSE Live Canvas 事件总线 + 标准 MCP Server（JSON-RPC 2.0）+ 一键安装。"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from yingxu_studio import app as app_mod, config, covers, events, mcp_server, publisher, workflow


def test_m1_workflow_sop_end_to_end_and_sse_events(tmp_path: Path, monkeypatch) -> None:
    """完整跑通 SOP：登记选题 → 接管原片（Hook+6标题+A/B-roll）→ 人类拍板（动效档位+封面想法）→ 出厂打包 → 归档清零。"""
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty"), "projectRoot": str(tmp_path / "exports"), "editEngine": "ffmpeg"})
    db_path = tmp_path / "data" / "studio.db"
    client = TestClient(app_mod.create_app(db_path))

    # 捕获 SSE 广播事件
    fired: list[dict] = []
    orig_pub = events.BUS.publish

    def _spy_publish(event_type: str, payload=None):
        ev = orig_pub(event_type, payload)
        fired.append(ev)
        return ev

    monkeypatch.setattr(events.BUS, "publish", _spy_publish)

    # 避免外部 AI 网络调用
    monkeypatch.setattr(
        workflow,
        "_analyze_edit_and_hooks",
        lambda title, tr, lines, cfg: {
            "videoStyle": "口播",
            "hookCandidates": ["前 3 秒钩子 A", "前 3 秒钩子 B", "前 3 秒钩子 C"],
            "abRollPlan": [{"ts": "00:00-00:05", "roll": "A-roll", "note": "口播开场"}],
        },
    )
    monkeypatch.setattr(
        publisher,
        "generate_title_candidates",
        lambda conn, ep_id, transcript="", cfg=None: {
            "ok": True,
            "candidates": [
                {"motive": "反差", "title": "候选标题 1：反差切口", "reason": "强反差", "cover_text": "反差大字"},
                {"motive": "结果", "title": "候选标题 2：结果切口", "reason": "直接给结果", "cover_text": "结果大字"},
            ],
        },
    )
    monkeypatch.setattr(
        covers,
        "generate_episode_covers",
        lambda conn, ep_id, mode="local", headline="", cfg=None: {"ok": True, "headline": headline},
    )
    monkeypatch.setattr(
        publisher,
        "localize_episode_copy",
        lambda conn, ep_id, cfg=None: {"ok": True, "localized": 7},
    )

    # 1. 初始状态：3 套 SOP 模板
    tpls = client.get("/api/workflow/templates").json()["workflows"]
    assert {w["id"] for w in tpls} == {"talk_video", "screen_or_broll", "text_card"}

    # 2. 登记人自己写的选题与口播稿
    r_start = client.post("/api/workflow/start", json={
        "title": "为什么我把工具改成了主动 Agent",
        "workflow": "talk_video",
        "script": "这是我自己写的核心口播稿内容，长度超过三十个字符以便进入待开拍状态。",
    })
    assert r_start.status_code == 200
    assert r_start.json()["item"]["step"] == "shoot"
    assert any(e["type"] == "item_started" for e in fired)

    # 3. 交入原片视频 → 自动出前 3 秒 Hook 建议、A/B-roll 与 6 标题 candidates
    raw_mp4 = tmp_path / "talk_raw.mp4"
    raw_mp4.write_bytes(b"ftypmp42moov0000mdat0000")
    r_ing = client.post("/api/workflow/ingest-video", json={
        "video_path": str(raw_mp4),
        "skip_transcribe": True,
    })
    assert r_ing.status_code == 200
    ing = r_ing.json()
    assert ing["item"]["step"] == "decide"
    assert ing["item"]["awaitingHuman"] is True
    assert len(ing["hookCandidates"]) == 3
    assert len(ing["titleCandidates"]) >= 2
    assert any(e["type"] == "titles_ready" and e.get("route") == "#pub-pack" for e in fired)

    # 4. 人类拍板：选第 0 个标题 + 重动效 + 封面一句话想法
    r_dec = client.post("/api/workflow/decide", json={
        "title_index": 0,
        "hook_approved": "前 3 秒钩子 A",
        "motion_level": "heavy",
        "cover_input": "黑底白字突出 Agent 主动驾驶",
    })
    assert r_dec.status_code == 200
    dec_item = r_dec.json()["item"]
    assert dec_item["pickedTitle"] == "候选标题 1：反差切口"
    assert dec_item["motionLevel"] == "heavy"
    assert dec_item["coverInput"] == "黑底白字突出 Agent 主动驾驶"
    assert dec_item["step"] == "produce"

    # 5. 跳过转写且没有剪辑时间轴时，不能把原片当成成片。
    failed = client.post("/api/workflow/produce", json={})
    assert failed.status_code == 400
    assert "时间轴" in failed.json()["detail"]
    assert client.get("/api/workflow/status").json()["activeItem"]["step"] == "produce"
    assert not any(e["type"] == "package_ready" for e in fired)
    # 此用例模拟的是外部剪辑工具已完成导出，真实 FFmpeg 出片另有集成测试。
    exported = tmp_path / "完成版.mp4"
    exported.write_bytes(b"ftypmp42moov1111mdat2222")
    monkeypatch.setattr(workflow.cutter, "probe_video", lambda path, **kw: {"duration": 4.0})
    r_prod = client.post("/api/workflow/produce", json={"output_video_path": str(exported)})
    assert r_prod.status_code == 200
    assert r_prod.json()["episode"]["videoPath"] == str(exported)
    assert r_prod.json()["item"]["step"] == "approve_publish"
    assert any(e["type"] == "package_ready" for e in fired)

    # 6. 归档清零 → 回到 Clean Slate
    r_clr = client.post("/api/workflow/clear", json={"action": "done"})
    assert r_clr.status_code == 200
    assert r_clr.json()["status"]["activeItem"] is None


def test_m1_mcp_jsonrpc_protocol_and_installer(tmp_path: Path, monkeypatch) -> None:
    """标准 MCP JSON-RPC 2.0 协议握手、工具列表、资源列表，以及安全合并写入外部客户端配置。"""
    # 1. initialize
    r_init = mcp_server.handle_jsonrpc({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "test"}},
    })
    assert r_init is not None
    assert r_init["result"]["serverInfo"]["name"] == "yingxu-studio"
    assert "严禁替用户挑题或代写初稿" in r_init["result"]["instructions"]

    # 2. notifications/initialized 返回 None
    assert mcp_server.handle_jsonrpc({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    # 3. tools/list 返回至少 11 个工具（含 Editroom 回流）
    r_tools = mcp_server.handle_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    t_names = {t["name"] for t in r_tools["result"]["tools"]}
    assert "studio_get_status" in t_names
    assert "studio_ingest_video" in t_names
    assert "studio_apply_decisions" in t_names
    assert "studio_produce_package" in t_names
    assert "studio_sync_editroom_export" in t_names
    assert "studio_prepare_publish" in t_names
    assert len(t_names) >= 11

    # 4. resources/list
    r_res = mcp_server.handle_jsonrpc({"jsonrpc": "2.0", "id": 3, "method": "resources/list"})
    uris = {x["uri"] for x in r_res["result"]["resources"]}
    assert uris == {"yingxu-studio://status", "yingxu-studio://workflows"}

    # 5. 安全合并安装到模拟 HOME（绝不覆盖已有的其他 MCP server）
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    agy_cfg = tmp_path / ".gemini" / "antigravity" / "mcp_config.json"
    agy_cfg.parent.mkdir(parents=True, exist_ok=True)
    agy_cfg.write_text(json.dumps({"mcpServers": {"other-tool": {"command": "echo"}}}), encoding="utf-8")

    inst_agy = mcp_server.install_mcp_config("antigravity")
    assert inst_agy["ok"] is True
    saved = json.loads(agy_cfg.read_text(encoding="utf-8"))
    assert "other-tool" in saved["mcpServers"]
    assert saved["mcpServers"]["yingxu-studio"]["args"] == ["-m", "yingxu_studio.mcp_server"]

    inst_codex = mcp_server.install_mcp_config("codex")
    assert inst_codex["ok"] is True
    codex_txt = (tmp_path / ".codex" / "config.toml").read_text(encoding="utf-8")
    assert "[mcp_servers.yingxu-studio]" in codex_txt

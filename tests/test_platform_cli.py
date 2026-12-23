"""统一官方平台 CLI 适配器层（CLI 优先 → Chrome CDP 自动回退）与抖音 `douyin-open-cli` 适配器测试。"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from yingxu_studio import app as app_mod, config, db, mcp_server, metrics, platform_cli, platforms, publisher


def _setup_episode(tmp_path: Path, monkeypatch) -> tuple[Any, int, Path, Path]:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty"), "platformTransportMode": "cli_first"})
    conn = db.connect(tmp_path / "data" / "studio.db")
    db.init_db(conn)
    vid = tmp_path / "demo.mp4"
    vid.write_bytes(b"ftypmp42moov0000mdat1234567890")
    cov = tmp_path / "cover_v.png"
    cov.write_bytes(b"\x89PNG_COVER_VERTICAL")
    ts = db.now_iso()
    pj = {"title": "抖音官方 CLI 实测", "description": "用官方接口上传视频和封面", "tags": ["AI", "一人公司"], "platforms": {}}
    cur = conn.execute(
        """INSERT INTO publish_episodes(episode, nick, title, campaign, schedule, video_path, cover_v_path, cover_h_path, publish_json, created_at, updated_at)
           VALUES (108, 'CLI测试', '抖音官方 CLI 实测', 'ep108', '', ?, ?, '', ?, ?, ?)""",
        (str(vid), str(cov), json.dumps(pj, ensure_ascii=False), ts, ts),
    )
    ep_id = int(cur.lastrowid)
    for pid in ("douyin", "xhs"):
        conn.execute(
            "INSERT INTO publish_tasks(episode_id, platform, state, detail, url, screenshot_path, metrics_json, updated_at) VALUES (?,?,'planned','待填','','','{}',?)",
            (ep_id, pid, ts),
        )
    conn.commit()
    return conn, ep_id, vid, cov


def test_transport_resolution_cli_first_and_cdp_fallback(monkeypatch) -> None:
    ad = platform_cli.get_adapter("douyin")
    assert ad is not None

    # 1. 已授权 → 通用/作品优先 official_cli；已下线的投稿/粉丝/评论按能力矩阵自动回退 cdp；无 CLI 平台（xhs）→ cdp
    monkeypatch.setattr(ad, "status", lambda: {"platform": "douyin", "cliName": "douyin-open-cli", "installed": True, "loggedIn": True, "ready": True, "openId": "open_123", "hint": "就绪"})
    assert platform_cli.resolve_transport("douyin", {"platformTransportMode": "cli_first"})["transport"] == "official_cli"
    assert platform_cli.resolve_transport("douyin", {"platformTransportMode": "cli_first"}, capability="works")["transport"] == "official_cli"
    assert platform_cli.resolve_transport("douyin", {"platformTransportMode": "cli_first"}, capability="avatar")["transport"] == "official_cli"
    assert platform_cli.resolve_transport("douyin", {"platformTransportMode": "cli_first"}, capability="publish")["transport"] == "cdp"
    assert platform_cli.resolve_transport("douyin", {"platformTransportMode": "cli_first"}, capability="followers")["transport"] == "cdp"
    assert platform_cli.resolve_transport("douyin", {"platformTransportMode": "cli_first"}, capability="comments")["transport"] == "cdp"
    assert platform_cli.resolve_transport("xhs", {"platformTransportMode": "cli_first"})["transport"] == "cdp"

    # 2. 用户强制 cdp_only → 回退 cdp
    assert platform_cli.resolve_transport("douyin", {"platformTransportMode": "cdp_only"})["transport"] == "cdp"

    # 3. 官方 CLI 未扫码授权 → 自动平滑回退 Chrome CDP
    monkeypatch.setattr(ad, "status", lambda: {"platform": "douyin", "cliName": "douyin-open-cli", "installed": True, "loggedIn": False, "ready": False, "openId": "", "hint": "未扫码"})
    tr = platform_cli.resolve_transport("douyin", {"platformTransportMode": "cli_first"})
    assert tr["transport"] == "cdp"
    assert tr["cliInstalled"] is True


def test_douyin_cli_prepare_commit_safety_gate_and_id_reuse(tmp_path: Path, monkeypatch) -> None:
    conn, ep_id, vid, cov = _setup_episode(tmp_path, monkeypatch)
    ad = platform_cli.get_adapter("douyin")
    assert ad is not None
    # 模拟支持 publish 能力的适配器，验证通用官方 CLI 投稿安全门禁与 ID 复用链路
    monkeypatch.setattr(ad, "capabilities", {**ad.capabilities, "publish": True})

    monkeypatch.setattr(ad, "status", lambda: {
        "platform": "douyin",
        "cliName": "douyin-open-cli",
        "displayName": "抖音官方 CLI",
        "installed": True,
        "binary": "/usr/local/bin/douyin-open-cli",
        "version": "1.0.3",
        "loggedIn": True,
        "ready": True,
        "openId": "open_park_999",
        "hint": "就绪",
    })

    calls: list[list[str]] = []

    def _fake_run(args: list[str], *, timeout_s: float = 30.0):
        calls.append(list(args))
        if args[:2] == ["video", "publish"] and "--dry-run" in args:
            return 0, {"ok": True}, ""
        if args[:2] == ["video", "upload"]:
            return 0, {"ok": True, "data": {"video": {"video_id": "v_enc_001"}}}, ""
        if args[:2] == ["video", "upload-image"]:
            return 0, {"ok": True, "data": {"image": {"image_id": "img_cov_001", "width": 1080, "height": 1920}}}, ""
        if args[:2] == ["video", "publish"] and "--yes" in args:
            # 校验传给 --data @FILE 的 JSON 确实含 video_id、custom_cover_image_url 与 text
            data_idx = args.index("--data") + 1
            data_arg = args[data_idx]
            assert data_arg.startswith("@")
            body = json.loads(Path(data_arg[1:]).read_text(encoding="utf-8"))
            assert body["video_id"] == "v_enc_001"
            assert body["custom_cover_image_url"] == "img_cov_001"
            assert "抖音官方 CLI 实测" in body["text"]
            assert "#AI" in body["text"]
            return 0, {"ok": True, "data": {"item_id": "744001234567890", "share_url": "https://www.douyin.com/video/744001234567890"}}, ""
        return 1, {"ok": False}, "unexpected"

    monkeypatch.setattr(ad, "run_cmd", _fake_run)

    # 1. fill_platform 走官方 CLI 预检：绝不触发上传或发布，停在 awaiting_user
    prep = asyncio.run(publisher.fill_platform(conn, ep_id, "douyin", cfg={"platformTransportMode": "cli_first"}))
    assert prep["ok"] is True
    assert prep["transport"] == "official_cli"
    assert prep["state"] == "awaiting_user"
    assert prep["dryRunOk"] is True
    assert not any("--yes" in c for c in calls)

    # 2. 未确认（confirmed=False）调用 commit_cli_publish 必须硬拦截
    with pytest.raises(ValueError, match="安全拦截"):
        publisher.commit_cli_publish(conn, ep_id, "douyin", confirmed=False)

    # 3. 用户明确确认（confirmed=True）→ 依次上传视频 + 上传封面 + 官方投稿
    committed = publisher.commit_cli_publish(conn, ep_id, "douyin", confirmed=True, private_status=0)
    assert committed["ok"] is True
    assert committed["state"] == "published"
    assert committed["videoId"] == "v_enc_001"
    assert committed["imageId"] == "img_cov_001"
    assert committed["shareUrl"] == "https://www.douyin.com/video/744001234567890"
    assert any(c[:2] == ["video", "upload"] for c in calls)
    assert any(c[:2] == ["video", "upload-image"] for c in calls)
    assert any(c[:2] == ["video", "publish"] and "--yes" in c for c in calls)


def test_cli_first_followers_and_works_collection_without_chrome(tmp_path: Path, monkeypatch) -> None:
    """验证官方 CLI 就绪时，抖音粉丝与作品采数直走官方 CLI，完全不拉起 Chrome。"""
    conn, _, _, _ = _setup_episode(tmp_path, monkeypatch)
    ad = platform_cli.get_adapter("douyin")
    assert ad is not None
    monkeypatch.setattr(ad, "capabilities", {**ad.capabilities, "followers": True, "works": True})
    monkeypatch.setattr(ad, "status", lambda: {"platform": "douyin", "cliName": "douyin-open-cli", "installed": True, "loggedIn": True, "ready": True, "openId": "o1", "hint": "就绪"})
    monkeypatch.setattr(ad, "collect_followers", lambda: {"total": 10588, "source": "official_cli", "note": "实测"})
    monkeypatch.setattr(ad, "collect_works", lambda count=20: [
        {"work_id": "74400999", "title": "CLI 实测新作品", "published_at": "2026-12-04", "views": 32000, "likes": 1200, "comments": 88, "favorites": 600, "shares": 90, "url": "https://www.douyin.com/video/74400999"}
    ])

    # 如果代码试图拉起 Chrome 则直接报错，证明纯 CLI 通道零依赖 Chrome
    from yingxu_studio import cdp
    monkeypatch.setattr(cdp, "ensure_chrome", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("不应拉起 Chrome")))

    res_f = asyncio.run(platforms.collect_followers(["douyin"], conn, cfg={"platformTransportMode": "cli_first"}))
    assert res_f["collected"] == 1
    assert res_f["results"]["douyin"]["transport"] == "official_cli"
    assert res_f["results"]["douyin"]["total"] == 10588

    res_w = asyncio.run(metrics.collect_all_works(conn, cfg={"platformTransportMode": "cli_first"}, target_platforms=["douyin"]))
    assert res_w["collected"] == 1
    assert res_w["platforms"]["douyin"]["transport"] == "official_cli"


def test_cli_adapters_api_and_mcp_registration(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty")})
    client = TestClient(app_mod.create_app(tmp_path / "data" / "studio.db", start_proactive=False))

    r = client.get("/api/cli-adapters")
    assert r.status_code == 200
    body = r.json()
    assert body["mode"] == "cli_first"
    assert "douyin" in body["adapters"]
    assert "douyin" in body["transports"]

    tlist = mcp_server.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = {t["name"] for t in tlist["result"]["tools"]}
    assert "studio_cli_adapters_status" in names
    assert "studio_commit_cli_publish" in names

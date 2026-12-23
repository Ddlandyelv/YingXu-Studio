"""Milestone 2 主动性引擎测试：静默时段护栏 + 原片目录稳定性监听 + 24h/72h 爆款信号 + KPI 节拍 + 首页收件箱 & MCP。"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from yingxu_studio import app as app_mod, config, db, mcp_server, proactive, workflow


def test_m2_quiet_hours_and_notification_gating() -> None:
    cfg = {"proactiveQuietStart": "17:30", "proactiveQuietEnd": "11:00", "proactiveNotifyMac": True}
    # 跨零点静默窗口：17:30 -> 次日 11:00 均静默，11:00–17:29 允许通知
    assert proactive.is_quiet_hours(cfg, now=datetime(2026, 12, 4, 0, 5)) is True
    assert proactive.is_quiet_hours(cfg, now=datetime(2026, 12, 4, 10, 59)) is True
    assert proactive.is_quiet_hours(cfg, now=datetime(2026, 12, 4, 17, 30)) is True
    assert proactive.is_quiet_hours(cfg, now=datetime(2026, 12, 4, 11, 0)) is False
    assert proactive.is_quiet_hours(cfg, now=datetime(2026, 12, 4, 14, 30)) is False

    # 静默时段严禁发 macOS 通知或飞书
    res = proactive.send_notifications("测试", "内容", cfg, now=datetime(2026, 12, 4, 0, 10))
    assert res["quietBlocked"] is True
    assert res["macSent"] is False
    assert res["feishuSent"] is False


def test_m2_folder_watcher_stability_dedup_and_busy_queue(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    watch_dir = tmp_path / "inbox_videos"
    watch_dir.mkdir()
    cfg = config.save_config({
        "obsidianPath": str(tmp_path / "empty"),
        "watchEnabled": True,
        "watchDir": str(watch_dir),
        "proactiveQuietStart": "17:30",
        "proactiveQuietEnd": "11:00",
    })
    conn = db.connect(tmp_path / "data" / "studio.db")
    db.init_db(conn)

    # 1. 丢入新视频，首次扫描处于稳定性观察期（防 AirDrop 半截拷入）
    v1 = watch_dir / "ep_new_talk.mp4"
    v1.write_bytes(b"ftypmp42moov0000mdat12345678")
    tracker: dict = {}
    calls: list[str] = []

    def _fake_ingest(c, *, video_path: str, cfg=None):
        calls.append(video_path)
        workflow.start_item(c, title="自动接管测试", workflow="talk_video")
        return {"ok": True, "item": {"episodeId": 1}, "hookCandidates": ["H1", "H2", "H3"], "titleCandidates": [{"title": "T1"}] * 6}

    r_wait = proactive.scan_watch_folder_once(conn, cfg, stability_tracker=tracker, stable_sec=10.0, ingest_fn=_fake_ingest, notify=False)
    assert r_wait["pendingStable"] == ["ep_new_talk.mp4"]
    assert calls == []

    # 2. 稳定后再次扫描 → 流水线空闲时自动 ingest 并写入高优收件箱卡片
    r_ing = proactive.scan_watch_folder_once(conn, cfg, stability_tracker=tracker, stable_sec=0.0, ingest_fn=_fake_ingest, notify=False)
    assert len(r_ing["ingested"]) == 1
    assert calls == [str(v1)]
    inbox = proactive.list_inbox(conn)
    assert len(inbox) == 1
    assert inbox[0]["kind"] == "raw_video"
    assert inbox[0]["route"] == "#pub-pack"

    # 3. 同一文件再次扫描 → 去重跳过，不重复入库
    r_dup = proactive.scan_watch_folder_once(conn, cfg, stability_tracker=tracker, stable_sec=0.0, ingest_fn=_fake_ingest, notify=False)
    assert r_dup["ingested"] == [] and r_dup["queued"] == []

    # 4. 流水线已有在制项时再丢入第 2 个原片 → 不覆盖在制项，只入队收件箱
    v2 = watch_dir / "ep_second_talk.mov"
    v2.write_bytes(b"ftypqt00moov0000mdat99999999")
    r_q = proactive.scan_watch_folder_once(conn, cfg, stability_tracker=tracker, stable_sec=0.0, ingest_fn=_fake_ingest, notify=False)
    assert len(r_q["queued"]) == 1
    assert len(calls) == 1  # 未覆盖当前在制项
    assert len(proactive.list_inbox(conn)) == 2


def test_m2_viral_24h_72h_signals_kpi_inbox_api_and_mcp(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    watch_dir = tmp_path / "watch"
    config.save_config({
        "obsidianPath": str(tmp_path / "empty"),
        "watchDir": str(watch_dir),
        "weeklyVideoGoal": 3,
        "viralMultiplier": 1.8,
        "proactiveQuietStart": "17:30",
        "proactiveQuietEnd": "11:00",
    })
    db_path = tmp_path / "data" / "studio.db"
    client = TestClient(app_mod.create_app(db_path, start_proactive=False))

    # 写入历史基线作品（中位数约 10,000）+ 一条 24h 内 45,000 播放的爆款作品
    conn = db.connect(db_path)
    ts = db.now_iso()
    now = datetime(2026, 12, 4, 12, 0)
    old_day = (now - timedelta(days=20)).strftime("%Y-%m-%d")
    recent_day = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    for wid, title, pub, views in [
        ("w1", "历史作品 A", old_day, 8000),
        ("w2", "历史作品 B", old_day, 10000),
        ("w3", "历史作品 C", old_day, 12000),
        ("w_viral", "AI 一人公司真杠杆复盘", recent_day, 45000),
    ]:
        conn.execute(
            """INSERT INTO platform_works(platform, work_id, title, published_at, views, likes, comments, favorites, shares, url, collected_at)
               VALUES ('douyin', ?, ?, ?, ?, 1200, 90, 600, 150, 'https://example.com', ?)""",
            (wid, title, pub, views, ts),
        )
    conn.commit()

    # 触发巡检（不发真实系统通知）
    sig = proactive.scan_signals_once(conn, config.load_config(), now=now, notify=False)
    assert sig["ok"] is True
    kinds = {it["kind"] for it in sig["created"]}
    assert "viral_signal" in kinds

    # 通过 REST API 读取并确认已处理
    r_list = client.get("/api/inbox")
    assert r_list.status_code == 200
    items = r_list.json()["items"]
    viral = next(it for it in items if it["kind"] == "viral_signal")
    assert "AI 一人公司真杠杆复盘" in viral["title"]

    r_ack = client.post(f"/api/inbox/{viral['id']}/ack", json={"status": "done"})
    assert r_ack.status_code == 200
    assert r_ack.json()["item"]["status"] == "done"

    # 再次扫描：已处理项因 dedup_key 去重绝不重复弹窗
    sig2 = proactive.scan_signals_once(conn, config.load_config(), now=now, notify=False)
    assert not any(it["kind"] == "viral_signal" for it in sig2["created"])

    # 验证 MCP 新工具注册齐全（13 个工具）
    tlist = mcp_server.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = {t["name"] for t in tlist["result"]["tools"]}
    assert "studio_get_inbox" in names
    assert "studio_scan_proactive" in names
    assert len(names) >= 13

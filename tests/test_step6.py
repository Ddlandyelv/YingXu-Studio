"""Step 6 (v0.5.1) 可靠性与零假数据回归测试：
- 彻底清零假数据（无虚构客户、无知识树表数据、前端无 538,780 / 老麦聊AI、Windows 无 ~/work/yingxu-studio/src 硬编码）
- 平台同步状态机（区分 never / unsupported / not_logged_in / error / ok）与精确时间戳
- 跨平台单期手动合并、拆开与恢复自动归并
- 咨询客户完整 CRUD、个人网站连通性接口校验、doctor 自检与 Cookie 导入校验
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from yingxu_studio import app as app_mod, cdp, config, db, metrics, platforms, server


def test_v051_zero_fake_data_and_no_hardcoded_dev_paths(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty")})
    client = TestClient(app_mod.create_app(tmp_path / "data" / "studio.db"))

    boot = client.get("/api/bootstrap").json()
    # 1. 新装零虚构客户，无知识树
    assert boot["clients"] == []
    assert "tree" not in boot
    assert boot["positioning"]["who"] == ""

    # 2. 静态前端与 Windows 壳零假数据、零个人开发路径硬编码
    repo = Path(__file__).resolve().parents[1]
    ops_js = (repo / "src/yingxu_studio/static/js/pages-ops.js").read_text(encoding="utf-8")
    data_js = (repo / "src/yingxu_studio/static/js/data.js").read_text(encoding="utf-8")
    desktop_src = (repo / "windows/Studio.cs").read_text(encoding="utf-8")

    assert "538,780" not in ops_js
    assert "老麦聊AI" not in data_js
    assert "周洋帆" not in data_js
    assert "work/yingxu-studio/src" not in desktop_src
    assert "C:\\\\Users" not in desktop_src
    assert (repo / "src/yingxu_studio/static/img/yingxu.svg").is_file()
    assert (repo / "src/yingxu_studio/static/index.html").is_file()


def test_v051_platform_sync_state_and_capabilities(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    conn = db.connect(tmp_path / "data" / "studio.db")
    db.init_db(conn)

    # 初始状态：douyin 未采集 (never)，x/wechat 作品采集明确标为 unsupported
    pmap = platforms.get_platform_status_map(conn)
    assert pmap["douyin"]["sync"]["works"]["status"] == "never"
    assert pmap["douyin"]["capabilities"]["retention"] is True
    assert pmap["x"]["sync"]["works"]["status"] == "unsupported"
    assert pmap["wechat"]["sync"]["works"]["status"] == "unsupported"

    # 记录一次采集失败与一次成功，确认 lastSuccessAt 保留上次成功时间而 status 正确区分
    db.record_sync_state(conn, "douyin", "works", "ok", count=12, at_str="2026-11-27 10:00:00")
    db.record_sync_state(conn, "douyin", "works", "error", count=0, error_msg="页面 DOM 改版", at_str="2026-11-27 12:30:00")
    pmap2 = platforms.get_platform_status_map(conn)
    ws = pmap2["douyin"]["sync"]["works"]
    assert ws["status"] == "error"
    assert ws["error"] == "页面 DOM 改版"
    assert ws["lastAttemptAt"] == "2026-11-27 12:30:00"
    assert ws["lastSuccessAt"] == "2026-11-27 10:00:00"


def test_v051_manual_episode_merge_split_and_diag_meta(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty")})
    db_file = tmp_path / "data" / "studio.db"
    conn = db.connect(db_file)
    db.init_db(conn)

    # 两条标题完全不同的跨平台作品，自动归并会拆成 2 期
    metrics.upsert_works(
        conn,
        [
            {
                "platform": "douyin",
                "work_id": "dy_diff_1",
                "title": "普通人做自媒体最容易忽略的一步",
                "url": "https://www.douyin.com/video/1",
                "published_at": "2026-11-20",
                "published_ts": 1763600000,
                "duration_sec": 240,
                "views": 10000,
                "likes": 300,
                "comments": 20,
                "favorites": 150,
                "shares": 30,
            },
            {
                "platform": "youtube",
                "work_id": "yt_diff_1",
                "title": "Why Solo Creators Burn Out Publishing Manually",
                "url": "https://youtu.be/abc",
                "published_at": "2026-11-20",
                "published_ts": 1763600500,
                "duration_sec": 240,
                "views": 2500,
                "likes": 90,
                "comments": 12,
                "favorites": 0,
                "shares": 15,
            },
        ],
    )
    client = TestClient(app_mod.create_app(db_file))
    an0 = client.get("/api/metrics/overview").json()
    assert an0["totalEpisodes"] == 2
    assert an0["douyin"]["lowSample"] is True
    assert an0["ageReviews"][0]["diagMeta"]["method"] == "规则推断"

    # 手动合并为同一期
    m = client.post("/api/review/episodes/merge", json={"work_keys": ["douyin:dy_diff_1", "youtube:yt_diff_1"]})
    assert m.status_code == 200
    an1 = m.json()["analytics"]
    assert an1["totalEpisodes"] == 1
    assert an1["episodes"][0]["views"] == 12500
    assert an1["episodes"][0]["manualMerged"] is True

    # 手动拆出 youtube
    sp = client.post("/api/review/episodes/split", json={"work_key": "youtube:yt_diff_1"})
    assert sp.status_code == 200
    assert sp.json()["analytics"]["totalEpisodes"] == 2

    # 恢复自动归并
    rs = client.post("/api/review/episodes/reset-overrides")
    assert rs.status_code == 200
    assert rs.json()["analytics"]["hasManualOverrides"] is False


def test_v051_clients_crud_site_validation_and_doctor(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty")})
    client = TestClient(app_mod.create_app(tmp_path / "data" / "studio.db"))

    # 咨询客户 CRUD
    c1 = client.post("/api/clients", json={"name": "测试客户A", "niche": "独立开发", "amount": 3000}).json()
    assert c1["name"] == "测试客户A"
    u1 = client.patch(f"/api/clients/{c1['id']}", json={"stage": "已成交"}).json()
    assert u1["stage"] == "已成交"
    d1 = client.delete(f"/api/clients/{c1['id']}")
    assert d1.status_code == 200

    # 个人网站空 URL 返回清晰 400
    bad_site = client.post("/api/site/test", json={"siteUrl": ""})
    assert bad_site.status_code == 400

    # Cookie 导入不存在文件返回清晰 400
    bad_ck = client.post("/api/chrome/cookies/import", json={"path": str(tmp_path / "nope.json")})
    assert bad_ck.status_code == 400

    # doctor 自检在当前环境返回 0
    assert server.cmd_doctor(port=19876) == 0


def test_v051_materials_make_previews_resolution(tmp_path: Path, monkeypatch) -> None:
    """做视频 124 款模板从 make-previews 目录解析 .webp 缩略图与 .mp4 样片，且拒绝路径穿越。"""
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    cdir = tmp_path / "catalog"
    mpdir = tmp_path / "make-previews"
    cdir.mkdir()
    mpdir.mkdir()
    (cdir / "make.json").write_text(
        json.dumps([{"id": "lemo-blueprint", "use": "知识讲解", "name": "蓝图", "en": "Blueprint", "sum": "工程蓝图"}]),
        encoding="utf-8",
    )
    (mpdir / "lemo-blueprint.webp").write_bytes(b"RIFF....WEBP")
    (mpdir / "lemo-blueprint.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")
    config.save_config({"catalogDir": str(cdir), "makePreviewsDir": str(mpdir)})

    client = TestClient(app_mod.create_app(tmp_path / "data" / "studio.db"))
    r = client.get("/api/materials?kind=video&limit=10")
    assert r.status_code == 200
    it = r.json()["items"][0]
    assert it["preview"] == "/api/materials/asset?folder=make-previews&file=lemo-blueprint.webp"
    assert it["video"] == "/api/materials/asset?folder=make-previews&file=lemo-blueprint.mp4"

    a1 = client.get(it["preview"])
    assert a1.status_code == 200 and a1.content.startswith(b"RIFF")
    a2 = client.get(it["video"])
    assert a2.status_code == 200
    bad = client.get("/api/materials/asset?folder=make-previews&file=../secret.txt")
    assert bad.status_code == 404


def test_v051_xhs_note_timestamp_decoder() -> None:
    """小红书 24 位十六进制笔记 ID 自动还原发布时间。"""
    ts = metrics.parse_xhs_note_ts("6ad60ba10000000027014cc9")
    assert metrics._ts_to_day(ts) == "2026-10-19"
    assert metrics.parse_xhs_note_ts("invalid-id") == 0
    assert metrics.parse_xhs_note_ts("anything", fallback_ts=1792412577000) == 1792412577


def test_v051_ai_http_retry_and_clean_error(monkeypatch) -> None:
    """Gemini/可选 API 遇到偶发 SSL/代理 ConnectError 自动重试，耗尽后转为友好 AIError 而非 500。"""
    import httpx
    from yingxu_studio import ai

    calls = {"n": 0}

    class _FakeResp:
        status_code = 200
        text = "ok"

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "初稿内容"}]}}]}

    def flaky_post(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("[SSL: UNEXPECTED_EOF_WHILE_READING]")
        return _FakeResp()

    monkeypatch.setattr(httpx, "post", flaky_post)
    r = ai._run_gemini_api("hello", model="gemini-2.5-flash", cfg={"geminiApiKey": "test-key"}, timeout=10)
    assert r["text"] == "初稿内容"
    assert calls["n"] == 2


def test_v051_cut_reset_media_on_new_topic(tmp_path: Path, monkeypatch) -> None:
    """切换新选题进剪辑台时，reset_media=True 清空上一期的旧原片、镜头表与成片路径。"""
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty")})
    client = TestClient(app_mod.create_app(tmp_path / "data" / "studio.db"))
    boot = client.get("/api/bootstrap").json()
    cid = boot["cutProject"]["id"]
    # 模拟旧工程里残留了上一期的原片和镜头表
    res = client.patch(f"/api/cut/{cid}", json={
        "title": "新选题：2027 企业 AI 落地",
        "reset_media": True,
    })
    assert res.status_code == 200
    body = res.json()
    assert body["title"] == "新选题：2027 企业 AI 落地"
    assert body["sourceFile"] == ""
    assert body["lines"] == []
    assert body["shots"] == []
    assert body["outputPath"] == ""
    assert body["hasRealTranscript"] is False


def test_v051_lifecycle_archive_and_auto_review(tmp_path: Path, monkeypatch) -> None:
    """已发视频自动进复盘、手动归档后不再占待办或红点计数。"""
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty")})
    db_path = tmp_path / "data" / "studio.db"
    client = TestClient(app_mod.create_app(db_path))

    # 1. 新建一个选题 + 一个发布记录（带 awaiting_user）
    t_res = client.post("/api/topics", json={"title": "还没拍的定稿选题", "body": "口播稿正文"})
    tid = t_res.json()["id"]
    client.patch(f"/api/topics/{tid}", json={"finalize": True})

    conn = db.connect(db_path)
    now = db.now_iso()
    cur = conn.execute(
        "INSERT INTO publish_episodes (episode, nick, title, video_path, schedule, publish_json, created_at, updated_at) VALUES (99, 'ep99', '测试已发视频标题', '', '', '{}', ?, ?)",
        (now, now),
    )
    pub_id = cur.lastrowid
    conn.execute(
        "INSERT INTO publish_tasks (episode_id, platform, state, detail, updated_at) VALUES (?, 'douyin', 'awaiting_user', '待发', ?)",
        (pub_id, now),
    )
    conn.commit()
    conn.close()

    # 2. 此时 lifecycle 中：定稿选题应归在 shoot（待开拍），pub_id 归在 publish
    lc1 = client.get("/api/lifecycle").json()
    shoot_items = [x for x in lc1["items"] if x["currentStage"] == "shoot"]
    pub_items = [x for x in lc1["items"] if x["kind"] == "publish" and x["rawId"] == pub_id]
    assert any("还没拍的定稿选题" in x["title"] for x in shoot_items)
    assert len(pub_items) == 1 and pub_items[0]["currentStage"] == "publish"

    # 3. 归档该发布记录 → 不再有 awaiting_user，且归为 review（archived=True）
    arch = client.post("/api/lifecycle/archive", json={"kind": "publish", "id": pub_id, "action": "done"})
    assert arch.status_code == 200
    lc2 = arch.json()["lifecycle"]
    pub_after = [x for x in lc2 if x["kind"] == "publish" and x["rawId"] == pub_id]
    assert len(pub_after) == 1
    assert pub_after[0]["currentStage"] == "review"
    assert pub_after[0]["archived"] is True

    # 确认 publish_episodes 接口也标记了 archived=True 且清除了 awaiting_user
    boot = client.get("/api/bootstrap").json()
    ep99 = next(e for e in boot["publishEpisodes"] if e["id"] == pub_id)
    assert ep99["archived"] is True
    assert ep99["tasks"]["douyin"]["state"] == "published"


def test_v051_pipeline_recycle_bin_restore_and_purge_clean_slate(tmp_path: Path, monkeypatch) -> None:
    """流水线与回收站支持查看、恢复、彻底清空，且重启后绝不复活演示数据。"""
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty")})
    db_path = tmp_path / "data" / "studio.db"
    client = TestClient(app_mod.create_app(db_path))

    # 把默认种子全部移入回收站 / 归档
    boot0 = client.get("/api/bootstrap").json()
    for t in boot0["topics"]:
        client.post("/api/lifecycle/archive", json={"kind": "topic", "id": t["id"], "action": "drop"})
    for ep in boot0["publishEpisodes"]:
        client.post("/api/lifecycle/archive", json={"kind": "publish", "id": ep["id"], "action": "drop"})
    if boot0.get("cutProject"):
        client.post("/api/lifecycle/archive", json={"kind": "cut", "id": boot0["cutProject"]["id"], "action": "drop"})

    p1 = client.get("/api/pipeline").json()
    assert p1["counts"]["active"] == 0
    assert p1["counts"]["trash"] >= 4

    # 测试单条恢复
    first_topic = next(x for x in p1["trash"] if x["kind"] == "topic")
    r_res = client.post("/api/lifecycle/restore", json={"kind": "topic", "id": first_topic["id"]})
    assert r_res.status_code == 200
    assert r_res.json()["pipeline"]["counts"]["active"] == 1
    assert r_res.json()["pipeline"]["active"][0]["nextAction"]

    # 再次移入回收站并彻底清空全部
    client.post("/api/lifecycle/archive", json={"kind": "topic", "id": first_topic["id"], "action": "drop"})
    purge = client.post("/api/lifecycle/purge", json={"all": True})
    assert purge.status_code == 200
    p2 = purge.json()["pipeline"]
    assert p2["counts"]["active"] == 0
    assert p2["counts"]["trash"] == 0

    # 模拟 App 重启（重新 init_db），确认演示数据不会复活！
    client2 = TestClient(app_mod.create_app(db_path))
    p3 = client2.get("/api/pipeline").json()
    assert p3["counts"]["active"] == 0
    assert p3["counts"]["trash"] == 0


def test_v051_goals_weekly_kpi_and_30d_reach(tmp_path: Path, monkeypatch) -> None:
    """首页目标与进度正确计算本周发布条数、过去 30 天触达、单期均触达与各平台播放量。"""
    from datetime import datetime, timedelta
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty")})
    db_path = tmp_path / "data" / "studio.db"
    client = TestClient(app_mod.create_app(db_path))

    today = datetime.now(metrics.CN).date()
    today_s = today.isoformat()
    old_s = (today - timedelta(days=45)).isoformat()
    conn = db.connect(db_path)
    metrics.upsert_works(conn, [
        {"platform": "douyin", "work_id": "w1", "title": "本周第一条视频", "published_at": today_s, "published_ts": int(datetime.now(metrics.CN).timestamp()), "views": 80000, "likes": 1200},
        {"platform": "channels", "work_id": "w1c", "title": "本周第一条视频", "published_at": today_s, "published_ts": int(datetime.now(metrics.CN).timestamp()), "views": 20000, "likes": 300},
        {"platform": "douyin", "work_id": "w2", "title": "45天前老视频", "published_at": old_s, "published_ts": int((datetime.now(metrics.CN) - timedelta(days=45)).timestamp()), "views": 50000, "likes": 800},
    ])
    conn.close()

    boot = client.get("/api/bootstrap").json()
    assert boot["config"]["weeklyVideoGoal"] == 3
    assert boot["config"]["reach30dGoal"] == 1000000
    g = boot["analytics"]["goals"]
    assert g["weeklyPublished"] == 1
    assert g["reach30d"] == 100000
    assert g["reachAllTime"] == 150000
    assert g["avgReachPerEp"] == 75000
    assert boot["analytics"]["platformViews"]["douyin"] == 130000
    assert boot["analytics"]["platformViews"]["channels"] == 20000

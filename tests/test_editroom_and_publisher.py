"""块 A（Editroom 最后阶段桥接 + 帧对齐 editSpec）与块 B（publisher 并发调度、流式等封面、断点续传、安全守卫）测试。"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from yingxu_studio import app as app_mod, config, covers, db, editroom, mcp_server, publisher, workflow


# ── 块 A：Editroom 引擎解析、帧对齐 editSpec、最后阶段交棒与成片回流 ──

def test_editroom_spec_frame_snap_and_engine_resolution() -> None:
    assert editroom.snap_to_frame(1.01, 24.0) == 1.0
    assert editroom.snap_to_frame(2.5, 24.0) == 2.5

    spec = editroom.build_edit_spec(
        title="一人公司剪辑测试",
        video_path="/tmp/raw.mp4",
        video_info={"fps": 24, "width": 1920, "height": 1080, "duration": 20.0},
        lines=[
            {"i": 0, "s": 0.0, "e": 2.49, "text": "前 3 秒钩子"},
            {"i": 1, "s": 2.6, "e": 4.0, "text": "嗯那个说错了"},
            {"i": 2, "s": 5.01, "e": 9.99, "text": "核心干货正文"},
        ],
        drop_idx=[1],
        ab_roll_plan=[
            {"ts": "00:00-00:03", "roll": "A-roll", "note": "真人口播"},
            {"ts": "00:03-00:08", "roll": "B-roll", "note": "展示面板"},
        ],
        hook_approved="前 3 秒钩子",
        motion_level="heavy",
    )
    assert spec["sequence"]["fps"] == 24.0
    assert spec["coordinateSystem"]["unit"] == "normalized_ratio"
    assert spec["coordinateSystem"]["leftHalfCenter"] == -0.25
    assert len(spec["keepSegments"]) == 2
    assert spec["keepSegments"][0]["timelineStart"] == 0.0
    assert spec["keepSegments"][1]["timelineStart"] == spec["keepSegments"][0]["duration"]
    assert spec["overlays"][1]["track"] == "V2"
    assert len(spec["pitfallsGuard"]) >= 4

    # auto 策略矩阵
    online_probe = {"installed": True, "online": True, "endpoint": "http://127.0.0.1:47920/mcp", "appPath": "/Applications/Editroom.app", "mcpBinary": "", "hint": ""}
    offline_probe = {**online_probe, "online": False}
    assert editroom.resolve_edit_engine({"editEngine": "auto"}, motion_level="light", probe=online_probe)["engine"] == "ffmpeg"
    assert editroom.resolve_edit_engine({"editEngine": "auto"}, motion_level="medium", probe=online_probe)["engine"] == "editroom"
    assert editroom.resolve_edit_engine({"editEngine": "auto"}, motion_level="heavy", probe=offline_probe)["engine"] == "ffmpeg"
    req_off = editroom.resolve_edit_engine({"editEngine": "auto"}, requested="editroom", motion_level="medium", probe=offline_probe)
    assert req_off["engine"] == "editroom" and req_off["needsLaunch"] is True


def test_workflow_editroom_final_stage_handoff_and_export_sync(tmp_path: Path, monkeypatch) -> None:
    """验证 Editroom 仅在最后 produce 阶段介入（Spec Table 阶段不触发），导出后自动回流封面与文案。"""
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty"), "projectRoot": str(tmp_path / "exports"), "editEngine": "auto"})
    db_path = tmp_path / "data" / "studio.db"
    client = TestClient(app_mod.create_app(db_path))

    monkeypatch.setattr(
        editroom,
        "probe_editroom",
        lambda cfg=None, timeout_s=0.35: {
            "installed": True,
            "appPath": "/Applications/Editroom.app",
            "mcpBinary": "/Applications/Editroom.app/Contents/MacOS/Editroom",
            "online": True,
            "endpoint": "http://127.0.0.1:47920/mcp",
            "host": "127.0.0.1",
            "port": 47920,
            "hint": "Editroom 在线",
        },
    )
    monkeypatch.setattr(
        workflow,
        "_analyze_edit_and_hooks",
        lambda title, tr, lines, cfg: {
            "videoStyle": "口播",
            "hookCandidates": ["钩子 1", "钩子 2", "钩子 3"],
            "abRollPlan": [{"ts": "00:00-00:05", "roll": "A-roll", "note": "口播"}],
        },
    )
    monkeypatch.setattr(
        publisher,
        "generate_title_candidates",
        lambda conn, ep_id, transcript="", cfg=None: {
            "ok": True,
            "candidates": [{"motive": "结果", "title": "实测 Editroom 接通", "reason": "直接", "cover_text": "实测接通"}],
        },
    )
    cover_calls: list[str] = []
    monkeypatch.setattr(
        covers,
        "generate_episode_covers",
        lambda conn, ep_id, mode="local", headline="", cfg=None: (cover_calls.append(headline) or {"ok": True, "headline": headline}),
    )
    monkeypatch.setattr(
        publisher,
        "localize_episode_copy",
        lambda conn, ep_id, cfg=None: {"ok": True, "localized": 5},
    )

    raw_mp4 = tmp_path / "raw.mp4"
    raw_mp4.write_bytes(b"ftypmp42moov0000mdat0000")

    # 1. ingest_video：产出 editSpec，但停在 decide，绝不提前调 Editroom
    r_ing = client.post("/api/workflow/ingest-video", json={"video_path": str(raw_mp4), "title": "测试视频", "skip_transcribe": True})
    assert r_ing.status_code == 200
    ing = r_ing.json()
    assert ing["item"]["step"] == "decide"
    assert ing["editSpec"]["sourceVideo"] == str(raw_mp4.resolve())
    assert ing["status"]["editroom"]["online"] is True

    # 2. decide：选 medium 档位（auto + online → 走 Editroom）
    r_dec = client.post("/api/workflow/decide", json={
        "title_index": 0,
        "hook_approved": "钩子 1",
        "motion_level": "medium",
        "cover_input": "黑金大字",
    })
    assert r_dec.status_code == 200
    assert r_dec.json()["item"]["editSpec"]["hookApproved"] == "钩子 1"

    # 3. produce：直接无感交棒给 Editroom MCP（不跑封面，等微调导出回流）
    r_prod = client.post("/api/workflow/produce", json={})
    assert r_prod.status_code == 200
    prod = r_prod.json()
    assert prod["handoff"] == "editroom"
    assert prod["item"]["step"] == "edit_in_editroom"
    assert prod["item"]["awaitingHuman"] is True
    assert cover_calls == []

    # 4. 人类在 Editroom GUI 微调并导出成片 → 回流自动跑 映序工坊 封面与文案打包
    final_mp4 = tmp_path / "editroom_final.mp4"
    final_mp4.write_bytes(b"ftypmp42moov1111mdat2222")
    rejected = client.post("/api/workflow/sync-editroom-export", json={"output_path": str(raw_mp4)})
    assert rejected.status_code == 400
    assert client.get("/api/workflow/status").json()["activeItem"]["step"] == "edit_in_editroom"
    assert cover_calls == []
    monkeypatch.setattr(workflow.cutter, "probe_video", lambda path, **kw: {"duration": 3.0})
    r_sync = client.post("/api/workflow/sync-editroom-export", json={"output_path": str(final_mp4)})
    assert r_sync.status_code == 200
    synced = r_sync.json()
    assert synced["ok"] is True
    assert synced["item"]["step"] == "approve_publish"
    assert synced["item"]["outputPath"] == str(final_mp4.resolve())
    assert synced["episode"]["videoPath"] == str(final_mp4.resolve())
    assert cover_calls == ["黑金大字"]

    # 5. MCP 工具清单与 /api/editroom/status
    r_er = client.get("/api/editroom/status")
    assert r_er.status_code == 200
    assert r_er.json()["serverName"] == "editroom"
    tlist = mcp_server.handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    tool_names = {t["name"] for t in tlist["result"]["tools"]}
    assert "studio_sync_editroom_export" in tool_names


# ── 块 B：publisher 并发调度、流式等封面、断点续传与防误触/接管守卫 ──

def _make_test_episode(tmp_path: Path, monkeypatch) -> tuple[sqlite3.Connection, int, Path]:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty"), "projectRoot": str(tmp_path / "exports")})
    conn = db.connect(tmp_path / "data" / "studio.db")
    db.init_db(conn)
    vid = tmp_path / "ep_final.mp4"
    vid.write_bytes(b"ftypmp42moov9999mdat9999")
    ts = db.now_iso()
    cur = conn.execute(
        """INSERT INTO publish_episodes(episode, nick, title, campaign, schedule, video_path, cover_v_path, cover_h_path, publish_json, created_at, updated_at)
           VALUES (99, '测试期', '并发发布测试标题', 'ep99', '', ?, '', '', '{}', ?, ?)""",
        (str(vid), ts, ts),
    )
    ep_id = int(cur.lastrowid)
    for pid in ("douyin", "xhs", "bilibili", "youtube", "x"):
        conn.execute(
            "INSERT INTO publish_tasks(episode_id, platform, state, detail, url, screenshot_path, metrics_json, updated_at) VALUES (?,?,'planned','待填','','','{}',?)",
            (ep_id, pid, ts),
        )
    conn.commit()
    return conn, ep_id, vid


def test_publisher_checkpoint_resume_and_fingerprint_invalidation(tmp_path: Path, monkeypatch) -> None:
    conn, ep_id, vid = _make_test_episode(tmp_path, monkeypatch)
    fp1 = publisher._file_fingerprint(vid)
    publisher.save_platform_checkpoint(99, "douyin", "awaiting_user", videoFingerprint=fp1, guardArmed=True)

    cps = publisher.load_publish_checkpoints(99)
    assert cps["platforms"]["douyin"]["stage"] == "awaiting_user"

    # 指纹一致 + awaiting_user → 断点续传复用跳过
    skip, _ = publisher._should_resume_skip(cps["platforms"]["douyin"], {"state": "awaiting_user"}, video_fp=fp1)
    assert skip is True

    # 本地视频被替换后指纹变化 → 绝不复用旧草稿，必须重跑
    vid.write_bytes(b"ftypmp42moov9999mdat_new_longer_video_payload")
    fp2 = publisher._file_fingerprint(vid)
    assert fp2 != fp1
    skip2, _ = publisher._should_resume_skip(cps["platforms"]["douyin"], {"state": "awaiting_user"}, video_fp=fp2)
    assert skip2 is False

    publisher.clear_publish_checkpoints(99, "douyin")
    assert "douyin" not in publisher.load_publish_checkpoints(99)["platforms"]


def test_publisher_streaming_await_cover_per_ratio(tmp_path: Path, monkeypatch) -> None:
    """验证流式等封面：小红书（3x4）在竖图落盘瞬间即放行，无需等待 YouTube 16x9 封面！"""
    conn, ep_id, _ = _make_test_episode(tmp_path, monkeypatch)
    cover_v = tmp_path / "cover_v.png"
    cover_169 = tmp_path / "cover_169.png"

    async def _scenario() -> tuple[float, float, Path | None, Path | None]:
        t0 = time.monotonic()

        async def _produce_covers_staggered() -> None:
            await asyncio.sleep(0.12)
            cover_v.write_bytes(b"\x89PNG_VERTICAL_COVER")
            with publisher._DB_LOCK:
                conn.execute("UPDATE publish_episodes SET cover_v_path=? WHERE id=?", (str(cover_v), ep_id))
                conn.commit()
            await asyncio.sleep(0.35)
            cover_169.write_bytes(b"\x89PNG_16X9_COVER")
            with publisher._DB_LOCK:
                pj = {"cover_v_path": str(cover_v), "cover_169_path": str(cover_169)}
                conn.execute("UPDATE publish_episodes SET cover_h_path=?, publish_json=? WHERE id=?", (str(cover_169), json.dumps(pj), ep_id))
                conn.commit()

        async def _wait_one(pid: str) -> tuple[float, Path | None]:
            _, p = await publisher.await_cover_ready(conn, ep_id, pid, timeout_s=3.0, poll_s=0.05)
            return time.monotonic() - t0, p

        gen_task = asyncio.create_task(_produce_covers_staggered())
        (xhs_t, xhs_p), (yt_t, yt_p) = await asyncio.gather(_wait_one("xhs"), _wait_one("youtube"))
        await gen_task
        return xhs_t, yt_t, xhs_p, yt_p

    xhs_t, yt_t, xhs_p, yt_p = asyncio.run(_scenario())
    assert xhs_p == cover_v
    assert yt_p == cover_169
    # 小红书明显早于 YouTube 16:9 封面就绪，证明按各自画幅流式放行
    assert xhs_t < yt_t - 0.15


def test_publisher_batch_concurrency_serial_ui_lock_and_fault_isolation(tmp_path: Path, monkeypatch) -> None:
    """验证并发调度器：并行上传 + 单一串行 UI 队列互斥 + 单平台失败隔离 + 并行触发自有封面生成。"""
    conn, ep_id, _ = _make_test_episode(tmp_path, monkeypatch)

    in_upload = 0
    max_parallel_uploads = 0
    in_ui_lock = 0
    max_concurrent_ui = 0
    cover_gen_started = False

    def _fake_own_cover_gen() -> dict[str, Any]:
        nonlocal cover_gen_started
        cover_gen_started = True
        time.sleep(0.05)
        return {"ok": True, "source": "yingxu_studio_covers"}

    async def _runner(c, eid, pid, *, ui_lock, resume, await_cover, cover_wait_timeout_s) -> dict[str, Any]:
        nonlocal in_upload, max_parallel_uploads, in_ui_lock, max_concurrent_ui
        if pid == "bilibili":
            raise RuntimeError("模拟 B 站临时风控")
        # 1. 并行上传阶段（锁外）
        in_upload += 1
        max_parallel_uploads = max(max_parallel_uploads, in_upload)
        await asyncio.sleep(0.08)
        in_upload -= 1
        # 2. 串行 UI 填写阶段（锁内严禁并发）
        async with ui_lock:
            in_ui_lock += 1
            max_concurrent_ui = max(max_concurrent_ui, in_ui_lock)
            await asyncio.sleep(0.03)
            in_ui_lock -= 1
        publisher.save_platform_checkpoint(99, pid, "awaiting_user")
        return {"ok": True, "platform": pid, "state": "awaiting_user"}

    res = asyncio.run(
        publisher.fill_platforms_batch(
            conn,
            ep_id,
            ["douyin", "xhs", "bilibili", "youtube"],
            resume=True,
            await_cover=True,
            max_concurrent=4,
            cover_generator=_fake_own_cover_gen,
            platform_runner=_runner,
        )
    )
    assert cover_gen_started is True
    assert max_parallel_uploads >= 2  # 多平台真正并行上传
    assert max_concurrent_ui == 1     # UI 填写严格串行，不抢焦点
    assert res["summary"]["ready"] == 3
    assert res["summary"]["failed"] == 1
    assert res["results"]["bilibili"]["ok"] is False
    assert res["results"]["douyin"]["ok"] is True
    assert res["checkpoints"]["platforms"]["bilibili"]["stage"] == "failed"


def test_publisher_guard_and_user_takeover_abort(tmp_path: Path, monkeypatch) -> None:
    """验证 DOM 防误触保护注入、用户接管急停（blocked_takeover）与完成后释放人工点击锁。"""
    conn, ep_id, _ = _make_test_episode(tmp_path, monkeypatch)

    class FakeCDP:
        def __init__(self, *, simulate_takeover: bool = False) -> None:
            self.simulate_takeover = simulate_takeover
            self.guard_injected = False
            self.released_lock = False
            self._session_aliases: dict[str, str] = {}

        async def create_tab(self, url: str, active: bool = False) -> str:
            return "tab-1"

        async def send(self, method: str, params: dict[str, Any] | None = None, session_id: str | None = None) -> dict[str, Any]:
            return {}

        async def attach(self, tid: str) -> str:
            return "sid-1"

        async def evaluate(self, sid: str, expr: str) -> Any:
            if "location.href" in expr:
                return "https://x.com/compose/post"
            if "__psGuardInstalled" in expr:
                self.guard_injected = True
                return True
            if "__psUserTakeover" in expr:
                return self.simulate_takeover
            if "__psAutomationActive = false" in expr:
                self.released_lock = True
                return True
            return None

        async def capture_screenshot(self, sid: str, out: Path) -> None:
            out.write_bytes(b"\xff\xd8\xff\xe0FAKEJPEG")

    # 1. 检测到用户接管 → 立即安全停止并记录 blocked_takeover
    fake_takeover = FakeCDP(simulate_takeover=True)
    r1 = asyncio.run(publisher.fill_platform(conn, ep_id, "x", shared_client=fake_takeover))
    assert fake_takeover.guard_injected is True
    assert fake_takeover.released_lock is True
    assert r1["ok"] is False
    assert "手动接管" in r1["detail"]
    assert publisher.load_publish_checkpoints(99)["platforms"]["x"]["stage"] == "blocked_takeover"

    # 2. 正常填表完成 → 注入保护、填完释放人工锁、写 awaiting_user
    monkeypatch.setattr(publisher, "_focus_and_insert", lambda *a, **kw: asyncio.sleep(0, result=True))
    fake_ok = FakeCDP(simulate_takeover=False)
    r2 = asyncio.run(publisher.fill_platform(conn, ep_id, "x", shared_client=fake_ok))
    assert fake_ok.guard_injected is True
    assert fake_ok.released_lock is True
    assert r2["ok"] is True
    assert r2["state"] == "awaiting_user"

    # 3. 紧接着以 resume=True 重跑 → 直接复用跳过，不重复打开浏览器
    r3 = asyncio.run(publisher.fill_platform(conn, ep_id, "x", shared_client=fake_ok, resume=True))
    assert r3["ok"] is True
    assert r3.get("reused") is True

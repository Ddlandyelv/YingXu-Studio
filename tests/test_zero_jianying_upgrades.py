"""Regression & feature tests for the zero-Jianying studio workflow upgrades."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from fastapi.testclient import TestClient

from yingxu_studio import config, covers, cutter, db, publisher, videocut
from yingxu_studio.app import create_app


def test_videocut_contiguous_hooks_merge_and_two_chunk_subtitle_no_index_error():
    # 11 contiguous short Whisper fragments (~10s total) should pass validation and merge into 1 seamless hook Part
    sents = []
    t = 0.0
    for i in range(25):
        text = "我根本就不会剪辑，" + ("OK" if i == 12 else "剩下交给AI")
        sents.append({"id": i, "start": round(t, 2), "end": round(t + 0.9, 2), "text": text, "words": []})
        t += 1.0

    hooks = list(range(10, 21))  # 11 contiguous sentences (~9.9s)
    parts = videocut.build_parts(sents, drop=[], hooks=hooks, pause_s=0.8, total=t + 1.0)
    assert len(parts) == 2
    assert parts[0].kind == "hook"
    assert len(parts[0].spans) == 1  # contiguous hooks merged into one span
    assert parts[1].kind == "body"

    # Regression: 2-chunk sentence where 2nd chunk has < 3 chars ("对吧") used to crash on merged[-2] += merged.pop()
    by_id = {s["id"]: s for s in sents}
    by_id[12]["text"] = "我觉得非常不错，对吧"
    cues = videocut.cues_for_part(parts[1], by_id, 1728, 1080)
    assert len(cues) > 0

    # 16:9 aspect pad filter
    g = videocut.graph(parts[0].spans, w=1920, h=1080, fps=30, ass_path=None, loudnorm=None, pad_16x9=True)
    assert "force_original_aspect_ratio=decrease" in g
    assert "pad=1920:1080" in g


def test_ai_plan_shots_reads_past_120_lines_and_avoids_opening_30s(monkeypatch):
    lines = [
        {"i": i, "ts": f"{i // 60:02d}:{i % 60:02d}", "start": float(i * 2), "end": float(i * 2 + 1.5), "text": f"句子{i}"}
        for i in range(220)
    ]
    captured: dict[str, str] = {}

    def fake_cut_prompt(prompt: str, *, cfg=None, timeout=120):
        captured["prompt"] = prompt
        return {
            "backend": "test",
            "model": "mock",
            "text": json.dumps({
                "hooks": [0, 1, 199, 200, 201],
                "extra_cuts": [4, 20],
                "shots": [{"id": 1, "line_idx": 199, "ts": "06:38–06:42", "style": "居中大字弹出", "preview": "全交给AI", "reason": "金句"}],
            }),
        }

    monkeypatch.setattr(cutter.ai, "run_cut_prompt", fake_cut_prompt)
    monkeypatch.setattr(cutter.materials, "get_materials", lambda **kw: {"items": []})

    res = cutter.ai_plan_shots({"lines": lines, "drop": []}, title="测试长视频", density="中", cfg={})
    # Line 199 must be included in prompt (not truncated at [:120])
    assert "[199]" in captured["prompt"]
    # Opening <30s hooks (0, 1) must be filtered out when non-opening hooks (199, 200, 201) exist
    assert res["hooks"] == [199, 200, 201]
    assert res["extraCuts"] == [4, 20]


def test_proofread_transcript_typos_guards_rewrites(monkeypatch):
    plan_data = {
        "lines": [
            {"i": 0, "text": "欢迎来到中空大屏"},
            {"i": 1, "text": "这是一个正常句子"},
        ],
        "sentences": [
            {"id": 0, "start": 0.0, "end": 2.0, "text": "欢迎来到中空大屏", "words": [{"start": 0.0, "end": 2.0, "text": "欢迎来到中空大屏", "punct": ""}]},
            {"id": 1, "start": 2.0, "end": 4.0, "text": "这是一个正常句子", "words": []},
        ],
    }

    def fake_prompt(prompt: str, *, cfg=None, timeout=90):
        return {
            "backend": "test",
            "model": "mock",
            "text": json.dumps({
                "fixes": [
                    {"i": 0, "text": "欢迎来到中控大屏"},
                    # Excessive rewrite should be rejected by guard
                    {"i": 1, "text": "这是一句被AI擅自扩写得超级超级长的新句子不应该被接受"},
                ]
            }),
        }

    monkeypatch.setattr(cutter.ai, "run_cut_prompt", fake_prompt)
    res = cutter.proofread_transcript_typos(plan_data, title="映序工坊", cfg={})
    assert res["fixedCount"] == 1
    assert plan_data["lines"][0]["text"] == "欢迎来到中控大屏"
    assert plan_data["lines"][1]["text"] == "这是一个正常句子"


def test_cover_smart_title_split_and_style_discovery(tmp_path):
    lines = covers.split_title_smart("全网最全的12平台自媒体工作台，一人就是一个团队", per_line=6.8)
    joined = "".join(lines)
    assert joined == "全网最全的12平台自媒体工作台，一人就是一个团队"
    assert all("12" not in ln or "12平台" in ln or ln.endswith("12") is False for ln in lines)

    sdir = tmp_path / "styles"
    sdir.mkdir()
    (sdir / "style-3x4.png").write_bytes(b"png")
    (sdir / "style-4x3.png").write_bytes(b"png")
    found = covers.find_style_refs({"coverStyleDir": str(sdir)})
    assert found["3x4"].name == "style-3x4.png"
    assert found["4x3"].name == "style-4x3.png"


def test_pick_title_syncs_platforms_and_writes_copy_txt(tmp_path, monkeypatch):
    data_dir = tmp_path / ".yingxu-studio"
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(data_dir))
    db_file = data_dir / "studio.db"
    conn = db.connect(db_file)
    db.init_db(conn)

    ep_folder = tmp_path / "2026-12-10_demo"
    up_dir = ep_folder / "final" / "上传"
    up_dir.mkdir(parents=True)
    vid = up_dir / "视频.mp4"
    vid.write_bytes(b"0000")

    pj = {
        "title": "旧标题：停更47天",
        "description": "通用简介",
        "folder": str(ep_folder),
        "title_candidates": [
            {"motive": "硬数字", "title": "一个人跑通12个平台：我把找选题、写稿、剪辑和发布全交给AI了", "cover_text": "一人跑通12平台"},
        ],
        "platforms": {
            "douyin": {"lang": "zh", "format": "video", "title": "旧抖音标题", "description": "旧抖音正文", "tags": ["AI"]},
            "xhs": {"lang": "zh", "format": "video", "title": "旧小红书标题", "description": "旧小红书正文", "tags": ["AI"]},
            "bilibili": {"lang": "zh", "format": "video", "title": "旧B站标题", "description": "旧B站正文", "tags": ["AI"]},
            "x": {"lang": "en", "format": "text", "title": "Keep English Title", "description": "EN body", "tags": ["AI"]},
        },
    }
    conn.execute(
        "INSERT INTO publish_episodes(episode, nick, title, campaign, schedule, video_path, publish_json, created_at, updated_at) VALUES (99,'old','旧标题：停更47天','ep99','',?,?,?,?)",
        (str(vid), json.dumps(pj, ensure_ascii=False), db.now_iso(), db.now_iso()),
    )
    conn.commit()
    ep_id = conn.execute("SELECT id FROM publish_episodes WHERE episode=99").fetchone()["id"]

    picked = publisher.pick_title_candidate(conn, ep_id, index=0)
    plats = picked["episode"]["publishJson"]["platforms"]
    # Chinese platforms synced & length-capped; English platform preserved
    assert plats["douyin"]["title"].startswith("一个人跑通12个平台")
    assert len(plats["douyin"]["title"]) <= 30
    assert len(plats["xhs"]["title"]) <= 20
    assert plats["bilibili"]["title"] == "一个人跑通12个平台：我把找选题、写稿、剪辑和发布全交给AI了"
    assert plats["x"]["title"] == "Keep English Title"

    copy_txt = up_dir / "文案.txt"
    assert copy_txt.is_file()
    txt_content = copy_txt.read_text(encoding="utf-8")
    assert "一个人跑通12个平台" in txt_content

    # Edit single platform copy + save default tags via API
    app = create_app()
    client = TestClient(app)
    resp = client.patch(
        f"/api/publish/{ep_id}/platform-copy",
        json={
            "platform": "douyin",
            "title": "自定义抖音标题",
            "description": "自定义抖音正文",
            "tags": ["#抖音精选app", "宝藏经验分享计划"],
            "save_default_tags": True,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["copy"]["title"] == "自定义抖音标题"
    assert data["copy"]["tags"] == ["抖音精选app", "宝藏经验分享计划"]
    assert "#抖音精选app #宝藏经验分享计划" in copy_txt.read_text(encoding="utf-8")
    assert config.load_config()["defaultPlatformTags"]["douyin"] == ["抖音精选app", "宝藏经验分享计划"]
    conn.close()


def test_8_starter_examples_without_external_library():
    from yingxu_studio import materials

    cfg = {"catalogDir": "", "catalogStaticDir": "", "makePreviewsDir": ""}
    counts = {"image": 3, "motion": 3, "video": 2, "cases": 0, "all": 8}
    ids = set()
    for kind in ("image", "motion", "video", "cases"):
        result = materials.get_materials(kind=kind, cfg=cfg)
        assert result["hasLocalCatalog"] is False
        assert result["counts"] == counts
        assert result["total"] == len(result["items"]) == counts[kind]
        assert not result["hasMore"]
        for item in result["items"]:
            assert item["id"] and item["name"] and item["prompt"]
            assert not item.get("preview") and not item.get("video")
            ids.add(item["id"])
    assert len(ids) == 8


def test_explicit_2656_materials_and_previews():
    from yingxu_studio import materials

    root = os.environ.get("YINGXU_TEST_REFERENCE")
    if not root:
        pytest.skip("完整参考库为可选测试输入，请设置 YINGXU_TEST_REFERENCE。")
    ref = Path(root)
    assert (ref / "catalog").is_dir() and (ref / "static").is_dir()
    cfg = {"catalogDir": str(ref / "catalog"), "catalogStaticDir": str(ref / "static"),
           "makePreviewsDir": str(ref / "static/make-previews")}
    img = materials.get_materials(kind="image", limit=5, cfg=cfg)
    assert img["hasLocalCatalog"] is True
    assert img["counts"]["image"] == 352
    assert img["counts"]["motion"] == 258
    assert img["counts"]["video"] == 124
    assert img["counts"]["cases"] == 1922
    assert img["counts"]["all"] == 2656
    assert any(it["preview"].startswith("/api/materials/asset?folder=styles&file=") for it in img["items"])

    # 检查四种预览目录。
    mot = materials.get_materials(kind="motion", limit=200, cfg=cfg)
    vid = materials.get_materials(kind="video", limit=50, cfg=cfg)
    assert any(it["preview"].startswith("/api/materials/asset?folder=motion-styles&file=") for it in mot["items"])
    assert any(it["video"].startswith("/api/materials/asset?folder=motion&file=") for it in mot["items"])
    assert any(it["preview"].startswith("/api/materials/asset?folder=make-previews&file=") for it in vid["items"])

    # 检查接口返回的预览文件是否实际存在。
    first_style_file = next(it["preview"].split("file=")[1] for it in img["items"] if "file=" in it["preview"])
    assert materials.resolve_asset("styles", first_style_file, cfg=cfg) is not None
    first_make_file = next(it["preview"].split("file=")[1] for it in vid["items"] if "file=" in it["preview"])
    assert materials.resolve_asset("make-previews", first_make_file, cfg=cfg) is not None

"""公开版媒体流程。只用测试目录、内存模拟和 FFmpeg 生成的样片。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from yingxu_studio import config, covers, cutter, db, events, projects, publisher, workflow


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.delenv("YINGXU_STUDIO_DEMO", raising=False)
    cfg = config.save_config({"projectRoot": str(tmp_path / "导出"), "editEngine": "ffmpeg"})
    monkeypatch.setattr(workflow, "_analyze_edit_and_hooks",
                        lambda *args: {"videoStyle": "口播", "hookCandidates": [], "abRollPlan": []})
    monkeypatch.setattr(publisher, "generate_title_candidates", lambda *a, **kw: {"candidates": []})
    monkeypatch.setattr(workflow.ai, "run_prompt", lambda *a, **kw: pytest.fail("测试不应调用外部 AI"))
    conn = db.connect()
    try:
        db.init_db(conn)
        yield conn, cfg
    finally:
        conn.close()


def _media(tmp_path):
    ff = cutter._which("ffmpeg")
    if not ff or not cutter._which("ffprobe"):
        pytest.skip("此用例需要 FFmpeg 和 ffprobe")
    video = tmp_path / "素材 [中英] A.mp4"
    result = cutter._run([
        ff, "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "color=c=0x134665:s=320x180:r=25:d=5",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=5",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(video),
    ])
    assert result.returncode == 0, result.stderr
    video.with_suffix(".srt").write_text(
        "1\n00:00:00,100 --> 00:00:00,800\n嗯\n\n"
        "2\n00:00:01,100 --> 00:00:02,100\n今天的开场。\n\n"
        "3\n00:00:03,500 --> 00:00:04,500\n最后的结论！\n", encoding="utf-8")
    return video


def _ingest(conn, cfg, video):
    workflow.start_item(conn, title="同名视频")
    workflow.ingest_video(conn, video_path=str(video), skip_transcribe=True, cfg=cfg)
    return workflow.apply_decisions(conn, title="同名视频", edit_engine="ffmpeg", cfg=cfg)["item"]


def test_real_pipeline_renders_and_reimports(studio, tmp_path):
    conn, cfg = studio
    source = _media(tmp_path)
    before = source.read_bytes()
    item = _ingest(conn, cfg, source)
    ep_id = item["episodeId"]
    assert publisher.get_episode(conn, ep_id)["videoPath"] == ""
    result = workflow.produce_package(conn, cfg=cfg, localize_copy=False)
    assert result["ok"] and result["item"]["step"] == "approve_publish"
    out = Path(result["item"]["outputPath"])
    assert not out.samefile(source) and source.read_bytes() == before
    assert 2 <= cutter.probe_video(out)["duration"] < 3.0
    assert publisher.check_mp4_faststart(out)["faststart"]
    assert result["episode"]["id"] == ep_id and result["episode"]["videoPath"] == str(out)
    assert Path(result["item"]["covers"]["v"]).is_file()
    assert "嗯" not in result["episode"]["publishJson"]["transcript"]
    manifest = json.loads((out.parent / "publish.json").read_text("utf-8"))
    assert manifest["video_path"] == str(out) and manifest["title"] == "同名视频"
    subtitle = Path(result["subtitlePath"])
    assert str(subtitle) == manifest["subtitle_path"] == result["item"]["subtitlePath"]
    assert subtitle.read_bytes().startswith(b"\xef\xbb\xbf")
    assert len(cutter.parse_srt(subtitle)["lines"]) == 2
    imported = publisher.import_from_project_dir(conn, str(out.parents[2]), cfg=cfg)
    assert imported["episode"]["id"] == ep_id
    assert imported["episode"]["publishJson"]["title"] == "同名视频"


def test_real_srt_with_hook_drop_and_pause_without_burn(studio, tmp_path):
    conn, cfg = studio
    source = _media(tmp_path)
    original = source.with_suffix(".srt")
    saved = original.read_bytes()
    plan = cutter.parse_srt(original)
    rendered = tmp_path / "剪辑成片.mp4"
    result = cutter.render_rough_cut(source, plan, rendered, drop=[0], hooks=[2], pause_s=0.3, burn_subs=False)
    assert result["summary"]["spans"] == 3
    landed = cutter.land_into_publish_project(conn, title="前置与删句", rendered_mp4=rendered,
                                               subtitle_text=result["subtitleText"], cfg=cfg)
    subtitle = Path(landed["subtitlePath"])
    assert subtitle == Path(landed["videoPath"]).with_name("成片字幕.srt")
    assert subtitle.read_bytes().startswith(b"\xef\xbb\xbf")
    assert original.read_bytes() == saved
    assert landed["publishEpisode"]["publishJson"]["subtitle_path"] == str(subtitle)
    assert not list(subtitle.parent.glob("*.tmp"))
    sents = cutter.parse_srt(subtitle)["sentences"]
    assert [s["text"] for s in sents] == ["最后的结论！", "今天的开场", "最后的结论！"]
    assert sents[0]["start"] < 0.2
    assert abs(sents[1]["start"] - result["summary"]["hook_duration"]) < 0.18
    assert all(0 <= s["start"] < s["end"] <= result["seconds"] + 0.01 for s in sents)
    assert all(0 <= b["start"] - a["end"] < 0.4 for a, b in zip(sents, sents[1:]))
    assert sents[-1]["start"] < 3.0
    with pytest.raises(cutter.CutError, match="已存在"):
        cutter.write_rendered_srt(subtitle.parent, "替换原字幕")
    assert subtitle.read_text("utf-8-sig") == result["subtitleText"]


def test_actual_encodes_control_srt_offsets():
    timeline = [([{"start": 0.1, "end": 0.99, "lines": ["首句"]}], 1.037),
                ([{"start": 0.1, "end": 1.08, "lines": ["第二句"]}], 1.1)]
    text = cutter._rendered_srt(timeline, 2.10)
    assert "00:00:01,137 --> 00:00:02,100" in text


def test_openings_only_offer_available_speech(monkeypatch):
    lines = [
        {"i": 0, "text": "原片开头", "start": 0.0, "end": 1.0},
        {"i": 1, "text": "嗯", "cut": "filler", "start": 1.5, "end": 2.0},
        {"i": 2, "text": "实际测量的结果。", "start": 3.0, "end": 5.1},
        {"i": 3, "text": "为什么会这样？", "start": 6.0, "end": 8.1},
    ]
    def fake(*a, **kw):
        return {"text": json.dumps({"hookCandidates": ["虚构内容", "原片开头", "为什么会这样？", "嗯"]})}
    monkeypatch.setattr(workflow.ai, "run_prompt", fake)
    plan = workflow._analyze_edit_and_hooks("原片", "原稿", lines, {})
    assert plan["hookCandidates"] == ["为什么会这样？", "实际测量的结果。"]
    def fail(*a, **kw):
        raise RuntimeError("模拟离线")
    monkeypatch.setattr(workflow.ai, "run_prompt", fail)
    backup = workflow._analyze_edit_and_hooks("原片", "原稿", lines, {})
    assert sorted(backup["hookCandidates"]) == sorted(plan["hookCandidates"])


def test_render_failure_or_concurrent_edit_keeps_workflow(studio, tmp_path, monkeypatch):
    conn, cfg = studio
    source = tmp_path / "原片.mp4"
    source.write_bytes(b"source")
    source.with_suffix(".srt").write_text("1\n00:00:00,100 --> 00:00:01,000\n这是开场。\n", encoding="utf8")
    monkeypatch.setattr(cutter, "probe_video", lambda *a, **kw: {"duration": 3.0})
    item = _ingest(conn, cfg, source)
    def failure(*a, **kw):
        raise cutter.CutError("模拟渲染失败")
    monkeypatch.setattr(cutter, "render_rough_cut", failure)
    with pytest.raises(ValueError, match="渲染失败"):
        workflow.produce_package(conn, cfg=cfg)
    def concurrent(video, plan, target, **kw):
        target.write_bytes(b"rendered")
        conn.execute("UPDATE cut_projects SET lines_json='[]' WHERE id=?", (item["cutId"],))
        conn.commit()
        return {}
    monkeypatch.setattr(cutter, "render_rough_cut", concurrent)
    with pytest.raises(ValueError, match="变更"):
        workflow.produce_package(conn, cfg=cfg)
    assert publisher.get_episode(conn, item["episodeId"])["videoPath"] == ""
    assert workflow.load_active_item(conn)["step"] == "produce"
    assert source.read_bytes() == b"source"


def test_failure_does_not_approve(studio, tmp_path, monkeypatch):
    conn, cfg = studio
    source = tmp_path / "原片.mp4"
    source.write_bytes(b"test")
    final = tmp_path / "导出.mp4"
    final.write_bytes(b"test2")
    monkeypatch.setattr(cutter, "probe_video", lambda *a, **kw: {"duration": 3.0})
    item = _ingest(conn, cfg, source)
    fired = []
    monkeypatch.setattr(events.BUS, "publish", lambda event, *_: fired.append(event))
    for path, message in [("", "时间轴"), (str(source), "原片"), (str(tmp_path / "不存在.mp4"), "非空")]:
        with pytest.raises(ValueError, match=message):
            workflow.produce_package(conn, output_video_path=path, cfg=cfg)
        assert workflow.load_active_item(conn)["step"] == "produce"
        assert publisher.get_episode(conn, item["episodeId"])["videoPath"] == ""
    def fail(*a, **kw):
        raise RuntimeError("模拟失败")
    monkeypatch.setattr(covers, "generate_episode_covers", fail)
    monkeypatch.setattr(publisher, "localize_episode_copy", fail)
    result = workflow.produce_package(conn, cfg=cfg, output_video_path=str(final))
    assert not result["ok"] and not result["covers"]["ok"] and not result["localized"]["ok"]
    assert workflow.load_active_item(conn)["step"] == "produce" and "package_ready" not in fired


def test_unique_output_and_failed_copy_preserves_previous(studio, tmp_path, monkeypatch):
    conn, cfg = studio
    source = tmp_path / "成片.mp4"
    source.write_bytes(b"first")
    first = cutter.land_into_publish_project(conn, title="样片:实拍", rendered_mp4=source, cfg=cfg)
    source.write_bytes(b"second")
    second = cutter.land_into_publish_project(conn, title="样片?实拍", rendered_mp4=source, cfg=cfg)
    assert first["folder"] != second["folder"]
    assert first["publishEpisode"]["id"] != second["publishEpisode"]["id"]
    assert Path(first["videoPath"]).read_bytes() == b"first"
    assert Path(second["videoPath"]).read_bytes() == b"second"
    def incomplete(src, dst):
        dst.write_bytes(b"half")
        raise OSError("模拟磁盘空间不足")
    monkeypatch.setattr(cutter.shutil, "copy2", incomplete)
    with pytest.raises(OSError):
        cutter.land_into_publish_project(conn, title="样片:实拍", rendered_mp4=Path(first["videoPath"]), cfg=cfg)
    assert Path(first["videoPath"]).read_bytes() == b"first"
    assert len(list(Path(cfg["projectRoot"]).rglob("*.mp4"))) == 2


def test_explicit_video_and_named_folder_identity(studio, tmp_path):
    conn, cfg = studio
    ids = []
    for base in ("客户甲", "客户乙"):
        folder = tmp_path / base / "同一期"
        upload = folder / "final" / "上传"
        upload.mkdir(parents=True)
        (upload / "视频A.mp4").write_bytes(b"previous")
        chosen = upload / "视频Z.mp4"
        chosen.write_bytes(b"chosen")
        bound = publisher.import_from_project_dir(conn, str(folder), cfg=cfg, video_path=chosen)
        ids.append(bound["episode"]["id"])
        assert bound["episode"]["videoPath"] == str(chosen)
        assert projects.inspect_episode_dir(folder)["videoPath"] == str(chosen)
        outside = tmp_path / "外部.mp4"
        outside.write_bytes(b"other")
        with pytest.raises(ValueError):
            publisher.import_from_project_dir(conn, str(folder), cfg=cfg, video_path=outside)
    assert ids[0] != ids[1]


def test_multiline_copy_round_trip(tmp_path):
    upload = tmp_path / "final" / "上传"
    upload.mkdir(parents=True)
    document = {"title": "同名视频", "description": "这是一段介绍。\n\n第二段。", "tags": ["测试", "中文"],
                "platforms": {"douyin": {"title": "另一标题", "description": "多行\n文案", "tags": ["标签"]},
                              "youtube": {"title": "Video", "description": "English copy", "tags": ["tag"]}}}
    path = publisher.export_copy_txt(document, str(upload / "视频.mp4"))
    assert projects.parse_copy_txt(Path(path).read_text(encoding="utf-8")) == document
    legacy = projects.parse_copy_txt("=== 主标题与通用文案 ===\n标题：先前的片名\n\n第一段\n#历史 #格式")
    assert legacy["title"] == "先前的片名" and legacy["description"] == "第一段"
    assert legacy["tags"] == ["历史", "格式"]

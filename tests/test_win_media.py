"""Windows 端媒体回归。测试素材由本机 FFmpeg 临时合成，不依赖真实账号或原片。"""
import json
import os
import tempfile
import tomllib
from pathlib import Path

import pytest
from PIL import Image

from yingxu_studio import config, covers, cutter, db, editroom, publisher


@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "gb18030"])
def test_srt_encoding(tmp_path, encoding):
    sub = tmp_path / "原稿.srt"
    sub.write_text("1\n00:00:00,050 --> 00:00:01,500\n台词与字幕\n", encoding=encoding)
    assert cutter.parse_srt(sub)["lines"][0]["text"] == "台词与字幕"


def test_unicode_video_subtitle_cover(tmp_path: Path, monkeypatch):
    ff = cutter._which("ffmpeg")
    if not ff or not cutter._which("ffprobe"):
        pytest.skip("需要 FFmpeg 和 ffprobe")
    root = tmp_path / "剪辑台 [中英] 100% ,A&B's"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    video, sub = root / "原片.mp4", root / "字幕.srt"
    raw = cutter._run([
        ff, "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "color=0x203a51:s=640x360:r=25:d=4",
        "-f", "lavfi", "-i", "sine=f=440:r=48000:d=4", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", str(video),
    ])
    assert raw.returncode == 0, raw.stderr
    sub.write_text(
        "1\n00:00:00,050 --> 00:00:00,700\n嗯\n\n"
        "2\n00:00:00,800 --> 00:00:02,300\n为什么显卡算力翻倍？\n\n"
        "3\n00:00:02,900 --> 00:00:03,800\n显存带宽影响速度。\n", encoding="utf-16"
    )
    plan = cutter.parse_srt(sub)
    assert plan["drop"] == [0]
    out = root / "成片.mp4"
    with pytest.raises(cutter.CutError, match="覆盖原片"):
        cutter.render_rough_cut(video, plan, video, drop=[], hooks=[])
    result = cutter.render_rough_cut(video, plan, out, drop=plan["drop"], hooks=[2], pause_s=0.3)
    assert result["summary"]["spans"] == 3
    assert abs(result["summary"]["out_duration"] - result["seconds"]) < 0.2
    assert publisher.check_mp4_faststart(out)["faststart"]
    snapshot = root / "字幕预览.png"
    capture = cutter._run([ff, "-v", "error", "-nostdin", "-ss", "0.4", "-i", str(out),
                           "-frames:v", "1", str(snapshot)])
    assert capture.returncode == 0, capture.stderr
    with Image.open(snapshot) as frame:
        # 原片纯色，亮部只可能来自烧录的字幕。
        assert frame.convert("L").getextrema()[1] > 220
    if not covers._pick_font_file():
        pytest.skip("需要中文字体")
    selected = covers.pick_best_portrait_frame(out, root / "挑帧", sample_count=3)
    assert selected["path"].is_file()
    if os.name == "nt":
        assert selected["score"] > 0
    pictures = covers.generate_local_covers(out, root / "封面", headline="显卡算力翻倍，AI 就能更快吗？",
                                            subtitle="实际速度提升 15%")
    assert pictures["usedVideoFrame"]
    for key, size in {"cover_v": (1080, 1440), "cover_h": (1280, 960), "cover_169": (1920, 1080)}.items():
        with Image.open(pictures["covers"][key]) as cover:
            assert cover.size == size
            assert cover.convert("L").getextrema()[1] == 255
    card = covers.generate_english_visual_card(root, headline="GPU performance", bullets=["Memory bandwidth"])
    with Image.open(card) as cover:
        assert cover.size == (1080, 1350)
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    cfg = config.save_config({"projectRoot": str(tmp_path / "发布")})
    conn = db.connect(tmp_path / "data" / "studio.db")
    try:
        db.init_db(conn)
        landed = cutter.land_into_publish_project(
            conn, title="视频测试：翻倍？", rendered_mp4=out, transcript_text="显存带宽影响速度。", cfg=cfg,
        )
        episode_id = landed["publishEpisode"]["id"]
        generated = covers.generate_episode_covers(conn, episode_id, mode="local", cfg=cfg)
        saved = publisher.get_episode(conn, episode_id)
        assert Path(saved["videoPath"]).is_file()
        assert saved["publishJson"]["transcript"] == "显存带宽影响速度。"
        assert saved["coverVPath"] == generated["covers"]["cover_v"]
        assert Path(saved["coverHPath"]).is_file()
        assert Path(saved["publishJson"]["cover_169_path"]).is_file()
    finally:
        conn.close()


def test_motion_search_all_pages_and_density(monkeypatch):
    catalog = [{"name": f"簇状粒子{i}", "cat": "粒子"} for i in range(257)]
    catalog.append({"name": "显卡性能对比", "cat": "对比", "fit": "显存带宽翻倍"})
    offsets = []

    def get_page(*, kind, offset, limit, cfg):
        offsets.append(offset)
        return {"items": catalog[offset:offset+limit], "total": len(catalog), "hasMore": offset+limit < len(catalog)}

    monkeypatch.setattr(cutter.materials, "get_materials", get_page)
    hints = cutter._motion_hints("显卡性能", [{"text": "显存带宽翻倍"}], {})
    assert hints.startswith("显卡性能对比")
    assert offsets == [0, 200]
    assert cutter._shot_range(120, "中", 60) == (5, 8)
    assert cutter._shot_range(300, "中", 150)[0] > 8
    assert cutter._shot_range(4, "高", 1) == (1, 1)


def test_editroom_http_config(monkeypatch):
    endpoint = "http://127.0.0.1:47920/mcp"
    monkeypatch.setattr(editroom, "probe_editroom", lambda cfg: {"mcpBinary": "", "endpoint": endpoint})
    info = editroom.get_editroom_mcp_config({})
    assert tomllib.loads(info["tomlSnippet"])["mcp_servers"]["editroom"]["url"] == endpoint
    assert json.loads(info["jsonSnippet"])["mcpServers"]["editroom"] == {"url": endpoint}


def test_long_subtitles_use_multiple_batches(tmp_path, monkeypatch):
    calls = []
    lines = [{"i": i, "text": f"台词{i}"} for i in range(161)]

    def translate(prompt, *, cfg, timeout):
        calls.append(prompt)
        translations = {str(i): f"Line {i}" for i in range(161) if f"台词{i}\n" in prompt}
        return {"text": json.dumps(translations), "backend": "test", "model": "mock"}

    monkeypatch.setattr(cutter.ai, "run_prompt", translate)
    path = tmp_path / "测试.srt"
    result = cutter.translate_srt(lines, path, cfg={"aiBackend": "test"})
    assert result["untranslated"] == [] and len(calls) == 2
    assert path.read_text(encoding="utf-8").endswith("Line 160\n")

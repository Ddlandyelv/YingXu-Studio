"""字幕校对、逐词时间、剪辑停顿和 ASS 字幕的一致性回归。"""
import copy
import json

import pytest

from yingxu_studio import cutter, videocut


def _plan():
    words = [
        {"start": 0.2, "end": 0.8, "text": "欢迎", "punct": ""},
        {"start": 0.8, "end": 1.4, "text": "来到", "punct": ""},
        {"start": 3.0, "end": 3.5, "text": "中空", "punct": ""},
        {"start": 3.5, "end": 4.2, "text": "大屏", "punct": "！"},
    ]
    result = cutter.build_plan_from_transcript({"engine": "faster_whisper", "segments": [
        {"start": 0.2, "end": 4.2, "text": "欢迎来到中空大屏！", "words": words},
        {"start": 5.0, "end": 6.2, "text": "下一段内容", "words": []},
    ]})
    result["lines"][0]["shot"] = 7
    result["hooks"] = [0]
    result["drop"] = [1]
    return result


def _ass(plan):
    sentences = plan["sentences"]
    part = videocut.build_parts(sentences, drop=[1], hooks=[], total=6.5, pause_s=0.6)[0]
    assert len(part.spans) == 2
    cues = videocut.cues_for_part(part, {s["id"]: s for s in sentences}, 1920, 1080)
    assert len(cues) == 2
    assert 0 <= cues[0]["start"] < cues[0]["end"] <= cues[1]["start"] < cues[1]["end"] <= part.dur
    return videocut.build_ass(cues, 1920, 1080, "Microsoft YaHei")


@pytest.mark.parametrize("new_text,expected", [
    ("欢迎来到中控大屏！", "中控大屏"),
    ("欢迎来到中控智能大屏！", "中控智能大屏"),
    ("欢迎来到中控！", "中控"),
    ("欢迎来到GitHub大屏！", "GitHub"),
])
def test_caption_edits_preserve_times_and_render_text(new_text, expected):
    original = _plan()
    snapshot = copy.deepcopy(original)
    edited = cutter.apply_caption_edits(original, {0: new_text})
    assert original == snapshot
    assert edited["lines"][0]["text"] == edited["sentences"][0]["text"] == new_text
    assert edited["lines"][0]["shot"] == 7
    assert edited["drop"] == [1] and edited["hooks"] == [0]
    words = edited["sentences"][0]["words"]
    assert "".join(w["text"] + w["punct"] for w in words) == new_text
    assert [(w["start"], w["end"]) for w in words] == [(0.2, 0.8), (0.8, 1.4), (3.0, 3.5), (3.5, 4.2)]
    script = _ass(edited)
    assert "欢迎来到" in script and expected in script and "中空" not in script
    edited["sentences"][1]["text"] = "修改副本"
    edited["hooks"].clear()
    assert original == snapshot


def test_caption_edits_use_ids_and_keep_srt_unaligned():
    plan = _plan()
    plan["lines"].reverse()
    edited = cutter.apply_caption_edits(plan, {1: "  下一条字幕  "})
    assert edited["lines"][0]["text"] == "下一条字幕"
    assert edited["sentences"][1] == {**plan["sentences"][1], "text": "下一条字幕", "words": []}


@pytest.mark.parametrize("invalid", [{2: "越界"}, {-1: "负数"}, {"0": "字符串"}, {False: "布尔值"},
                                      {0: "  "}, {0: None}, {0: "正确", 9: "无效"}])
def test_invalid_caption_edit_is_atomic(invalid):
    plan = _plan()
    snapshot = copy.deepcopy(plan)
    with pytest.raises(cutter.CutError):
        cutter.apply_caption_edits(plan, invalid)
    assert plan == snapshot


def test_proofreader_uses_same_caption_alignment(monkeypatch):
    def fake_prompt(*args, **kwargs):
        fixes = [{"i": 0, "text": "欢迎来到中控大屏！"}]
        return {"backend": "test", "model": "mock", "text": json.dumps({"fixes": fixes})}
    monkeypatch.setattr(cutter.ai, "run_cut_prompt", fake_prompt)
    plan = _plan()
    result = cutter.proofread_transcript_typos(plan, cfg={"aiBackend": "test"})
    assert result["fixedCount"] == 1
    assert "中控大屏" in _ass(plan)
    assert result["sentences"] == plan["sentences"]

from pathlib import Path
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from yingxu_studio import app, config, cutter, db


@pytest.fixture
def task(tmp_path, monkeypatch):
    monkeypatch.delenv("YINGXU_STUDIO_DEMO", raising=False)
    p = db.db_path()
    subtitle = tmp_path/"原稿.srt"
    subtitle.write_text("1\n00:00:00,250 --> 00:00:02,120\n显卡算例翻备。\n\n2\n00:00:03,010 --> 00:00:04,920\n新的指标。\n", "utf-8")
    with TestClient(app.create_app(p)) as c:
        result = c.post("/api/cut/1/import-media",json={"srt_path":str(subtitle)})
        assert result.is_success, result.text
        yield c, subtitle


def _patch(c, before="显卡算例翻备。", text="显卡算力翻倍。"):
    return c.patch("/api/cut/1/captions", json={"revision":c.get("/api/cut/1").json()["revision"],"source_file":"","edits":[{"i":0,"before":before,"text":text}]})


def _check_result(c, job_id):
    for _ in range(600):
        job=c.get("/api/cut/jobs/"+job_id).json()
        if job["state"]!="running":
            return job
        time.sleep(.05)
    raise AssertionError("任务未结束")


def test_caption_source_round_trip(task):
    c,original=task
    revision=c.get("/api/cut/1").json()["revision"]
    assert c.post("/api/cut/1/import-media",json={"srt_path":str(original)}).is_success
    stale={"revision":revision,"source_file":"","edits":[{"i":0,"before":"显卡算例翻备。","text":"旧窗口中的修改。"}]}
    assert c.patch("/api/cut/1/captions", json=stale).status_code==409
    c.patch("/api/cut/1",json={"drop_idx":[1]})
    assert _patch(c).is_success
    assert _patch(c).status_code==409
    assert _patch(c,text=" ").status_code==400
    assert c.get("/api/cut/1").json()["dropIdx"]==[1]
    changes=c.post("/api/cut/1/export-srt").json()
    assert changes["count"]==2
    out=Path(changes["path"])
    assert "算例" in original.read_text("utf-8")
    assert "算力" in out.read_text("utf-8-sig")
    parsed = cutter.parse_srt(out)
    assert len(parsed["lines"]) == 2
    assert [ln["text"] for ln in parsed["lines"]] == ["显卡算力翻倍。", "新的指标。"]
    assert parsed["sentences"][0]["start"] == pytest.approx(.25)
    assert parsed["sentences"][1]["end"] == pytest.approx(4.92)
    assert "00:00:00,250 --> 00:00:02,120" in out.read_text("utf-8-sig")
    assert c.post("/api/cut/1/export-srt").json()["path"]!=str(out)
    assert c.post("/api/cut/1/export-worktable").json()["payload"]["captions"][0]["text"]=="显卡算力翻倍。"
    with TestClient(app.create_app(db.db_path())) as c2:
        assert c2.get("/api/cut/1").json()["lines"][0]["text"]=="显卡算力翻倍。"
        assert c2.patch("/api/cut/1",json={"reset_media":True}).is_success
        assert c2.post("/api/cut/1/export-srt").status_code==400


def test_stale_transcription_is_discarded_even_when_same_source(task,monkeypatch,tmp_path):
    c,srt=task
    gate=threading.Event()
    video=tmp_path/"测试.mp4"
    video.touch()
    def delayed(*args,**kwargs):
        gate.wait(60)
        return {"engine":"test","segments":[{"text":"旧片。","start":0,"end":1,"words":[]}]}
    monkeypatch.setattr(cutter,"probe_video",lambda *_:{"durationText":"5秒"})
    monkeypatch.setattr(cutter,"transcribe_video",delayed)
    jid=c.post("/api/cut/1/transcribe",json={"video_path":str(video)}).json()["job"]["id"]
    try:
        assert c.post("/api/cut/1/import-media",json={"srt_path":str(srt)}).is_success
    finally:
        gate.set()
    job=_check_result(c,jid)
    assert job["state"]=="failed" and "旧任务" in job["error"]
    assert "显卡" in c.get("/api/cut/1").json()["lines"][0]["text"]


def test_ai_edit_updates_render_input_and_disk(task,monkeypatch):
    c,_=task
    def fake(plan,**kwargs):
        edited=cutter.apply_caption_edits(plan,{0:"显卡算力翻倍。"})
        return {**edited,"fixedCount":1,"backend":"test","model":"模拟"}
    monkeypatch.setattr(cutter,"proofread_transcript_typos",fake)
    jid=c.post("/api/cut/1/proofread").json()["job"]["id"]
    assert _check_result(c,jid)["state"]=="done"
    conn=db.connect()
    try:
        stored=json.loads(conn.execute("SELECT v FROM kv WHERE k='cut_plan:1'").fetchone()[0])
        assert stored["sentences"][0]["text"]=="显卡算力翻倍。"
        assert stored==json.loads((config.projects_dir()/"EP1/plan.json").read_text("utf-8"))
    finally:
        conn.close()

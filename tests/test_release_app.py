"""公开发行前的剪辑状态、动效交付与明确选择回归。"""
from pathlib import Path
import shutil
import time

import pytest
from fastapi.testclient import TestClient

from yingxu_studio import ai, app, config, cutter, db, publisher


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.delenv("YINGXU_STUDIO_DEMO", raising=False)
    with TestClient(app.create_app(db.db_path())) as client:
        yield client


def job_result(client, res):
    assert res.is_success, res.text
    job = res.json()["job"]
    for _ in range(600):
        state = client.get("/api/cut/jobs/" + job["id"]).json()
        if state["state"] != "running":
            return state
        time.sleep(.05)
    pytest.fail("任务没有在预期时间内结束")


def media(client, tmp_path):
    ff = cutter._which("ffmpeg")
    if not ff or not cutter._which("ffprobe"):
        pytest.skip("需要 FFmpeg 与 ffprobe")
    original = tmp_path/"本机样片.mp4"
    r = cutter._run([ff,"-nostdin","-v","error","-f","lavfi","-i","color=blue:s=480x270:r=25:d=4",
                     "-f","lavfi","-i","sine=frequency=260:duration=4","-c:v","libx264","-pix_fmt","yuv420p",
                     "-c:a","aac","-shortest",str(original)])
    assert r.returncode == 0, r.stderr
    original.with_suffix(".srt").write_text("1\n00:00:00,000 --> 00:00:01,000\n保留这一句。\n\n2\n00:00:01,500 --> 00:00:03,600\n这句也要保留。\n","utf8")
    assert client.post("/api/cut/1/import-media",json={"video_path":str(original)}).is_success
    return original


def test_changed_edit_marks_previous_export_and_survives_restart(session,tmp_path):
    media(session,tmp_path)
    task = job_result(session,session.post("/api/cut/1/render",json={"mode":"rough","burn_subs":False}))
    assert task["state"]=="done",task
    cp=session.get("/api/cut/1").json()
    video=Path(cp["outputPath"])
    assert video.is_file() and Path(cp["subtitlePath"]).is_file()
    assert session.patch("/api/cut/1",json={"aspect":"keep"}).json()["outputPath"] == str(video)
    assert session.patch("/api/cut/1",json={"aspect":"bad"}).status_code == 400
    changed=session.patch("/api/cut/1",json={"aspect":"16x9","drop_idx":[1]}).json()
    assert changed["revision"]>cp["revision"] and not changed["outputPath"] and not changed["subtitlePath"]
    with TestClient(app.create_app(db.db_path())) as c:
        restored=c.get("/api/cut/1").json()
        assert restored["aspect"]=="16x9" and restored["previousOutputPath"]==str(video)
        assert video.is_file()


@pytest.mark.parametrize("mode",["missing","changed","valid"])
def test_motion_requires_exact_fresh_movie(session,tmp_path,monkeypatch,mode):
    original=media(session,tmp_path)
    config.save_config({"cutAgentAllowExec":True})
    def render(prompt, *, cwd, **kwargs):
        folder=Path(cwd)/"final"/"上传"
        shutil.copyfile(original,folder/"另一段.mp4")
        if mode!="missing":
            shutil.copyfile(original,folder/"视频（全平台）.mp4")
        if mode=="changed":
            assert session.patch("/api/cut/1",json={"pause_s":0.25}).is_success
        return dict(backend="test-double",model="fixture",text="模拟动效处理结束")
    monkeypatch.setattr(ai,"run_agent_execute",render)
    result=job_result(session,session.post("/api/cut/1/render",json={"mode":"motion"}))
    ep=session.get("/api/publish/episodes").json()["episodes"]
    if mode!="valid":
        assert result["state"]=="failed" and not ep
        assert not session.get("/api/cut/1").json()["outputPath"]
        return
    assert result["state"]=="done",result
    path=result["result"]["videoPath"]
    assert Path(path).name=="视频（全平台）.mp4"
    assert path==ep[0]["videoPath"]==session.get("/api/cut/1").json()["outputPath"]


def test_batch_requires_named_targets(session,monkeypatch):
    async def forbidden(*args,**kwargs):
        pytest.fail("空选或未知平台时不得触发发布工具")
    monkeypatch.setattr(publisher,"fill_platforms_batch",forbidden)
    for selection in ({},{"platforms":[]},{"platforms":["invalid-platform"]}):
        assert session.post("/api/publish/1/fill-batch",json=selection).status_code==400


def test_broken_config_returns_clear_conflict(session):
    path=config.config_path()
    path.write_text("broken: [\n","utf8")
    assert session.get("/api/bootstrap").json()["configStatus"]["warning"]
    assert session.put("/api/settings",json={"watchDir":"Inbox"}).status_code==409
    assert path.read_text("utf8")=="broken: [\n"


def test_local_onboarding_disables_background_and_execution(session):
    assert config.load_config()["proactiveEnabled"] is False
    config.save_config({"proactiveEnabled": True, "cutAgentAllowExec": True})
    r=session.post("/api/onboarding/complete",json={"localOnly":True,"platforms":["douyin"]})
    assert r.is_success, r.text
    c=session.get("/api/bootstrap").json()
    assert all(status["disabled"] for status in c["platformStatus"].values())
    assert not c["config"]["proactiveEnabled"] and not c["config"]["cutAgentAllowExec"]

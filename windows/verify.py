"""在隔离工作区验证打包后的服务、素材、剪辑、封面和重启。"""
import argparse
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import hashlib
import tempfile
import time
import threading
import tomllib

import httpx
from PIL import Image

if not __debug__:
    raise RuntimeError("验收依赖断言，请勿用 -O 启动。")
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("base", type=Path, help="Windows 构建目录")
parser.add_argument("voice", type=Path, nargs="?", help="已准备好的中文口播 WAV")
parser.add_argument("--model", type=Path, help="外置 Whisper Base 目录，仅供本次验收")
parser.add_argument("--reference", type=Path, help="本地完整参考库，含 catalog 和 static 两个目录")
parser.add_argument("--work-dir", type=Path, help="存放独立验收目录的位置，默认在构建目录旁")
args = parser.parse_args()
base = args.base.resolve()
voice = args.voice.resolve() if args.voice else None
reference = args.reference.resolve() if args.reference else None
model = args.model.resolve() if args.model else base / "Models/whisper-base"
py = base / "Runtime/python.exe"
assert py.is_file() and (base / "映序工坊.exe").is_file()
assert (base / "portable.flag").exists()
assert not (base / "Reference").exists() and not (base / "App/yingxu_studio/bundled_catalog").exists()
if reference:
    assert (reference / "catalog").is_dir() and (reference / "static").is_dir()
    assert len(list((reference / "static").rglob("*.mp4"))) == 438
if voice and not voice.is_file():
    parser.error("找不到指定的口播音频。")
if args.model or model.exists():
    for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt"):
        assert (model / name).is_file(), name
    with (model / "model.bin").open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9"
check_asr = bool(voice and model.is_dir())
work = (args.work_dir or base.parent).resolve()
work.mkdir(parents=True, exist_ok=True)
root = Path(tempfile.mkdtemp(prefix="验收 空间-", dir=work))
profile = root / "测试账户"
profile.mkdir()
temp = profile / "Temp"
temp.mkdir()
env = {**os.environ, "YINGXU_STUDIO_DATA": str(profile / "Workspace/Data"),
       "YINGXU_PROJECT_ROOT": str(profile / "Workspace/Projects"), "YINGXU_STUDIO_PROACTIVE": "0",
       "USERPROFILE": str(profile), "HOME": str(profile), "LOCALAPPDATA": str(profile / "Local"),
       "APPDATA": str(profile / "Roaming"), "TEMP": str(temp), "TMP": str(temp),
       "HF_HOME": str(profile / "HF"), "HF_HUB_OFFLINE": "1", "YINGXU_STUDIO_DEMO": "0",
       "PATH": str(Path(os.environ["SystemRoot"]) / "System32")}
env.pop("YINGXU_WHISPER_MODEL", None)
if args.model:
    env["YINGXU_WHISPER_MODEL"] = str(model)
for key in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY"):
    env.pop(key, None)


@contextlib.contextmanager
def boot():
    with (root/'运行日志.txt').open('ab') as log:
        p=subprocess.Popen([str(py),'-I','-B','-X','utf8','-m','yingxu_studio.desktop'],env=env,stdin=-1,stdout=-1,stderr=log,cwd=base)
        try:
            deadline = threading.Timer(90, p.kill)
            deadline.start()
            try:
                hello = p.stdout.readline().decode().strip().split()
            finally:
                deadline.cancel()
            assert len(hello) == 3 and hello[0] == "READY", f"服务启动失败，请查看 {root / '运行日志.txt'}"
            url='http://127.0.0.1:'+hello[1]
            with httpx.Client(base_url=url,timeout=120,trust_env=False) as c:
                assert c.get('/api/health').status_code==403
                c.headers.update({'X-YingXu-Session':hello[2]})
                assert c.get('/api/bootstrap',headers={'Origin':'https://example.org'}).status_code==403
                assert c.get('/api/health').json()['ok']
                yield c
        finally:
            p.stdin.close()
            try:
                if p.wait(timeout=60)!=0: raise RuntimeError(root)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
                raise
            assert not (profile/'Workspace/Data/desktop-session.json').exists()

def call(method,path,**opts):
    if not '/jobs/' in path: print(method,path,flush=True)
    res=client.request(method,path,**opts)
    if not res.is_success: raise ValueError((path,res.status_code,res.text[:500]))
    return res.json()

def job(kind,payload):
    j=call('POST',route+kind,json=payload)['job']
    for n in range(600):
        if n%30 == 0: print(j['state'], (j['logs'] or ['等待任务日志'])[-1],flush=True)
        if j['state']!='running': break
        time.sleep(.4)
        j=call('GET','/api/cut/jobs/'+j['id'])
    assert j['state']=='done',j
    return j['result']

print('验证目录',root,flush=True)
with boot() as client:
    boot_data=call('GET','/api/bootstrap')
    assert not boot_data['publishEpisodes'] and not boot_data['topics']
    compact = {"image": 3, "motion": 3, "video": 2, "cases": 0, "all": 8}
    assert boot_data["materials"]["counts"] == compact
    assert not boot_data["materials"]["hasLocalCatalog"]
    for kind in ("image", "motion", "video", "cases"):
        result = call("GET", "/api/materials", params={"kind": kind})
        assert result["total"] == len(result["items"]) == compact[kind]
        assert all(item["name"] and item["prompt"] and not item.get("video") and not item.get("preview")
                   for item in result["items"])
    assert client.get("/api/materials/asset?folder=styles&file=missing.webp").status_code == 404
    print("首次启动、会话隔离、空数据库及八条默认示例通过", flush=True)
    if reference:
        call("PUT", "/api/settings", json={"catalogDir": str(reference / "catalog"),
             "catalogStaticDir": str(reference / "static"), "makePreviewsDir": str(reference / "static/make-previews")})
        pictures = call("GET", "/api/materials?kind=image")
        assert pictures["hasLocalCatalog"]
        assert pictures["counts"] == {"image": 352, "motion": 258, "video": 124, "cases": 1922, "all": 2656}
        assert client.get(pictures["items"][0]["preview"]).is_success
        motions = []
        for start in (0, 200):
            motions += call("GET", f"/api/materials?kind=motion&offset={start}&limit=200")["items"]
        videos = call("GET", "/api/materials?kind=video&limit=200")["items"]
        assert len(motions) == 258 and len(videos) == 124
        assert all(item.get("video") for item in motions)
        clips = {v["video"] for item in motions + videos for v in item.get("variants") or [item]}
        assert len(clips) == 438 and all(clips)
        preview = client.get(motions[0]["video"], headers={"Range": "bytes=0-99"})
        assert preview.status_code == 206 and len(preview.content) == 100
        print("显式挂载参考库、全部 438 个预览地址、样片分段读取通过", flush=True)
    mcp=call('GET','/api/mcp/config')
    entry=tomllib.loads(mcp['tomlSnippet'])['mcp_servers']['yingxu-studio']
    assert entry==mcp['entry']
    msgs=[dict(jsonrpc='2.0',id=1,method='tools/list'),dict(jsonrpc='2.0',id=2,method='tools/call',params=dict(name='studio_get_status'))]
    pipe=subprocess.run([entry['command'],*entry['args']],text=True,input=''.join(json.dumps(x)+'\n' for x in msgs),capture_output=True,encoding='utf-8',check=True,timeout=120,env={**env,**entry['env']})
    a,b=map(json.loads,pipe.stdout.splitlines())
    assert len(a['result']['tools'])>=15
    assert not b['result']['isError'],str(b)[:240]
    print('MCP 状态联调通过，工具数',len(a['result']['tools']),flush=True)
    topic=call('POST','/api/topics',json={'title':'显卡与视频','body':'这是一篇测试稿'})
    call('PATCH','/api/topics/'+str(topic['id']),json={'body':'保存这份中文测试稿'})
    video=root/'原片 示例.mp4'
    audio = ["-i", str(voice)] if voice else ["-f", "lavfi", "-i", "sine=frequency=330:duration=10"]
    subprocess.run([str(base / "Tools/ffmpeg.exe"), "-v", "error", "-nostdin", "-y",
                    "-f", "lavfi", "-i", "testsrc2=s=640x360:r=24", *audio, "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(video)],
                   env=env, check=True, timeout=90)
    route='/api/cut/'+str(boot_data['cutProject']['id'])+'/'
    call('POST',route+'import-media',json={'video_path':str(video),'title':'显卡与视频'})
    if check_asr:
        tr=job('transcribe',{})
        assert tr['linesCount']>=1,tr
        text=''.join(x['text'] for x in call('GET','/api/bootstrap')['cutProject']['lines'])
        print('断网模式中文转写结果',text,flush=True)
        assert any(x in text for x in ['视频','視頻','显卡','顯卡','翻倍','速度']),text
    else:
        print("未同时提供模型和口播样本，本次仅验收 SRT 路径，不验证识别效果。", flush=True)
    srt=video.with_suffix('.srt')
    srt.write_text("1\n00:00:00,000 --> 00:00:02,200\n今天我们来测试视频剪辑。\n\n2\n00:00:02,750 --> 00:00:07,450\n算力翻倍，速度为何没有翻倍？\n",encoding='utf-8-sig')
    cp=call('POST',route+'import-media',json={'video_path':str(video),'title':'显卡与视频'})['cutProject']
    assert len(cp['lines'])==2
    before=cp["lines"][1]["text"]
    after="算力翻倍，视频速度为何没有翻倍？"
    req={"revision":cp["revision"],"source_file":str(video),"edits":[dict(i=cp["lines"][1]["i"],before=before,text=after)]}
    edited=call("PATCH",route+"captions",json=req)["cutProject"]
    assert edited["lines"][1]["text"]==after
    assert client.patch(route+"captions",json=req).status_code==409
    saved=call("POST",route+"export-srt")
    from yingxu_studio import cutter
    roundtrip=cutter.parse_srt(Path(saved["path"]))
    assert len(roundtrip["lines"]) == 2 and roundtrip["lines"][1]["text"] == after
    assert saved["count"]==2
    assert after in Path(saved["path"]).read_text("utf-8-sig") and after not in srt.read_text("utf-8-sig")
    print("手动校对、旧版本拒绝、独立字幕文件通过",flush=True)
    table=call('POST',route+'export-worktable')
    assert table['payload']['captions'][1]['text']==after
    assert Path(table['path']).exists()
    result=job('render',{'mode':'rough','burn_subs':True,'aspect':'16:9'})
    out=Path(result['videoPath'])
    final_srt=Path(result["subtitlePath"])
    assert final_srt.parent == out.parent and final_srt.name == "成片字幕.srt"
    assert len(cutter.parse_srt(final_srt)["lines"]) >= 2
    assert "视频速度" in final_srt.read_text("utf-8-sig").replace("\n","")
    assert call("GET",route[:-1])["subtitlePath"] == str(final_srt)
    print("成片时间轴字幕与剪辑台路径一致",flush=True)
    assert out.is_relative_to(profile / "Workspace/Projects") and out.stat().st_size > 10000
    media = json.loads(subprocess.check_output(
        [str(base / "Tools/ffprobe.exe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(out)],
        env=env, timeout=30))
    assert float(media["format"]["duration"]) > 0
    assert {"video", "audio"} <= {item["codec_type"] for item in media["streams"]}
    episode=call('GET','/api/publish/episodes')['episodes'][0]
    assert episode['episode']==1,episode['episode']
    print('导入同名字幕、镜头表、粗剪、生成首期发布单通过，成片字节数',out.stat().st_size,flush=True)
    data=call('POST',f"/api/publish/{episode['id']}/generate-covers",json={'mode':'local','headline':'算力翻倍，速度呢？'})
    for name,w,h in [('cover_v',3,4),('cover_h',4,3),('cover_169',16,9)]:
        with Image.open(data["covers"][name]) as img:
            img.load()
            assert abs(img.width/img.height-w/h) < .01
            print("封面", name, img.size)
    stream=client.get('/api/media/stream',params={'path':str(out)},headers={'Range':'bytes=0-127'})
    assert stream.status_code==206 and len(stream.content)==128
with boot() as client:
    boot_data=call('GET','/api/bootstrap')
    assert boot_data['topics'][0]['body']=='保存这份中文测试稿'
    assert len(boot_data['publishEpisodes'])==1
    assert Path(boot_data['cutProject']['outputPath'])==out
    assert boot_data['cutProject']['lines'][1]['text']==after
    print('重启读取中文稿件、视频和发布单通过')
print('本机集成验收通过。语音识别', '已验证' if check_asr else '未验证', '外部参考库', '已验证' if reference else '未挂载')

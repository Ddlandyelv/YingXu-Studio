from urllib.parse import parse_qs, urlsplit
import os
from pathlib import Path

import pytest
import tomllib
from fastapi.testclient import TestClient
from yingxu_studio import app, materials, mcp_server, config
from yingxu_studio.desktop import LocalSession


def test_compact_motion_previews():
    cfg = {"catalogDir": "", "catalogStaticDir": ""}
    motion = materials.get_materials(kind="motion", cfg=cfg, limit=200)
    assert not motion["hasLocalCatalog"]
    assert motion["total"] == 3 and not motion["hasMore"]
    assert all(item["name"] and item["prompt"] and not item["video"] for item in motion["items"])
    assert materials.resolve_asset("styles", "missing.webp", cfg=cfg) is None
    assert materials.resolve_asset("motion/poster", "../outside.png", cfg=cfg) is None


def test_motion_previews():
    root = os.environ.get("YINGXU_TEST_REFERENCE")
    if not root:
        pytest.skip("完整参考库为可选测试输入，请设置 YINGXU_TEST_REFERENCE。")
    ref = Path(root)
    assert (ref / "catalog").is_dir() and (ref / "static").is_dir()
    cfg = {"catalogDir": str(ref / "catalog"), "catalogStaticDir": str(ref / "static"),
           "makePreviewsDir": str(ref / "static/make-previews")}
    items=[]
    for offset in (0,200):
        items.extend(materials.get_materials(kind="motion",cfg=cfg,limit=200,offset=offset)['items'])
    assert len(items)==258 and all(x.get('video') for x in items)
    clips=set()
    for item in items+materials.get_materials(kind='video',cfg=cfg,limit=200)['items']:
        for variant in item.get('variants') or [item]:
            url=variant['video']
            params=parse_qs(urlsplit(url).query)
            p=materials.resolve_asset(params['folder'][0],params['file'][0],cfg=cfg)
            assert p and p.stat().st_size>128
            clips.add(p)
    assert len(clips)==438
    assert materials.resolve_asset("motion/poster", "../outside.png",cfg=cfg) is None


def test_production_default_is_empty_and_persistent(tmp_path,monkeypatch):
    monkeypatch.delenv('YINGXU_STUDIO_DEMO',raising=False)
    monkeypatch.setenv('YINGXU_DESKTOP','1')
    cfg=mcp_server.get_mcp_client_config()
    assert tomllib.loads(cfg["tomlSnippet"])["mcp_servers"]["yingxu-studio"]==cfg["entry"]
    assert cfg['entry']['env']['YINGXU_DESKTOP_CLIENT']=='1'
    url='http://127.0.0.1:18792'
    headers={'X-YingXu-Session':'test-only'}
    for i in range(2):
        api=LocalSession(app.create_app(tmp_path/'db.sqlite'),18792,'test-only')
        with TestClient(api,base_url=url) as client:
            assert client.get('/api/bootstrap').status_code==403
            assert client.get('/api/bootstrap',headers={**headers,'Origin':'https://example.org'}).status_code==403
            boot=client.get('/api/bootstrap',headers=headers).json()
            assert not boot['publishEpisodes']
            assert len(boot['topics'])==i
            if i==0:
                assert client.post('/api/topics',json={'title':'测试草稿'},headers=headers).is_success
            else:
                assert boot['topics'][0]['title']=='测试草稿'

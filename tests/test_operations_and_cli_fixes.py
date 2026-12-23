"""测试：真实抖音 CLI 作品结构解析、CLI+CDP 无损融合、运营漏斗与评论商机闭环、AI 分身接口护栏。"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from yingxu_studio import app as app_mod, cdp, config, db, metrics, operations, platform_cli

# 各测试共用合成的 64 位作品编号，同时检验 JSON 数字与数据库文本之间的转换。
SAMPLE_WORK_ID = (1_792_459_468 << 32) | 101

def test_real_douyin_aweme_list_schema_and_non_clobber_views(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty"), "platformTransportMode": "cli_first"})
    conn = db.connect(tmp_path / "data" / "studio.db")
    db.init_db(conn)

    # 1. 先存入一条已有 CDP 播放量与 2s/5s 留存的抖音作品
    metrics.upsert_works(conn, [{
        "platform": "douyin",
        "work_id": str(SAMPLE_WORK_ID),
        "title": "合成测试作品：如何安排镜头顺序",
        "published_at": "2026-11-20",
        "published_ts": 1792459468,
        "views": 48500,
        "likes": 310,
        "comments": 20,
        "favorites": 180,
        "shares": 45,
        "raw": {"ret_2s": 69.2, "ret_5s": 46.8, "fans_gain": 142},
    }])

    ad = platform_cli.get_adapter("douyin")
    assert ad is not None
    monkeypatch.setattr(ad, "status", lambda use_cache=True: {"platform": "douyin", "installed": True, "loggedIn": True, "ready": True, "openId": "test_open_id_01", "hint": "就绪"})

    # 2. 模拟真实 douyin-open-cli video list 的 AwemeList 嵌套响应（无 play_count）
    real_payload = {
        "ok": True,
        "data": {
            "err_no": 0,
            "data": {
                "AwemeList": [{
                    "ItemInfo": {
                        "BaseInfo": {
                            "Id": SAMPLE_WORK_ID,
                            "CreateTime": 1792459468,
                            "ItemTitle": "合成测试作品：如何安排镜头顺序",
                        },
                        "ShareInfo": {"Url": f"https://www.iesdouyin.com/share/video/{SAMPLE_WORK_ID}/"},
                        "StatisticsInfo": {
                            "DiggCountI64": 520,
                            "CommentCountI64": 53,
                            "ShareCountI64": 88,
                            "CollectCount": 290,
                        },
                    }
                }]
            },
        },
    }
    monkeypatch.setattr(ad, "run_cmd", lambda args, timeout_s=30.0: (0, real_payload, ""))
    # Chrome 离线时不应强拉 Chrome，且不得把已有播放量覆盖为 0
    monkeypatch.setattr(cdp, "chrome_status", lambda cfg=None: {"online": False, "port": 9333})
    monkeypatch.setattr(cdp, "ensure_chrome", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("Chrome 离线时不应强拉")))

    works = ad.collect_works(count=5)
    assert works and len(works) == 1
    assert works[0]["work_id"] == str(SAMPLE_WORK_ID)
    assert works[0]["likes"] == 520
    assert works[0]["comments"] == 53
    assert works[0]["views"] == 0

    res = asyncio.run(metrics.collect_all_works(conn, cfg={"platformTransportMode": "cli_first"}, target_platforms=["douyin"]))
    assert res["platforms"]["douyin"]["transport"] == "official_cli"
    row = conn.execute("SELECT views, likes, comments, raw_json FROM platform_works WHERE platform='douyin' AND work_id=?", (str(SAMPLE_WORK_ID),)).fetchone()
    assert row["views"] == 48500  # 历史播放量完好保留，绝不被 0 覆盖
    assert row["likes"] == 520    # 最新互动已同步
    assert row["comments"] == 53
    raw = json.loads(row["raw_json"])
    assert raw["ret_2s"] == 69.2  # 历史 2s/5s 留存完好保留
    assert raw["ret_5s"] == 46.8


def test_comment_classification_and_compliance_guardrail() -> None:
    c1 = operations.classify_comment("功能清单发我一份")
    assert c1["intent"] == "high_intent" and c1["tag"] == "求清单/教程"

    c2 = operations.classify_comment("请问1v1咨询怎么收费多少钱")
    assert c2["intent"] == "high_intent" and c2["tag"] == "问价格/咨询"

    c3 = operations.classify_comment("这个接入抖音会不会封号啊？")
    assert c3["intent"] == "question" and c3["tag"] == "痛点提问"

    c4 = operations.classify_comment("太牛了支持")
    assert c4["intent"] == "general"

    assert operations.check_reply_compliance("整理好了，点我头像私信发「清单」马上发你")["safe"] is True
    assert operations.check_reply_compliance("加我微信 test_id_01 发你")["safe"] is False
    assert operations.check_reply_compliance("点击 https://example.invalid/demo 领取")["safe"] is False
    sample_phone = "13" + "0" * 9
    assert operations.check_reply_compliance(f"电话 {sample_phone} 联系")["safe"] is False


def test_operations_end_to_end_closed_loop_api(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty")})
    db_file = tmp_path / "data" / "studio.db"
    client = TestClient(app_mod.create_app(db_file, start_proactive=False))

    # 写入 1 条真实抖音作品
    conn = db.connect(db_file)
    metrics.upsert_works(conn, [{
        "platform": "douyin",
        "work_id": str(SAMPLE_WORK_ID),
        "title": "合成测试作品：如何安排镜头顺序",
        "published_at": "2026-11-20",
        "published_ts": 1792459468,
        "views": 10000,
        "likes": 400,
        "comments": 53,
    }])
    conn.close()

    ad = platform_cli.get_adapter("douyin")
    assert ad is not None
    # 验证 v1.0.11 下默认评论接口已标记下线并可安全走手动登记闭环
    assert ad.supports("comments") is False
    r_ret = client.post("/api/ops/comments/sync", json={"limitWorks": 5})
    assert r_ret.status_code == 200 and r_ret.json()["ok"] is False and r_ret.json().get("retired") is True

    # 模拟支持评论接口的适配器，验证完整扫描与合规回复链路
    monkeypatch.setattr(ad, "capabilities", {**ad.capabilities, "comments": True})
    monkeypatch.setattr(ad, "status", lambda use_cache=True: {"platform": "douyin", "installed": True, "loggedIn": True, "ready": True, "openId": "test_open_id_01", "hint": "就绪"})
    monkeypatch.setattr(ad, "list_comments", lambda vid, page_size=30, cursor=0: {
        "ok": True,
        "total": 3,
        "comments": [
            {"comment_id": "c1", "video_id": vid, "nickname": "示例访客甲", "text": "功能清单求发一份！", "digg_count": 5, "reply_count": 0, "create_time": 1796300000},
            {"comment_id": "c2", "video_id": vid, "nickname": "示例访客乙", "text": "这个怎么部署到自己电脑上呀？", "digg_count": 2, "reply_count": 0, "create_time": 1796300100},
            {"comment_id": "c3", "video_id": vid, "nickname": "示例访客丙", "text": "厉害了", "digg_count": 1, "reply_count": 0, "create_time": 1796300200},
        ],
    })
    monkeypatch.setattr(ad, "reply_comment", lambda vid, cid, text, confirmed=False: {"ok": True, "videoId": vid, "commentId": cid, "text": text})

    # 1. 扫描评论
    r_sync = client.post("/api/ops/comments/sync", json={"limitWorks": 5})
    assert r_sync.status_code == 200
    body = r_sync.json()
    assert body["ok"] is True
    assert body["synced"] == 3
    assert body["highIntentNew"] == 1
    assert body["overview"]["funnel"]["highIntent"] == 1
    assert body["overview"]["funnel"]["intentPer1kViews"] == 0.1

    # 2. 未确认或含违规词时必须拦截
    r_unconf = client.post("/api/ops/comments/reply", json={"workId": str(SAMPLE_WORK_ID), "commentId": "c1", "text": "私信我", "confirmed": False})
    assert r_unconf.status_code == 400
    r_unsafe = client.post("/api/ops/comments/reply", json={"workId": str(SAMPLE_WORK_ID), "commentId": "c1", "text": "加我微信发你", "confirmed": True})
    assert r_unsafe.status_code == 400

    # 3. 合规确认回复
    r_rep = client.post("/api/ops/comments/reply", json={
        "workId": str(SAMPLE_WORK_ID),
        "commentId": "c1",
        "text": "整理好啦，点我头像私信发「清单」马上发你！",
        "templateKey": "dm_guide",
        "confirmed": True,
    })
    assert r_rep.status_code == 200
    assert r_rep.json()["overview"]["funnel"]["highIntentReplied"] == 1

    # 4. 一键转咨询客户 CRM + 一键转痛点选题
    r_cli = client.post("/api/ops/comments/to-client", json={"workId": str(SAMPLE_WORK_ID), "commentId": "c1"})
    assert r_cli.status_code == 200
    assert r_cli.json()["client"]["name"] == "示例访客甲"
    assert "合成测试作品" in r_cli.json()["client"]["source"]
    assert r_cli.json()["overview"]["funnel"]["convertedFromComments"] == 1
    assert r_cli.json()["overview"]["templateStats"][0]["converted"] == 1

    r_top = client.post("/api/ops/comments/to-topic", json={"workId": str(SAMPLE_WORK_ID), "commentId": "c2"})
    assert r_top.status_code == 200
    assert r_top.json()["topicId"] > 0

    # 5. AI 分身场景接口护栏：拒绝群聊与未确认写入
    r_grp = client.post("/api/ops/avatar/scene", json={"scene": "im_group_chat", "enable": True, "confirmed": True})
    assert r_grp.status_code == 400
    r_av_no = client.post("/api/ops/avatar/scene", json={"scene": "format", "enable": True, "confirmed": False})
    assert r_av_no.status_code == 400


def test_comment_intelligence_reclassify_and_batch_reply(tmp_path: Path, monkeypatch) -> None:
    """验证升级版分类器捞回遗漏线索、需求聚类统计摘要、批量回复确认门禁与去重跳过。"""
    assert operations.classify_comment("已三连，ai日报")["intent"] == "high_intent"
    assert operations.classify_comment("是否可以指导一下我啊")["tag"] == "问价格/咨询"
    assert operations.classify_comment("每月400买了两台电脑弄本地部署但没有赚钱")["intent"] == "question"

    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    config.save_config({"obsidianPath": str(tmp_path / "empty")})
    db_file = tmp_path / "data" / "studio.db"
    client = TestClient(app_mod.create_app(db_file, start_proactive=False))

    conn = db.connect(db_file)
    ts = db.now_iso()
    for cid, author, txt in [
        ("c10", "小王", "AI日报和开源地址，已一键三连"),
        ("c11", "小李", "每月400买了两台电脑但到现在还没有赚钱"),
        ("c12", "小张", "哥你头像怎么没了"),
        ("c13", "小赵", "怎么没有头像了"),
    ]:
        conn.execute(
            """INSERT INTO comment_leads(platform, work_id, comment_id, work_title, author_name, text, digg_count, reply_count, comment_ts, intent, intent_tag, intent_score, status, draft_reply, template_key, collected_at, updated_at)
               VALUES ('douyin','999',?,?,?,'',0,0,1796300000,'general','泛互动',20,'pending','','dm_guide',?,?)""",
            (cid, "测试作品", author, ts, ts),
        )
        conn.execute("UPDATE comment_leads SET text=? WHERE comment_id=?", (txt, cid))
    conn.commit()
    conn.close()

    # 1. 重跑分类捞出之前归在 general 的真实线索
    r_rec = client.post("/api/ops/comments/reclassify")
    assert r_rec.status_code == 200
    rec = r_rec.json()
    assert rec["newlySurfaced"] >= 3
    intel = rec["overview"]["intelligence"]
    cluster_ids = {c["id"] for c in intel["clusters"]}
    assert "daily_open" in cluster_ids
    assert "monetize_pain" in cluster_ids
    assert "account_alert" in cluster_ids
    assert len(intel["insights"]) >= 2

    # 2. 批量回复未确认必须拦截
    r_no = client.post("/api/ops/comments/batch-reply", json={"items": [{"workId": "999", "commentId": "c10", "text": "私信发清单"}], "confirmed": False})
    assert r_no.status_code == 400

    # 3. 批量回复确认后跳过违规词、发送合规条目
    ad = platform_cli.get_adapter("douyin")
    assert ad is not None
    sent_log: list[str] = []
    monkeypatch.setattr(ad, "reply_comment", lambda vid, cid, text, confirmed=False: (sent_log.append(cid) or {"ok": True, "videoId": vid, "commentId": cid, "text": text}))

    r_ok = client.post("/api/ops/comments/batch-reply", json={
        "confirmed": True,
        "delaySec": 0.0,
        "items": [
            {"workId": "999", "commentId": "c10", "text": "感谢三连，点我头像私信发「清单」马上发你。", "templateKey": "dm_guide"},
            {"workId": "999", "commentId": "c11", "text": "加我微信发你", "templateKey": "dm_guide"},
        ],
    })
    assert r_ok.status_code == 200
    b = r_ok.json()
    assert b["sent"] == 1
    assert b["skipped"] == 1
    assert sent_log == ["c10"]

    # 4. 手动复制粘贴后登记已回复（含合规拦截 + L3 状态更新）
    r_mr_bad = client.post("/api/ops/comments/mark-replied", json={"workId": "999", "commentId": "c11", "text": "加微信发你"})
    assert r_mr_bad.status_code == 400
    r_mr_ok = client.post("/api/ops/comments/mark-replied", json={
        "workId": "999",
        "commentId": "c11",
        "text": "卡点往往在先锁定谁愿意为结果付钱，点我头像私信发我一句话现状。",
        "templateKey": "pain_probe",
    })
    assert r_mr_ok.status_code == 200
    assert r_mr_ok.json()["ok"] is True
    assert r_mr_ok.json()["overview"]["commentApiAvailable"] is False

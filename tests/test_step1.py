"""Step 1 自动化测试：配置、SQLite 持久化、Obsidian 只读扫描、本地 AI CLI 命令构造、FastAPI 接口与 worktable.json 导出。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from yingxu_studio import ai, app as app_mod, config, vault


def test_vault_scan_and_path_traversal(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    vroot = tmp_path / "vault"
    (vroot / "006_ai daily newsletter").mkdir(parents=True)
    (vroot / "003_原始输出").mkdir(parents=True)
    (vroot / "006_ai daily newsletter" / "26-11-22.md").write_text("---\ntitle: test\n---\n# 今日 AI 日报\n内容正文测试。", encoding="utf-8")
    (vroot / "003_原始输出" / "idea.md").write_text("# 一人公司全流程\n这是我的原始思考。", encoding="utf-8")

    cfg = config.save_config({"obsidianPath": str(vroot)})
    st = vault.vault_status(cfg)
    assert st["mounted"] is True
    assert st["counts"]["newsletter"] == 1
    assert st["counts"]["writing"] == 1

    news = vault.scan_bucket("newsletter", cfg=cfg)
    assert len(news) == 1
    assert news[0]["title"] == "今日 AI 日报"
    assert "内容正文测试" in news[0]["excerpt"]

    # 路径穿越防护
    assert vault.read_note("../../etc/passwd", cfg=cfg) is None
    ok_note = vault.read_note("003_原始输出/idea.md", cfg=cfg)
    assert ok_note is not None and ok_note["title"] == "一人公司全流程"


def test_ai_cli_builders_and_gemini_fallback() -> None:
    g_argv = ai.build_gemini_argv("hello", model="neon")
    assert "-m" in g_argv and "neon" in g_argv and "-p" in g_argv

    calls = []

    def fake_runner(argv, **kwargs):
        calls.append(argv)
        if "-m" in argv:
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="Error: model neon not found")
        return subprocess.CompletedProcess(argv, 0, stdout="Loaded cached credentials.\nOK_RESULT", stderr="")

    res = ai.run_prompt("hi", cfg={"aiBackend": "gemini", "aiModel": "neon"}, runner=fake_runner)
    assert len(calls) == 2
    assert res["text"] == "OK_RESULT"
    assert res["backend"] == "gemini"


def test_fastapi_step1_crud_and_worktable_export(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    vroot = tmp_path / "vault"
    (vroot / "006_ai daily newsletter").mkdir(parents=True)
    (vroot / "006_ai daily newsletter" / "26-11-22.md").write_text("# 测试日报\nhello", encoding="utf-8")
    config.save_config({"obsidianPath": str(vroot), "projectRoot": str(tmp_path / "exports"), "aiBackend": "gemini", "aiModel": "neon"})

    client = TestClient(app_mod.create_app(tmp_path / "data" / "studio.db"))

    # health & bootstrap
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["active_ai"] == {"backend": "gemini", "model": "neon"}

    b = client.get("/api/bootstrap").json()
    assert b["vaultStatus"]["mounted"] is True
    assert len(b["vault"]["newsletter"]) == 1
    assert len(b["topics"]) >= 1

    # create & finalize topic
    created = client.post("/api/topics", json={"title": "测试新选题", "source_ref": "Obsidian"}).json()
    tid = created["id"]
    updated = client.patch(f"/api/topics/{tid}", json={"body": "测试口播稿正文", "finalize": True}).json()
    assert updated["final_at"] is not None
    assert updated["stage"] == "剪"

    # export real worktable.json
    cut_id = b["cutProject"]["id"]
    exp = client.post(f"/api/cut/{cut_id}/export-worktable").json()
    assert exp["ok"] is True
    wt_file = Path(exp["path"])
    assert wt_file.is_file()
    saved = json.loads(wt_file.read_text(encoding="utf-8"))
    assert saved["schema"] == "yingxu-studio/worktable/v1"
    assert len(saved["shots"]) >= 1


def test_newsletter_issue_parser_and_original_matching(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("YINGXU_STUDIO_DATA", str(tmp_path / "data"))
    vroot = tmp_path / "vault"
    news_dir = vroot / "006_ai daily newsletter"
    news_dir.mkdir(parents=True)
    # 合成链接保留真实平台的 URL 结构，供站点识别和原文匹配使用。
    sample_post = f"https://x.com/yx_demo_news/status/{10**18 + 31}"
    (news_dir / "26-11-22.md").write_text(
        f"""# AI Daily Newsletter — 2026-11-22

## 快讯

### 底层工具

- **合成资讯组** | [示例接口增加审阅支持]({sample_post})
  本次示例展示自动整理与人工审阅如何衔接。

### 工作流

- **合成发行组** | [示例工具 v2.1.3](https://github.com/yx-demo-org/yx-demo-app/releases/tag/v2.1.3)
  新版增加企业组织登录和内置图表。

## 深读

### [示例工具 v2.1.3](https://github.com/yx-demo-org/yx-demo-app/releases/tag/v2.1.3)

这是一段更详细的深读分析。

## 视频更新

### YouTube

- **合成演示频道** | [视频演示](https://www.youtube.com/watch?v=YX_DEMO_001)
  演示完整工作流。
""",
        encoding="utf-8",
    )
    items_root = tmp_path / "processed"
    item_file = items_root / "26-11-22" / "demo" / "example.md"
    item_file.parent.mkdir(parents=True)
    item_file.write_text(
        f"""---
url: {sample_post}
---

# 合成资讯组的示例接口增加审阅支持

示例用途
- 核对镜头顺序
- 整理剪辑建议
""",
        encoding="utf-8",
    )
    config.save_config({"obsidianPath": str(vroot), "newsletterItemsPath": str(items_root)})
    client = TestClient(app_mod.create_app(tmp_path / "data" / "studio.db"))

    res = client.get("/api/source/newsletter").json()
    iss = res["issue"]
    assert iss["day"] == "2026-11-22"
    assert iss["total"] == 3
    assert iss["parts"][0]["name"] == "快讯"
    assert iss["parts"][0]["count"] == 2
    assert iss["parts"][0]["groups"][0]["name"] == "底层工具"
    first = iss["parts"][0]["groups"][0]["items"][0]
    assert first["site"] == "X"
    assert first["hasOriginal"] is True

    detail = client.get(f"/api/source/newsletter/item?day=2026-11-22&id={first['id']}").json()
    assert "核对镜头顺序" in detail["original"]

    second = iss["parts"][0]["groups"][1]["items"][0]
    assert second["hasDeep"] is True
    detail2 = client.get(f"/api/source/newsletter/item?day=2026-11-22&id={second['id']}").json()
    assert "深读分析" in detail2["deep"]

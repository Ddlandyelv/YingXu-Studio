"""对标爆款库与 AI 爆款拆解引擎（读取 Obsidian 002_对标内容 + SQLite 对标账号/新增拆解）。

支持：
1. 只读解析 Obsidian 对标文件夹中的真实拆解笔记（author / likes / multiple_of_median / source / 主线 / 为什么爆 / 完整逐字稿）；
2. 管理追踪的对标账号（SQLite benchmark_accounts），支持添加抖音/B站/YouTube 对标账号并通过专用 Chrome 抓最新作品算倍数；
3. 调用本机 Coding Agent（Gemini CLI / Claude Code / Codex）对任意视频/逐字稿一键生成结构化《爆款拆解报告》并持久化到 SQLite。
"""
from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

import httpx

from . import ai, cdp, config, db, vault

CN = timezone(timedelta(hours=8))


def _extract_section(body: str, heading: str) -> str:
    m = re.search(rf"^##\s*{re.escape(heading)}\s*\n(.*?)(?=^##\s|\Z)", body, re.M | re.S)
    return m.group(1).strip() if m else ""


def _parse_benchmark_md(path: Path) -> dict[str, Any] | None:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    meta, body = vault.parse_frontmatter(raw)
    title = str(meta.get("title") or "").strip()
    if not title:
        hm = re.search(r"^#\s+(.+)$", body, re.M)
        title = hm.group(1).strip() if hm else path.stem
    author = str(meta.get("author") or "").strip()
    if not author:
        # 从文件名 "2026-08-27 dontbesilent 聊赚钱 ..." 提取
        fm = re.match(r"^\d{4}-\d{2}-\d{2}\s+(\S+)", path.stem)
        author = fm.group(1) if fm else "对标账号"
    source = str(meta.get("source") or meta.get("url") or "").strip()
    published = str(meta.get("published") or meta.get("date") or "").strip()
    if not published:
        dm = re.match(r"^(\d{4}-\d{2}-\d{2})", path.stem)
        published = dm.group(1) if dm else ""
    day = published[:10] if len(published) >= 10 else ""
    try:
        likes = int(float(str(meta.get("likes") or "0").replace(",", "")))
    except ValueError:
        likes = 0
    try:
        mult = round(float(str(meta.get("multiple_of_median") or "0")), 1)
    except ValueError:
        mult = 0.0

    plat = "douyin"
    low_src = source.lower()
    if "bilibili" in low_src:
        plat = "bilibili"
    elif "youtube" in low_src or "youtu.be" in low_src:
        plat = "youtube"
    elif "xiaohongshu" in low_src or "xhslink" in low_src:
        plat = "xhs"
    elif "x.com" in low_src or "twitter.com" in low_src:
        plat = "x"

    mainline = _extract_section(body, "主线")
    why_hit = _extract_section(body, "为什么爆")
    # 摘要优先取主线，再取正文首段
    excerpt = (mainline or why_hit or vault._excerpt_of(body))[:180]
    return {
        "id": f"md:{path.name}",
        "kind": "vault",
        "title": title,
        "author": author,
        "platform": plat,
        "url": source,
        "published": day,
        "likes": likes,
        "multiple": mult,
        "mainline": mainline,
        "whyHit": why_hit,
        "excerpt": excerpt,
        "path": str(path),
        "body": body[:24000],
    }


def list_benchmarks(
    conn: sqlite3.Connection,
    *,
    cfg: dict[str, Any] | None = None,
    author: str = "",
    sort: str = "latest",
    limit: int = 120,
) -> dict[str, Any]:
    cfg = cfg or config.load_config()
    vroot = Path(str(cfg.get("obsidianPath") or "")).expanduser()
    bench_folder_name = str((cfg.get("obsidianFolders") or {}).get("benchmarks") or "002_对标内容")
    bdir = vroot / bench_folder_name

    items: list[dict[str, Any]] = []
    if bdir.is_dir():
        for p in sorted(bdir.glob("*.md"), key=lambda x: x.name, reverse=True):
            parsed = _parse_benchmark_md(p)
            if parsed:
                items.append(parsed)

    # 合并 SQLite 中新增抓取或 AI 拆解的对标条目
    rows = conn.execute(
        """SELECT id, title, author, platform, url, published, likes, multiple, mainline, why_hit, body, created_at
           FROM benchmark_items ORDER BY id DESC"""
    ).fetchall()
    seen_urls = {it["url"] for it in items if it.get("url")}
    for r in rows:
        if r["url"] and r["url"] in seen_urls:
            continue
        items.append({
            "id": f"db:{r['id']}",
            "kind": "db",
            "title": r["title"],
            "author": r["author"],
            "platform": r["platform"],
            "url": r["url"],
            "published": (r["published"] or r["created_at"] or "")[:10],
            "likes": int(r["likes"] or 0),
            "multiple": round(float(r["multiple"] or 0), 1),
            "mainline": r["mainline"] or "",
            "whyHit": r["why_hit"] or "",
            "excerpt": (r["mainline"] or r["why_hit"] or (r["body"] or "")[:160])[:180],
            "path": "",
            "body": r["body"] or "",
        })

    # 统计全部对标作者（按作品数排序）
    author_counts: dict[str, int] = {}
    for it in items:
        a = it["author"]
        author_counts[a] = author_counts.get(a, 0) + 1
    authors = [{"name": a, "count": c} for a, c in sorted(author_counts.items(), key=lambda kv: (-kv[1], kv[0]))]

    # 追踪的对标账号表（含对标 benchmark 与老师 teacher 分类）
    tracked = [
        dict(r)
        for r in conn.execute(
            """SELECT id, name, platform, url, kind, followers, last_fetched_at, last_synced_iso, works_count
               FROM benchmark_accounts
               ORDER BY CASE kind WHEN 'teacher' THEN 1 ELSE 0 END, id DESC"""
        ).fetchall()
    ]
    kind_by_author = {str(t["name"]): str(t.get("kind") or "benchmark") for t in tracked}
    for it in items:
        it["accountKind"] = kind_by_author.get(str(it.get("author") or ""), "benchmark")

    filtered = [it for it in items if not author or it["author"] == author]
    if sort == "likes":
        filtered.sort(key=lambda x: (x["likes"], x["multiple"], x["published"]), reverse=True)
    elif sort == "multiple":
        filtered.sort(key=lambda x: (x["multiple"], x["likes"], x["published"]), reverse=True)
    else:
        filtered.sort(key=lambda x: (x["published"], x["multiple"], x["likes"]), reverse=True)

    hit_3x = sum(1 for it in items if (it.get("multiple") or 0) >= 3.0)
    # 列表返回精简字段（不含 2 万字全文，点开单条再读详情）
    slim = [{k: v for k, v in it.items() if k != "body"} for it in filtered[:limit]]
    return {
        "folder": str(bdir),
        "mounted": bdir.is_dir(),
        "total": len(items),
        "hit3x": hit_3x,
        "authors": authors,
        "tracked": tracked,
        "items": slim,
    }


def get_benchmark_detail(conn: sqlite3.Connection, item_id: str, *, cfg: dict[str, Any] | None = None) -> dict[str, Any] | None:
    cfg = cfg or config.load_config()
    if item_id.startswith("md:"):
        fname = item_id[3:]
        vroot = Path(str(cfg.get("obsidianPath") or "")).expanduser()
        bench_folder_name = str((cfg.get("obsidianFolders") or {}).get("benchmarks") or "002_对标内容")
        bdir = (vroot / bench_folder_name).resolve()
        target = (bdir / fname).resolve()
        if bdir not in target.parents or not target.is_file():
            return None
        return _parse_benchmark_md(target)
    if item_id.startswith("db:"):
        try:
            rid = int(item_id[3:])
        except ValueError:
            return None
        r = conn.execute("SELECT * FROM benchmark_items WHERE id=?", (rid,)).fetchone()
        if not r:
            return None
        structured = None
        kv_row = conn.execute("SELECT v FROM kv WHERE k=?", (f"bm_report:{r['id']}",)).fetchone()
        if kv_row and kv_row["v"]:
            try:
                structured = json.loads(kv_row["v"])
            except Exception:
                structured = None
        return {
            "id": f"db:{r['id']}",
            "kind": "db",
            "title": r["title"],
            "author": r["author"],
            "platform": r["platform"],
            "url": r["url"],
            "published": (r["published"] or r["created_at"] or "")[:10],
            "likes": int(r["likes"] or 0),
            "multiple": round(float(r["multiple"] or 0), 1),
            "mainline": r["mainline"] or "",
            "whyHit": r["why_hit"] or "",
            "excerpt": (r["mainline"] or r["why_hit"] or "")[:180],
            "body": r["body"] or "",
            "structured": structured,
        }
    return None


_SHORT_HOSTS = {"v.douyin.com", "xhslink.com", "b23.tv", "youtu.be", "t.co", "vt.tiktok.com"}
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s<>\"'，。！？；、）】》]+")
_TIKHUB_BASE = "https://api.tikhub.io"


def _extract_first_url(text: str) -> str:
    m = _URL_IN_TEXT_RE.search(text or "")
    return m.group(0).rstrip(".,;:!?)}]>") if m else ""


def _expand_short_url(url: str) -> str:
    try:
        with httpx.Client(follow_redirects=True, timeout=10.0, headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"}) as cli:
            r = cli.get(url)
            return str(r.url) or url
    except Exception:
        return url


def _tikhub_get(api_key: str, path: str, params: dict[str, Any]) -> dict[str, Any]:
    with httpx.Client(timeout=18.0, headers={"Authorization": f"Bearer {api_key.strip()}"}) as cli:
        r = cli.get(f"{_TIKHUB_BASE}{path}", params=params)
        r.raise_for_status()
        j = r.json()
        return j.get("data") if isinstance(j.get("data"), dict) else (j if isinstance(j, dict) else {})


async def _resolve_author_via_cdp(url: str, platform: str, cfg: dict[str, Any]) -> tuple[str, str, int]:
    """免费本地兜底：用专用 Chrome 打开单条视频或主页链接，自动提取作者主页链接与昵称。"""
    st = cdp.chrome_status(cfg)
    if not st["online"]:
        st = cdp.ensure_chrome(cfg, foreground=False)
    found: dict[str, Any] = {"url": "", "name": "", "followers": 0}
    async with cdp.CDPClient(st["ws_url"], cmd_timeout=18.0) as client:
        async def fn(sid: str, _tid: str) -> None:
            await asyncio.sleep(3.5)
            js = """(() => {
              const out = { url: '', name: '', title: document.title || '' };
              const sels = ['a[href*="/user/MS4w"]', 'a[href*="/user/profile/"]', 'a[href*="space.bilibili.com/"]', 'a[href*="/@"]'];
              for (const s of sels) {
                for (const a of document.querySelectorAll(s)) {
                  const href = a.href || '';
                  if (!href || href.includes('/user/self')) continue;
                  out.url = href.split('?')[0];
                  const txt = (a.innerText || a.getAttribute('title') || '').replace(/\\s+/g, ' ').trim();
                  if (txt && txt.length <= 40 && !/^(关注|私信|主页|作品)$/.test(txt)) out.name = txt;
                  if (out.url && out.name) return out;
                }
              }
              if (!out.name && out.title) {
                out.name = out.title.replace(/[-_｜|].*$/, '').trim().slice(0, 32);
              }
              return out;
            })()"""
            res = await client.evaluate(sid, js)
            if isinstance(res, dict):
                found["url"] = str(res.get("url") or "").strip()
                found["name"] = str(res.get("name") or "").strip()

        await client.with_tab(url, fn, wait_s=0.0)
    return found["url"], found["name"], int(found["followers"] or 0)


async def resolve_benchmark_input(raw_input: str, *, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """Topic Studio 同款智能填对标解析器：支持主页链接、手机整段分享文案、短链，以及单条视频/笔记/推文链接自动反查作者 Profile。"""
    cfg = cfg or config.load_config()
    tikhub_key = str(cfg.get("tikhubOptionalKey") or "").strip()
    text = (raw_input or "").strip()
    if not text:
        raise ValueError("请粘贴博主主页链接、手机分享文案或任意一条作品链接")

    # 1. 裸 @handle → X
    if re.fullmatch(r"@[A-Za-z0-9_]{1,15}", text):
        handle = text[1:]
        return {
            "ok": True,
            "platform": "x",
            "name": handle,
            "url": f"https://x.com/{handle}",
            "externalId": handle,
            "followers": 0,
            "fromVideo": False,
            "via": "direct",
        }

    raw_url = _extract_first_url(text) or (text if text.startswith(("http://", "https://")) else "")
    if not raw_url:
        raise ValueError("未识别到有效链接，请粘贴抖音/小红书/B站/YouTube/X 的主页链接或单条作品链接")

    parsed = urlparse(raw_url)
    host = (parsed.hostname or "").lower()
    if host in _SHORT_HOSTS:
        raw_url = _expand_short_url(raw_url)
        parsed = urlparse(raw_url)
        host = (parsed.hostname or "").lower()
    path = unquote(parsed.path or "")

    # 2. 抖音（主页 or 单条视频反查作者）
    if host in {"douyin.com", "www.douyin.com", "iesdouyin.com", "www.iesdouyin.com"}:
        m_user = re.search(r"/(?:share/)?user/([A-Za-z0-9_.-]+)", path)
        if m_user and m_user.group(1) != "self":
            sec_uid = m_user.group(1)
            prof_url = f"https://www.douyin.com/user/{sec_uid}"
            nick, fans, via = "", 0, "direct"
            if tikhub_key:
                try:
                    d = _tikhub_get(tikhub_key, "/api/v1/douyin/app/v3/handler_user_profile", {"sec_user_id": sec_uid})
                    u = d.get("user") if isinstance(d.get("user"), dict) else d
                    nick = str(u.get("nickname") or "").strip()
                    fans = int(u.get("follower_count") or 0)
                    via = "tikhub"
                except Exception:
                    pass
            return {"ok": True, "platform": "douyin", "name": nick, "url": prof_url, "externalId": sec_uid, "followers": fans, "fromVideo": False, "via": via}

        m_vid = re.search(r"/(?:share/)?(?:video|note|slides)/([0-9]{8,25})", path)
        aweme_id = m_vid.group(1) if m_vid else parse_qs(parsed.query).get("modal_id", [""])[0]
        if re.fullmatch(r"[0-9]{8,25}", aweme_id or ""):
            if tikhub_key:
                try:
                    d = _tikhub_get(tikhub_key, "/api/v1/douyin/app/v3/fetch_one_video", {"aweme_id": aweme_id})
                    au = (d.get("aweme_detail") or d).get("author") or {}
                    sec_uid = str(au.get("sec_uid") or "").strip()
                    if sec_uid:
                        return {
                            "ok": True,
                            "platform": "douyin",
                            "name": str(au.get("nickname") or "").strip(),
                            "url": f"https://www.douyin.com/user/{sec_uid}",
                            "externalId": sec_uid,
                            "followers": int(au.get("follower_count") or 0),
                            "fromVideo": True,
                            "via": "tikhub",
                        }
                except Exception:
                    pass
            # 免费本地 Chrome CDP 反查作者主页
            prof_url, nick, fans = await _resolve_author_via_cdp(f"https://www.douyin.com/video/{aweme_id}", "douyin", cfg)
            m_u2 = re.search(r"/user/([A-Za-z0-9_.-]+)", prof_url)
            if m_u2:
                sec_uid = m_u2.group(1)
                return {
                    "ok": True,
                    "platform": "douyin",
                    "name": nick,
                    "url": f"https://www.douyin.com/user/{sec_uid}",
                    "externalId": sec_uid,
                    "followers": fans,
                    "fromVideo": True,
                    "via": "cdp",
                }
            raise ValueError("已识别到抖音视频链接，但未能从页面读取作者主页（请确认专用 Chrome 已登录抖音，或在设置填写可选 TikHub Key）")

    # 3. B 站（空间主页 or 单条 BV 视频免费公开 API 反查 UP 主）
    if "bilibili.com" in host:
        m_space = re.search(r"space\.bilibili\.com/(\d+)", raw_url)
        if m_space:
            mid = m_space.group(1)
            return {"ok": True, "platform": "bilibili", "name": "", "url": f"https://space.bilibili.com/{mid}", "externalId": mid, "followers": 0, "fromVideo": False, "via": "direct"}
        m_bv = re.search(r"/video/(BV[0-9A-Za-z]+)", path)
        if m_bv:
            bvid = m_bv.group(1)
            try:
                with httpx.Client(timeout=10.0, headers={"User-Agent": "Mozilla/5.0"}) as cli:
                    j = cli.get("https://api.bilibili.com/x/web-interface/view", params={"bvid": bvid}).json()
                owner = (j.get("data") or {}).get("owner") or {}
                mid = str(owner.get("mid") or "").strip()
                nick = str(owner.get("name") or "").strip()
                if mid:
                    return {"ok": True, "platform": "bilibili", "name": nick, "url": f"https://space.bilibili.com/{mid}", "externalId": mid, "followers": 0, "fromVideo": True, "via": "bilibili_api"}
            except Exception:
                pass

    # 4. YouTube（频道主页 or 单条视频免费 oEmbed 反查频道）
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}:
        m_ch = re.search(r"/(channel/UC[A-Za-z0-9_-]{22}|@[^/?#]+)", path)
        if m_ch:
            seg = m_ch.group(1)
            nick = seg[1:] if seg.startswith("@") else ""
            return {"ok": True, "platform": "youtube", "name": nick, "url": f"https://www.youtube.com/{seg}", "externalId": seg, "followers": 0, "fromVideo": False, "via": "direct"}
        if "/watch" in path or "/shorts/" in path or host == "youtu.be":
            try:
                with httpx.Client(timeout=10.0) as cli:
                    j = cli.get("https://www.youtube.com/oembed", params={"url": raw_url, "format": "json"}).json()
                au_url = str(j.get("author_url") or "").strip()
                au_name = str(j.get("author_name") or "").strip()
                if au_url:
                    return {"ok": True, "platform": "youtube", "name": au_name, "url": au_url, "externalId": au_url.rstrip("/").split("/")[-1], "followers": 0, "fromVideo": True, "via": "oembed"}
            except Exception:
                pass

    # 5. X / Twitter（主页 or 单条推文直接取 handle）
    if host in {"x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.x.com", "mobile.twitter.com"}:
        m_x = re.match(r"^/([A-Za-z0-9_]{1,15})(?:/status/\d+)?", path)
        if m_x and m_x.group(1).lower() not in {"home", "explore", "search", "settings", "i", "intent"}:
            handle = m_x.group(1)
            return {"ok": True, "platform": "x", "name": handle, "url": f"https://x.com/{handle}", "externalId": handle, "followers": 0, "fromVideo": "/status/" in path, "via": "direct"}

    # 6. 小红书（主页 or 单条笔记反查作者）
    if host in {"xiaohongshu.com", "www.xiaohongshu.com"}:
        m_u = re.search(r"/user/profile/([0-9a-fA-F]{24})", path)
        if m_u:
            uid = m_u.group(1)
            return {"ok": True, "platform": "xhs", "name": "", "url": f"https://www.xiaohongshu.com/user/profile/{uid}", "externalId": uid, "followers": 0, "fromVideo": False, "via": "direct"}
        m_note = re.search(r"/(?:explore|discovery/item)/([0-9a-fA-F]{24})", path)
        if m_note:
            prof_url, nick, fans = await _resolve_author_via_cdp(raw_url, "xhs", cfg)
            m_u2 = re.search(r"/user/profile/([0-9a-fA-F]{24})", prof_url)
            if m_u2:
                uid = m_u2.group(1)
                return {"ok": True, "platform": "xhs", "name": nick, "url": f"https://www.xiaohongshu.com/user/profile/{uid}", "externalId": uid, "followers": fans, "fromVideo": True, "via": "cdp"}
            raise ValueError("已识别小红书笔记链接，但未能从页面读取作者主页（请确认专用 Chrome 已登录小红书）")

    raise ValueError("暂不支持该链接格式，请粘贴抖音、小红书、B 站、YouTube 或 X 的主页/作品链接")


def add_benchmark_account(
    conn: sqlite3.Connection,
    name: str,
    platform: str,
    url: str,
    *,
    kind: str = "benchmark",
    followers: int = 0,
) -> dict[str, Any]:
    ts = db.now_iso()
    clean_url = url.strip()
    clean_plat = platform.strip() or "douyin"
    clean_kind = "teacher" if str(kind or "").strip().lower() == "teacher" else "benchmark"
    clean_name = name.strip() or clean_url.rstrip("/").split("/")[-1][:24] or "对标账号"
    clean_fans = max(0, int(followers or 0))

    existing = conn.execute("SELECT id, last_fetched_at, works_count FROM benchmark_accounts WHERE url=?", (clean_url,)).fetchone()
    if existing:
        conn.execute(
            "UPDATE benchmark_accounts SET name=?, platform=?, kind=?, followers=CASE WHEN ?>0 THEN ? ELSE followers END WHERE id=?",
            (clean_name, clean_plat, clean_kind, clean_fans, clean_fans, existing["id"]),
        )
        conn.commit()
        return {
            "id": existing["id"],
            "name": clean_name,
            "platform": clean_plat,
            "url": clean_url,
            "kind": clean_kind,
            "followers": clean_fans,
            "last_fetched_at": existing["last_fetched_at"],
            "works_count": existing["works_count"],
            "existed": True,
        }

    cur = conn.execute(
        """INSERT INTO benchmark_accounts(name, platform, url, kind, followers, last_fetched_at, last_synced_iso, works_count, created_at)
           VALUES (?,?,?,?,?,'未抓取','',0,?)""",
        (clean_name, clean_plat, clean_url, clean_kind, clean_fans, ts),
    )
    conn.commit()
    db.log_event(conn, "对标", clean_plat, "添加老师账号" if clean_kind == "teacher" else "添加对标账号", clean_name)
    return {
        "id": cur.lastrowid,
        "name": clean_name,
        "platform": clean_plat,
        "url": clean_url,
        "kind": clean_kind,
        "followers": clean_fans,
        "last_fetched_at": "未抓取",
        "works_count": 0,
        "existed": False,
    }


def delete_benchmark_account(conn: sqlite3.Connection, acc_id: int) -> None:
    conn.execute("DELETE FROM benchmark_accounts WHERE id=?", (acc_id,))
    conn.commit()


def import_local_content_studio_accounts(
    conn: sqlite3.Connection,
    db_path: str | Path = "~/.config/content-studio/data/studio.sqlite3",
) -> dict[str, Any]:
    """只读导入本机 Content Studio 的对标与老师账号（跳过 is_self=1；绝不修改原库，也绝不把私密名单写进代码库）。"""
    src = Path(db_path).expanduser()
    if not src.is_file():
        return {"ok": False, "imported": 0, "skipped": 0, "error": f"未找到本机 Content Studio 数据库：{src}"}
    plat_map = {"抖音": "douyin", "douyin": "douyin", "小红书": "xhs", "xhs": "xhs", "X": "x", "x": "x", "B站": "bilibili", "bilibili": "bilibili", "YouTube": "youtube", "youtube": "youtube"}
    ro = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
    ro.row_factory = sqlite3.Row
    try:
        rows = ro.execute("SELECT * FROM accounts WHERE is_self=0 ORDER BY id").fetchall()
    finally:
        ro.close()
    imported, updated = 0, 0
    accounts_out: list[dict[str, Any]] = []
    for r in rows:
        plat = plat_map.get(str(r["platform"] or "").strip(), "")
        url = str(r["profile_url"] or "").strip()
        if not plat or not url:
            continue
        nick = str(r["nickname"] or "").strip()
        kind = str(r["kind"] or "benchmark").strip() if "kind" in r.keys() else "benchmark"
        fans = int(r["follower_count"] or 0) if "follower_count" in r.keys() else 0
        res = add_benchmark_account(conn, nick, plat, url, kind=kind, followers=fans)
        if res.get("existed"):
            updated += 1
        else:
            imported += 1
        accounts_out.append(res)
    return {"ok": True, "imported": imported, "updated": updated, "total": len(accounts_out), "accounts": accounts_out}


def _fetch_douyin_works_tikhub(url: str, api_key: str) -> list[dict[str, Any]]:
    m = re.search(r"/user/([A-Za-z0-9_.-]+)", url)
    if not m:
        return []
    d = _tikhub_get(api_key, "/api/v1/douyin/app/v3/fetch_user_post_videos", {"sec_user_id": m.group(1), "max_cursor": 0, "count": 20})
    raw_list = d.get("aweme_list") if isinstance(d.get("aweme_list"), list) else []
    out: list[dict[str, Any]] = []
    for it in raw_list:
        if not isinstance(it, dict):
            continue
        aid = str(it.get("aweme_id") or "").strip()
        if not aid:
            continue
        stats = it.get("statistics") or {}
        ct = int(it.get("create_time") or 0)
        out.append({
            "title": str(it.get("desc") or "").strip()[:120] or f"作品 {aid}",
            "url": f"https://www.douyin.com/video/{aid}",
            "likes": int(stats.get("digg_count") or 0),
            "published": datetime.fromtimestamp(ct, tz=CN).strftime("%Y-%m-%d") if ct else datetime.now(CN).strftime("%Y-%m-%d"),
        })
    return out


def _douyin_published_from_url(url: str) -> str:
    """抖音 64 位雪花 aweme_id 高 32 位即为精确 Unix 发布时间戳（误差 <1 分钟），绝不用采集当天日期冒充老视频/置顶视频发布时间。"""
    m = re.search(r"/(?:video|note|slides)/(\d{15,20})", str(url or ""))
    if not m:
        return ""
    try:
        ts = int(m.group(1)) >> 32
        if 1500000000 <= ts <= 2200000000:
            return datetime.fromtimestamp(ts, tz=CN).strftime("%Y-%m-%d")
    except Exception:
        pass
    return ""


def _parse_douyin_dom_card(raw_text: str) -> tuple[str, int, bool]:
    """清洗抖音主页卡片 DOM 文本：从开头提取真实点赞数和置顶标记，剥离 `置顶 35.9万 ` / `7938 ` 前缀，绝不把标题里的年份（如 2026）误当点赞。"""
    s = re.sub(r"\s+", " ", (raw_text or "").strip())
    is_top = False
    if s.startswith("置顶"):
        is_top = True
        s = s[2:].strip()
    likes = 0
    m = re.match(r"^(\d+(?:\.\d+)?)\s*(万|w|k)?(?:\s+|$)", s, re.I)
    if m:
        val = float(m.group(1))
        unit = (m.group(2) or "").lower()
        likes = int(val * (10000 if unit in ("万", "w") else 1000 if unit == "k" else 1))
        s = s[m.end():].strip()
    return (s or raw_text.strip())[:120], likes, is_top


def repair_douyin_benchmark_dates_and_titles(conn: sqlite3.Connection) -> dict[str, Any]:
    """一次性回修历史 DOM 抓取写入的抖音条目：用 aweme_id 还原真实发布日、清洗开头点赞/置顶噪音，并按作者重算中位数倍数。"""
    rows = conn.execute(
        "SELECT id, author, title, url, published, likes FROM benchmark_items WHERE platform='douyin' AND url LIKE '%douyin.com/%'"
    ).fetchall()
    fixed = 0
    touched_authors: set[str] = set()
    for r in rows:
        real_pub = _douyin_published_from_url(str(r["url"] or ""))
        clean_title, lead_likes, _ = _parse_douyin_dom_card(str(r["title"] or ""))
        new_pub = real_pub or str(r["published"] or "")
        # 若原 title 开头带置顶或点赞数字，同步修正 title 与 likes
        had_prefix = clean_title != str(r["title"] or "").strip()
        new_likes = lead_likes if (had_prefix and lead_likes > 0) else int(r["likes"] or 0)
        if new_pub != r["published"] or clean_title != r["title"] or new_likes != r["likes"]:
            conn.execute(
                "UPDATE benchmark_items SET published=?, title=?, likes=? WHERE id=?",
                (new_pub, clean_title, new_likes, r["id"]),
            )
            fixed += 1
            touched_authors.add(str(r["author"] or ""))
    # 按作者重算真实中位数倍数
    for au in touched_authors:
        arows = conn.execute("SELECT id, likes FROM benchmark_items WHERE platform='douyin' AND author=?", (au,)).fetchall()
        pos = [int(x["likes"]) for x in arows if int(x["likes"] or 0) > 0]
        med = median(pos) if pos else 0
        for x in arows:
            lk = int(x["likes"] or 0)
            mult = round(lk / med, 1) if (med > 0 and lk > 0) else 1.0
            conn.execute("UPDATE benchmark_items SET multiple=? WHERE id=?", (mult, x["id"]))
    conn.commit()
    return {"ok": True, "fixed": fixed, "authorsRecalculated": len(touched_authors)}


async def fetch_account_works_cdp(
    conn: sqlite3.Connection,
    acc_id: int,
    *,
    cfg: dict[str, Any] | None = None,
    allow_launch_chrome: bool = True,
) -> dict[str, Any]:
    """双通道抓取对标账号最新作品并计算「几倍平时」：配置了 TikHub Key 优先走 API，否则自动走免费本机 Chrome CDP。"""
    row = conn.execute("SELECT * FROM benchmark_accounts WHERE id=?", (acc_id,)).fetchone()
    if not row:
        raise ValueError("对标账号不存在")
    cfg = cfg or config.load_config()
    url = str(row["url"] or "").strip()
    plat = str(row["platform"] or "douyin")
    name = str(row["name"] or "对标账号")
    if not url.startswith("http"):
        raise ValueError("请填完整主页链接（https:// 开头）")

    scraped: list[dict[str, Any]] = []
    via = "cdp"
    tikhub_key = str(cfg.get("tikhubOptionalKey") or "").strip()
    if tikhub_key and plat == "douyin":
        try:
            scraped = _fetch_douyin_works_tikhub(url, tikhub_key)
            if scraped:
                via = "tikhub"
        except Exception:
            scraped = []

    if not scraped:
        st = cdp.chrome_status(cfg)
        if not st["online"]:
            if not allow_launch_chrome:
                return {"ok": False, "skipped": True, "reason": "chrome_offline", "fetched": 0, "name": name, "viralHits": []}
            st = cdp.ensure_chrome(cfg, foreground=False)
        async with cdp.CDPClient(st["ws_url"], cmd_timeout=18.0) as client:
            async def fn(sid: str, _tid: str) -> None:
                await asyncio.sleep(4.5)
                if plat == "bilibili":
                    m_mid = re.search(r"space\.bilibili\.com/(\d+)", url)
                    if m_mid:
                        data = await client.evaluate(
                            sid,
                            f"fetch('https://api.bilibili.com/x/space/wbi/arc/search?mid={m_mid.group(1)}&ps=20&pn=1',{{credentials:'include'}}).then(r=>r.json()).catch(()=>null)",
                        )
                        for v in (((data or {}).get("data") or {}).get("list") or {}).get("vlist") or []:
                            scraped.append({
                                "title": str(v.get("title") or "").strip(),
                                "url": f"https://www.bilibili.com/video/{v.get('bvid')}",
                                "likes": int(v.get("play") or 0),
                                "published": datetime.fromtimestamp(int(v.get("created") or 0), tz=CN).strftime("%Y-%m-%d") if v.get("created") else "",
                            })
                if not scraped:
                    dom_items = await client.evaluate(
                        sid,
                        """(() => {
                          const out = [];
                          const seen = new Set();
                          const root = document.querySelector('[data-e2e="user-post-list"]')
                            || document.querySelector('[data-e2e="scroll-list"]')
                            || document;
                          for (const a of root.querySelectorAll('a[href*="/video/"], a[href*="/watch?v="], a[href*="/explore/"]')) {
                            const href = (a.href || '').split('?')[0];
                            if (!href || seen.has(href)) continue;
                            const text = (a.innerText || a.getAttribute('title') || '').replace(/\\s+/g, ' ').trim();
                            if (text.length < 4) continue;
                            seen.add(href);
                            out.push({ title: text.slice(0, 90), url: href });
                            if (out.length >= 16) break;
                          }
                          return out;
                        })()""",
                    )
                    for it in dom_items or []:
                        if plat == "douyin":
                            clean_title, likes, _ = _parse_douyin_dom_card(it["title"])
                            pub_day = _douyin_published_from_url(it["url"]) or ""
                        else:
                            clean_title = it["title"]
                            pub_day = ""
                            nums = re.findall(r"(\d+(?:\.\d+)?)\s*(万|w|k)?", it["title"], re.I)
                            likes = 0
                            if nums:
                                val = float(nums[-1][0])
                                u = nums[-1][1].lower()
                                likes = int(val * (10000 if u in ("万", "w") else 1000 if u == "k" else 1))
                        scraped.append({"title": clean_title, "url": it["url"], "likes": likes, "published": pub_day})

            await client.with_tab(url, fn, wait_s=0.0)

    ts = db.now_iso()
    med = median([x["likes"] for x in scraped if x["likes"] > 0]) if any(x["likes"] > 0 for x in scraped) else 0
    saved = 0
    viral_hits: list[dict[str, Any]] = []
    for it in scraped:
        mult = round(it["likes"] / med, 1) if med > 0 and it["likes"] > 0 else 1.0
        exists = conn.execute("SELECT id, published FROM benchmark_items WHERE url=?", (it["url"],)).fetchone()
        if exists:
            pub_val = it["published"] or str(exists["published"] or "")
            conn.execute(
                "UPDATE benchmark_items SET title=?, published=?, likes=?, multiple=? WHERE id=?",
                (it["title"], pub_val, it["likes"], mult, exists["id"]),
            )
        else:
            conn.execute(
                """INSERT INTO benchmark_items(title, author, platform, url, published, likes, multiple, mainline, why_hit, body, created_at)
                   VALUES (?,?,?,?,?,?,?,'','','',?)""",
                (it["title"], name, plat, it["url"], it["published"], it["likes"], mult, ts),
            )
            if mult >= 3.0:
                viral_hits.append({"author": name, "platform": plat, "title": it["title"], "url": it["url"], "likes": it["likes"], "multiple": mult})
        saved += 1
    now_str = datetime.now(CN).strftime("%m-%d %H:%M")
    conn.execute("UPDATE benchmark_accounts SET last_fetched_at=?, last_synced_iso=?, works_count=? WHERE id=?", (now_str, ts, saved, acc_id))
    conn.commit()
    db.log_event(conn, "对标", plat, f"抓取 {name} ({via})", f"入库 {saved} 条" + (f" · 发现 {len(viral_hits)} 条 3× 爆款" if viral_hits else ""))
    return {"ok": True, "fetched": saved, "name": name, "via": via, "viralHits": viral_hits}


async def sync_due_benchmark_accounts(
    conn: sqlite3.Connection,
    *,
    cfg: dict[str, Any] | None = None,
    min_interval_hours: float = 20.0,
    force: bool = False,
    allow_launch_chrome: bool = False,
) -> dict[str, Any]:
    """每日自动巡检已追踪的对标与老师账号（默认间隔 >= 20 小时；后台巡检不强拉离线 Chrome，手动触发则允许拉起）。"""
    cfg = cfg or config.load_config()
    rows = conn.execute("SELECT id, name, last_synced_iso FROM benchmark_accounts ORDER BY id ASC").fetchall()
    if not rows:
        return {"ok": True, "checked": 0, "synced": 0, "fetchedTotal": 0, "viralHits": [], "errors": []}

    now_utc = datetime.now(timezone.utc)
    due_ids: list[int] = []
    for r in rows:
        if force:
            due_ids.append(int(r["id"]))
            continue
        raw_iso = str(r["last_synced_iso"] or "").strip()
        if not raw_iso:
            due_ids.append(int(r["id"]))
            continue
        try:
            prev = datetime.fromisoformat(raw_iso.replace("Z", "+00:00"))
            if (now_utc - prev).total_seconds() >= min_interval_hours * 3600:
                due_ids.append(int(r["id"]))
        except ValueError:
            due_ids.append(int(r["id"]))

    if not due_ids:
        return {"ok": True, "checked": len(rows), "synced": 0, "fetchedTotal": 0, "viralHits": [], "errors": [], "skippedReason": "all_fresh"}

    tikhub_key = str(cfg.get("tikhubOptionalKey") or "").strip()
    if not tikhub_key and not allow_launch_chrome and not cdp.chrome_status(cfg).get("online"):
        return {"ok": True, "checked": len(rows), "synced": 0, "fetchedTotal": 0, "viralHits": [], "errors": [], "skippedReason": "chrome_offline"}

    synced, fetched_total = 0, 0
    viral_hits: list[dict[str, Any]] = []
    errors: list[str] = []
    for aid in due_ids:
        try:
            res = await fetch_account_works_cdp(conn, aid, cfg=cfg, allow_launch_chrome=allow_launch_chrome)
            if res.get("ok"):
                synced += 1
                fetched_total += int(res.get("fetched") or 0)
                viral_hits.extend(res.get("viralHits") or [])
        except Exception as exc:
            errors.append(f"#{aid}: {str(exc)[:80]}")
    return {"ok": True, "checked": len(rows), "synced": synced, "fetchedTotal": fetched_total, "viralHits": viral_hits, "errors": errors}


TEARDOWN_LENSES = [
    "个人经历",
    "情绪发泄",
    "现实痛点",
    "认知反差",
    "拆解过程",
    "给建议",
    "顺势聊结果",
]

MODE_DEFAULT_MODULES: dict[str, list[str]] = {
    "lite": ["mainline"],
    "standard": ["mainline", "opening", "segments", "angles7"],
    "deep": ["mainline", "opening", "segments", "angles7", "agenda", "pacing"],
}


def _build_teardown_prompt(
    *,
    title: str,
    author: str,
    url: str,
    transcript: str,
    positioning_text: str,
    mode: str,
    modules: list[str],
    custom_prompt: str,
) -> str:
    body_text = (transcript or "无逐字稿，请按标题与结构拆解")[:5500]
    if mode == "custom" and custom_prompt.strip():
        rendered = (
            custom_prompt.strip()
            .replace("{title}", title)
            .replace("{author}", author or "未知")
            .replace("{url}", url or "无")
            .replace("{transcript}", body_text)
            .replace("{positioning}", positioning_text or "无")
        )
        return (
            f"{rendered}\n\n"
            "请尽量返回 JSON 对象（若方便解析），包含 mainline（一句话主线）、why_hit（爆款原因列表）和 markdown（完整拆解报告正文）；"
            "也可直接输出结构化 Markdown。"
        )

    eff_mods = set(modules or MODE_DEFAULT_MODULES.get(mode, MODE_DEFAULT_MODULES["standard"]))
    schema_lines = [
        '- "mainline": 一句话主线（<=80字，讲清这条视频真正打中的核心观点）',
        '- "why_hit": 3-4 条为什么爆（字符串数组，每条具体到情绪/反差/结构，不写空话）',
        '- "hooks": 可借用的 2-3 个前 5 秒开头钩子（字符串数组）',
        '- "my_angle": 结合我方定位的一句话切入建议（<=120字）',
    ]
    if "opening" in eff_mods:
        schema_lines += [
            '- "opening": 开头 15 秒是怎么抓人的（对象：{"hook":"前3秒怎么打断滑动","promise":"给观众什么承诺"}）',
        ]
    if "segments" in eff_mods:
        schema_lines += [
            '- "segments": 全片结构分节数组（3-5 项，每项 {"part":"段落名","role":"这一段在留存/转化里的作用","summary":"1句话内容"}）',
        ]
    if "angles7" in eff_mods:
        schema_lines += [
            '- "universal_truth": 剥掉原视频外衣后，底层共通的 1 句核心真相（<=60字）',
            '- "angles": 基于 Dan Koe Find your angle 方法论，为我方生成的 7 个可换切入角度数组，lens 必须依次对应 ['
            + "、".join(TEARDOWN_LENSES)
            + ']；每项严格包含 {"lens":"角度名","say":"80-130字第一人称可直接开口念的短视频开头（口语自然、无废话、像真人在说话）","text":"这个角度后续如何展开（1-2句）","needs_own":"需要创作者自己补上的真实案例/数字/细节（没有就留空字符串）"}',
            '- "strongest": 从上面 7 个角度里挑出最适合我方定位的 Top 2（数组，每项 {"lens":"角度名","index":0到6的整数,"why":"为什么这两个最能打、不超过50字"}）',
        ]
    if "agenda" in eff_mods:
        schema_lines += [
            '- "agenda": 变现与人设动机拆解（对象：{"persona":"他在立什么人设","funnel":"暗藏的私域/产品/课程引导路径","risk":"直接照抄的雷区"}）',
        ]
    if "pacing" in eff_mods:
        schema_lines += [
            '- "pacing": 节奏与画面设计（对象：{"rhythm":"信息密度与转折节奏","visuals":"最值得抄的画面/字幕/B-roll 手法"}）',
        ]
    schema_lines.append('- "markdown": 完整可读的 Markdown 拆解报告总结（可选，便于归档）。')

    return (
        f"{positioning_text}\n\n"
        f"请以资深短视频内容策划视角拆解这条对标视频（模式：{mode}）：\n"
        f"标题：{title}\n作者：{author or '未知'}\n链接：{url or '无'}\n"
        f"已有正文/逐字稿：\n{body_text}\n\n"
        "严格返回一个合法 JSON 对象（不要加多余解释），字段如下：\n"
        + "\n".join(schema_lines)
    )


def _format_teardown_markdown(parsed: dict[str, Any], mode: str) -> str:
    parts: list[str] = []
    if parsed.get("mainline"):
        parts.append(f"## 主线\n{parsed['mainline']}")
    why = parsed.get("why_hit")
    if isinstance(why, list) and why:
        parts.append("## 为什么爆\n" + "\n".join(f"- {x}" for x in why))
    elif isinstance(why, str) and why.strip():
        parts.append(f"## 为什么爆\n{why.strip()}")

    opening = parsed.get("opening")
    if isinstance(opening, dict) and (opening.get("hook") or opening.get("promise")):
        parts.append(
            "## 开头抓手\n"
            + (f"- **前 3 秒钩子**：{opening.get('hook', '')}\n" if opening.get("hook") else "")
            + (f"- **核心承诺**：{opening.get('promise', '')}" if opening.get("promise") else "")
        )

    segs = parsed.get("segments")
    if isinstance(segs, list) and segs:
        lines = [
            f"- **{s.get('part', '')}**（{s.get('role', '')}）：{s.get('summary', '')}"
            for s in segs if isinstance(s, dict)
        ]
        if lines:
            parts.append("## 结构分节\n" + "\n".join(lines))

    if parsed.get("universal_truth"):
        parts.append(f"## 底层真相\n> {parsed['universal_truth']}")

    angles = parsed.get("angles")
    if isinstance(angles, list) and angles:
        alines = []
        for idx, a in enumerate(angles, 1):
            if not isinstance(a, dict):
                continue
            alines.append(
                f"### {idx}. {a.get('lens', '')}\n"
                f"> {a.get('say', '')}\n\n"
                f"{a.get('text', '')}"
                + (f"\n- *需补个人素材*：{a['needs_own']}" if a.get("needs_own") else "")
            )
        if alines:
            parts.append("## 7 个可换切入角度（Dan Koe）\n" + "\n\n".join(alines))

    agenda = parsed.get("agenda")
    if isinstance(agenda, dict) and any(agenda.values()):
        parts.append(
            "## 变现与人设动机\n"
            + (f"- **人设**：{agenda.get('persona', '')}\n" if agenda.get("persona") else "")
            + (f"- **转化路径**：{agenda.get('funnel', '')}\n" if agenda.get("funnel") else "")
            + (f"- **照抄雷区**：{agenda.get('risk', '')}" if agenda.get("risk") else "")
        )

    pacing = parsed.get("pacing")
    if isinstance(pacing, dict) and any(pacing.values()):
        parts.append(
            "## 节奏与画面设计\n"
            + (f"- **节奏**：{pacing.get('rhythm', '')}\n" if pacing.get("rhythm") else "")
            + (f"- **画面/字幕手法**：{pacing.get('visuals', '')}" if pacing.get("visuals") else "")
        )

    hooks = parsed.get("hooks")
    if isinstance(hooks, list) and hooks:
        parts.append("## 可借用开头钩子\n" + "\n".join(f"- {h}" for h in hooks))

    if parsed.get("my_angle"):
        parts.append(f"## 我方切入建议\n{parsed['my_angle']}")

    if parts:
        return "\n\n".join(parts)
    return str(parsed.get("markdown") or "").strip()


def ai_teardown_benchmark(
    conn: sqlite3.Connection,
    *,
    title: str,
    author: str = "",
    url: str = "",
    transcript: str = "",
    positioning_text: str = "",
    mode: str = "",
    modules: list[str] | None = None,
    custom_prompt: str = "",
    target_id: int | None = None,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """调用本机 Coding Agent / API 生成 3 层可配置《爆款拆解报告》（支持 Dan Koe 7 角度）并持久化到 SQLite（已有同 URL 条目原地更新，保留真实发布日与点赞倍数）。"""
    cfg = cfg or config.load_config()
    eff_mode = (mode or str(cfg.get("teardownMode") or "standard")).strip().lower()
    if eff_mode not in ("lite", "standard", "deep", "custom"):
        eff_mode = "standard"
    eff_modules = list(modules) if modules is not None else (
        list(cfg.get("teardownModules") or MODE_DEFAULT_MODULES["standard"])
        if eff_mode == "custom"
        else list(MODE_DEFAULT_MODULES.get(eff_mode, MODE_DEFAULT_MODULES["standard"]))
    )
    eff_custom = custom_prompt if custom_prompt else str(cfg.get("teardownCustomPrompt") or "")

    prompt = _build_teardown_prompt(
        title=title,
        author=author,
        url=url,
        transcript=transcript,
        positioning_text=positioning_text,
        mode=eff_mode,
        modules=eff_modules,
        custom_prompt=eff_custom,
    )
    res = ai.run_prompt(prompt, cfg=cfg)
    parsed = ai.extract_json_block(res["text"])
    structured: dict[str, Any] = {"mode": eff_mode, "modules": eff_modules}
    if isinstance(parsed, dict):
        mainline = str(parsed.get("mainline") or "").strip()
        why_hit = parsed.get("why_hit") or ""
        if isinstance(why_hit, list):
            why_hit = "\n".join(f"- {x}" for x in why_hit)
        structured.update({k: v for k, v in parsed.items() if k != "markdown"})
        body = _format_teardown_markdown(parsed, eff_mode) or str(parsed.get("markdown") or "").strip()
    else:
        mainline = title[:60]
        why_hit = ""
        body = res["text"]

    clean_transcript = (transcript or "").strip()
    if clean_transcript and "## 原视频逐字稿" not in body:
        body = (body + f"\n\n## 原视频逐字稿\n{clean_transcript[:5500]}").strip()

    ts = db.now_iso()
    clean_url = url.strip()
    existing_id = target_id
    if existing_id is None and clean_url:
        ex = conn.execute("SELECT id FROM benchmark_items WHERE url=?", (clean_url,)).fetchone()
        if ex:
            existing_id = int(ex["id"])

    if existing_id is not None:
        conn.execute(
            "UPDATE benchmark_items SET mainline=?, why_hit=?, body=? WHERE id=?",
            (mainline, str(why_hit), body, existing_id),
        )
        rid = existing_id
    else:
        pub_day = _douyin_published_from_url(clean_url) or datetime.now(CN).strftime("%Y-%m-%d")
        cur = conn.execute(
            """INSERT INTO benchmark_items(title, author, platform, url, published, likes, multiple, mainline, why_hit, body, created_at)
               VALUES (?,?,?,?,?,?,0,?,?,?,?)""",
            (title.strip(), author.strip() or "AI 拆解", "douyin", clean_url, pub_day, 0, mainline, str(why_hit), body, ts),
        )
        rid = cur.lastrowid
    conn.execute(
        "INSERT OR REPLACE INTO kv(k, v) VALUES (?, ?)",
        (f"bm_report:{rid}", json.dumps(structured, ensure_ascii=False)),
    )
    conn.commit()
    db.log_event(conn, "对标", f"{res['backend']}/{res['model']}", f"AI 拆解({eff_mode})", title[:30])
    return {
        "ok": True,
        "id": f"db:{rid}",
        "mode": eff_mode,
        "mainline": mainline,
        "whyHit": str(why_hit),
        "body": body,
        "structured": structured,
        "backend": res["backend"],
        "model": res["model"],
    }


def auto_teardown_recent_benchmarks(
    conn: sqlite3.Connection,
    *,
    cfg: dict[str, Any] | None = None,
    positioning_text: str = "",
    lookback_days: int | None = None,
    max_per_run: int | None = None,
) -> dict[str, Any]:
    """每日增量全自动管线：只针对近 N 天内真正新发布且尚未拆解的对标视频，自动拉字幕/转写 → AI 拆解入库（跳过历史老片，控制成本）。"""
    cfg = cfg or config.load_config()
    days_win = int(lookback_days if lookback_days is not None else (cfg.get("benchmarkAutoTeardownDays") or 7))
    cap = int(max_per_run if max_per_run is not None else (cfg.get("benchmarkAutoTeardownMaxPerDay") or 5))
    cutoff = (datetime.now(CN) - timedelta(days=max(1, days_win))).strftime("%Y-%m-%d")

    candidates = conn.execute(
        """SELECT id, title, author, platform, url, published, likes, multiple
           FROM benchmark_items
           WHERE published >= ? AND (mainline IS NULL OR mainline = '') AND url != ''
           ORDER BY published DESC, multiple DESC, likes DESC
           LIMIT ?""",
        (cutoff, max(1, cap)),
    ).fetchall()

    processed: list[dict[str, Any]] = []
    errors: list[str] = []
    for r in candidates:
        rid = int(r["id"])
        url = str(r["url"] or "").strip()
        title = str(r["title"] or "").strip()
        author = str(r["author"] or "").strip()
        transcript = ""
        transcribed = False
        try:
            fetched = fetch_url_transcript(url, cfg=cfg)
            transcript = str(fetched.get("transcript") or "").strip()
            transcribed = bool(transcript)
        except Exception:
            transcript = ""
        try:
            td = ai_teardown_benchmark(
                conn,
                title=title,
                author=author,
                url=url,
                transcript=transcript,
                positioning_text=positioning_text,
                target_id=rid,
                cfg=cfg,
            )
            processed.append({
                "id": td["id"],
                "title": title,
                "author": author,
                "published": str(r["published"] or ""),
                "multiple": round(float(r["multiple"] or 0), 1),
                "transcribed": transcribed,
                "mainline": td.get("mainline") or "",
            })
        except Exception as exc:
            errors.append(f"{author}/{title[:18]}: {str(exc)[:90]}")
    return {
        "ok": True,
        "cutoff": cutoff,
        "candidates": len(candidates),
        "processedCount": len(processed),
        "processed": processed,
        "errors": errors,
    }


def _clean_vtt_or_srt(raw: str) -> str:
    lines: list[str] = []
    seen: set[str] = set()
    for ln in (raw or "").splitlines():
        s = ln.strip()
        if not s or s.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")) or "-->" in s or s.isdigit():
            continue
        s = re.sub(r"<[^>]+>", "", s).strip()
        if s and s not in seen:
            seen.add(s)
            lines.append(s)
    return "\n".join(lines)


def fetch_url_transcript(url: str, *, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """通过本机 yt-dlp 从任意 YouTube / B 站 / 抖音 / X 视频链接自动提取标题、作者与字幕（无字幕时自动下载音频走本机 Whisper）。"""
    import subprocess
    import tempfile
    from . import cutter, deps

    clean_url = (url or "").strip()
    if not clean_url.startswith("http"):
        raise ValueError("请输入完整的视频链接（https:// 开头）")

    base_cmd = deps.ytdlp_argv()
    if not base_cmd:
        raise RuntimeError("未检测到 yt-dlp，请在系统设置中安装后再试。")
    base_cmd += ["--ignore-config", "--encoding", "utf-8"]
    env = deps._env()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        meta_proc = subprocess.run(
            [*base_cmd, "--no-playlist", "--dump-single-json", "--skip-download", clean_url],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40, env=env, check=False,
        )
        if meta_proc.returncode != 0:
            err = (meta_proc.stderr or meta_proc.stdout or "yt-dlp 无法解析该链接").strip()[-240:]
            raise RuntimeError(f"yt-dlp 抓取失败（请确认已安装 yt-dlp 且链接可访问）：{err}")
        try:
            info = json.loads(meta_proc.stdout)
        except Exception as exc:
            raise RuntimeError("yt-dlp 返回元数据无法解析") from exc

        title = str(info.get("title") or "").strip() or "未命名对标视频"
        author = str(info.get("uploader") or info.get("channel") or "").strip()
        desc = str(info.get("description") or "").strip()

        # 优先尝试拉官方/自动字幕（零下载视频，3 秒完成）
        subprocess.run(
            [
                *base_cmd, "--no-playlist", "--skip-download",
                "--write-subs", "--write-auto-subs",
                "--sub-langs", "zh.*,zh-Hans,zh-CN,en.*,en",
                "-o", str(tmp_dir / "sub.%(ext)s"),
                clean_url,
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40, env=env, check=False,
        )
        transcript = ""
        for sub_file in sorted(tmp_dir.glob("sub.*")):
            if sub_file.suffix.lower() in (".vtt", ".srt"):
                txt = _clean_vtt_or_srt(sub_file.read_text(encoding="utf-8", errors="replace"))
                if len(txt) > len(transcript):
                    transcript = txt

        # 若无外挂字幕且本机有 whisper，则下载音轨做本机离线转写
        if not transcript and cutter.check_env(cfg).get("transcribe"):
            audio_tpl = str(tmp_dir / "audio.%(ext)s")
            dl = subprocess.run(
                [*base_cmd, "--no-playlist", "-f", "bestaudio/best", "-o", audio_tpl, clean_url],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90, env=env, check=False,
            )
            if dl.returncode == 0:
                audio_files = [p for p in tmp_dir.glob("audio.*") if p.is_file()]
                if audio_files:
                    try:
                        tr_plan = cutter.transcribe_video(audio_files[0], cfg=cfg)
                        transcript = "\n".join(str(x.get("text") or "") for x in tr_plan.get("segments") or tr_plan.get("lines") or [])
                    except Exception:
                        pass

        if not transcript:
            transcript = desc[:4500]
        return {"title": title, "author": author, "url": clean_url, "transcript": transcript[:6000]}

"""Milestone 2 · 映序工坊 主动性引擎（Folder Watcher + 24h/72h 爆款信号 + KPI 节拍 + 首页收件箱 + 静默时段护栏）。

设计原则：
1. 原片目录监听（watchDir，默认使用工作区的 Inbox 目录）：
   - 文件大小与 mtime 稳定后（防 AirDrop/读卡器半截拷入）才触发；
   - 流水线空闲时自动调用 `workflow.ingest_video`（转写 + Hook 建议 + 6 标题 + 帧对齐 editSpec），
     流水线忙时则温和入队收件箱不打断当前在制项。
2. 24h/72h 爆款信号 + 每周 KPI 节拍 + 停滞待拍板提醒：
   - 所有提醒去重落库到 `inbox_items`，通过 SSE `inbox_updated` 实时推送首页收件箱。
3. 硬静默时段护栏（默认 17:30–11:00）：
   - 静默时段内照常写入首页收件箱供上线查阅，但**严禁弹窗（系统通知）或推飞书**，绝不打扰休息、运动与交易时段。
   - 随 映序工坊 主服务运行，不创建与外部日程冲突的独立定时任务。
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

from . import config, db, events, metrics, workflow

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".m4v"}
WATCHED_SEEN_KV = "proactive_watched_seen"
LAST_SCAN_KV = "proactive_last_scan"


def _parse_hhmm(raw: str, fallback: tuple[int, int]) -> tuple[int, int]:
    try:
        parts = str(raw or "").strip().split(":")
        h, m = int(parts[0]), int(parts[1])
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h, m
    except Exception:
        pass
    return fallback


def is_quiet_hours(cfg: dict[str, Any] | None = None, *, now: datetime | None = None) -> bool:
    """判断当前本地时间是否处于静默时段（默认 17:30–11:00）。"""
    c = cfg or {}
    sh, sm = _parse_hhmm(str(c.get("proactiveQuietStart") or "17:30"), (17, 30))
    eh, em = _parse_hhmm(str(c.get("proactiveQuietEnd") or "11:00"), (11, 0))
    cur = now or datetime.now()
    cur_m = cur.hour * 60 + cur.minute
    start_m = sh * 60 + sm
    end_m = eh * 60 + em
    if start_m == end_m:
        return False
    if start_m < end_m:
        return start_m <= cur_m < end_m
    # 跨零点静默（例如 17:30 -> 次日 11:00）
    return cur_m >= start_m or cur_m < end_m


def _windows_notification(title: str, body: str) -> None:
    """通过系统自带的 Windows PowerShell 调用 WinRT，文本只走标准输入。"""
    executable = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = """
$ErrorActionPreference = 'Stop'
$payload = [Console]::In.ReadToEnd() | ConvertFrom-Json
$null = [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime]
$null = [Windows.UI.Notifications.ToastNotification, Windows.UI.Notifications, ContentType=WindowsRuntime]
$manager = [Windows.UI.Notifications.ToastNotificationManager]
$doc = $manager::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$items = $doc.GetElementsByTagName('text')
$null = $items.Item(0).AppendChild($doc.CreateTextNode($payload.title))
$null = $items.Item(1).AppendChild($doc.CreateTextNode($payload.body))
$toast = [Windows.UI.Notifications.ToastNotification]::new($doc)
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
$manager::CreateToastNotifier($app).Show($toast)
"""
    data = json.dumps({"title": f"映序工坊 · {title[:80]}", "body": body[:200]}, ensure_ascii=True)
    subprocess.run([str(executable), "-NoLogo", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
                    "-Command", script], input=data, text=True, encoding="ascii", errors="replace",
                   capture_output=True, timeout=8, creationflags=subprocess.CREATE_NO_WINDOW, check=True)


def send_notifications(
    title: str,
    body: str,
    cfg: dict[str, Any] | None = None,
    *,
    now: datetime | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """双通道主动通知（系统通知中心 + 飞书 Webhook），严格受静默时段约束。"""
    c = cfg or config.load_config()
    if not force and is_quiet_hours(c, now=now):
        return {"quietBlocked": True, "macSent": False, "windowsSent": False, "feishuSent": False, "errors": []}

    mac_sent = windows_sent = False
    feishu_sent = False
    errors: list[str] = []

    if sys.platform == "win32" and c.get("proactiveNotifyWindows", c.get("proactiveNotifyMac", True)):
        try:
            _windows_notification(title, body)
            windows_sent = True
        except (OSError, subprocess.SubprocessError):
            errors.append("Windows 系统通知未发出，提醒仍可在应用收件箱查看。")
    if c.get("proactiveNotifyMac", True) and sys.platform == "darwin":
        try:
            t_esc = title.replace("\\", "\\\\").replace('"', '\\"')[:80]
            b_esc = body.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")[:180]
            script = f'display notification "{b_esc}" with title "映序工坊" subtitle "{t_esc}"'
            r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=4)
            mac_sent = r.returncode == 0
            if not mac_sent and r.stderr:
                errors.append(f"macOS: {r.stderr.strip()[:80]}")
        except Exception as exc:
            errors.append(f"macOS: {exc}")

    webhook = str(c.get("feishuWebhook") or "").strip()
    if c.get("proactiveNotifyFeishu", True) and c.get("feishuEnabled") and webhook:
        try:
            payload = {"msg_type": "text", "content": {"text": f"[映序工坊] {title}\n{body}"}}
            with httpx.Client(timeout=8.0, trust_env=False) as client:
                resp = client.post(webhook, json=payload)
            feishu_sent = 200 <= resp.status_code < 300
            if not feishu_sent:
                errors.append(f"Feishu HTTP {resp.status_code}")
        except Exception as exc:
            errors.append(f"Feishu: {exc}")

    return {"quietBlocked": False, "macSent": mac_sent, "windowsSent": windows_sent, "feishuSent": feishu_sent, "errors": errors}


def _row_to_inbox(r: Any) -> dict[str, Any]:
    try:
        payload = json.loads(r["payload_json"] or "{}")
    except Exception:
        payload = {}
    return {
        "id": int(r["id"]),
        "dedupKey": r["dedup_key"],
        "kind": r["kind"],
        "severity": r["severity"],
        "title": r["title"],
        "body": r["body"],
        "route": r["route"],
        "payload": payload,
        "status": r["status"],
        "notifiedAt": r["notified_at"] or "",
        "createdAt": r["created_at"],
        "updatedAt": r["updated_at"],
    }


def list_inbox(conn: sqlite3.Connection, *, include_done: bool = False, limit: int = 30) -> list[dict[str, Any]]:
    if include_done:
        rows = conn.execute(
            "SELECT * FROM inbox_items ORDER BY CASE status WHEN 'unread' THEN 0 ELSE 1 END, id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM inbox_items WHERE status='unread' ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    return [_row_to_inbox(r) for r in rows]


def push_inbox_item(
    conn: sqlite3.Connection,
    *,
    dedup_key: str,
    kind: str,
    title: str,
    body: str,
    route: str = "#dashboard",
    severity: str = "normal",
    payload: dict[str, Any] | None = None,
    cfg: dict[str, Any] | None = None,
    now: datetime | None = None,
    force_notify: bool = False,
    notify: bool = True,
) -> dict[str, Any]:
    """写入一条去重的首页收件箱提醒；如首次写入且不在静默时段，同步发送系统 / 飞书通知并推送 SSE。"""
    key = (dedup_key or "").strip()
    if not key:
        raise ValueError("dedup_key 不能为空")
    existing = conn.execute("SELECT * FROM inbox_items WHERE dedup_key=?", (key,)).fetchone()
    if existing:
        return {"created": False, "item": _row_to_inbox(existing), "notify": {"quietBlocked": False, "macSent": False, "windowsSent": False, "feishuSent": False}}

    ts = db.now_iso()
    notify_res: dict[str, Any] = {"quietBlocked": False, "macSent": False, "windowsSent": False, "feishuSent": False, "errors": []}
    notified_at = None
    if notify:
        notify_res = send_notifications(title, body, cfg, now=now, force=force_notify)
        if any(notify_res.get(key) for key in ("macSent", "windowsSent", "feishuSent")):
            notified_at = ts

    cur = conn.execute(
        """INSERT INTO inbox_items(dedup_key, kind, severity, title, body, route, payload_json, status, notified_at, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,'unread',?,?,?)""",
        (key, kind, severity, title, body, route, json.dumps(payload or {}, ensure_ascii=False), notified_at, ts, ts),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM inbox_items WHERE id=?", (int(cur.lastrowid),)).fetchone()
    item = _row_to_inbox(row)
    db.log_event(conn, "主动提醒", kind, title[:28], body[:60])
    events.BUS.publish("inbox_updated", {
        "inboxId": item["id"],
        "kind": kind,
        "route": route,
        "toast": title,
    })
    return {"created": True, "item": item, "notify": notify_res}


def ack_inbox_item(conn: sqlite3.Connection, item_id: int, status: str = "done") -> dict[str, Any]:
    st = status if status in ("unread", "done", "dismissed") else "done"
    row = conn.execute("SELECT * FROM inbox_items WHERE id=?", (int(item_id),)).fetchone()
    if not row:
        raise ValueError(f"找不到收件箱条目 #{item_id}")
    ts = db.now_iso()
    conn.execute("UPDATE inbox_items SET status=?, updated_at=? WHERE id=?", (st, ts, int(item_id)))
    conn.commit()
    updated = conn.execute("SELECT * FROM inbox_items WHERE id=?", (int(item_id),)).fetchone()
    events.BUS.publish("inbox_updated", {"inboxId": int(item_id), "status": st})
    return {"ok": True, "item": _row_to_inbox(updated)}


def _load_seen_files(conn: sqlite3.Connection) -> dict[str, str]:
    row = conn.execute("SELECT v FROM kv WHERE k=?", (WATCHED_SEEN_KV,)).fetchone()
    if not row or not row["v"]:
        return {}
    try:
        obj = json.loads(row["v"])
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _save_seen_files(conn: sqlite3.Connection, seen: dict[str, str]) -> None:
    # 最多保留最近 500 条已处理文件记录
    if len(seen) > 500:
        keys = list(seen.keys())[-500:]
        seen = {k: seen[k] for k in keys}
    conn.execute("INSERT OR REPLACE INTO kv(k, v) VALUES (?, ?)", (WATCHED_SEEN_KV, json.dumps(seen, ensure_ascii=False)))
    conn.commit()


def scan_watch_folder_once(
    conn: sqlite3.Connection,
    cfg: dict[str, Any] | None = None,
    *,
    stability_tracker: dict[str, tuple[int, float, float]] | None = None,
    stable_sec: float = 2.0,
    ingest_fn: Callable[..., dict[str, Any]] | None = None,
    now: datetime | None = None,
    notify: bool = True,
) -> dict[str, Any]:
    """扫描原片监听目录（默认 ~/Movies/YingXuStudio/Inbox）：
    - 等待文件大小/mtime 稳定（>= stable_sec）防止拷到一半误读；
    - 新稳定原片在流水线空闲时自动走 `workflow.ingest_video` 出 Hook 与 6 标题，并推收件箱 + 通知；
    - 若流水线已有在制项，不覆盖当前工位，只入队收件箱等待你切入。
    """
    c = cfg or config.load_config()
    watch_raw = str(c.get("watchDir") or config.DEFAULT_CONFIG["watchDir"]).strip()
    watch_dir = Path(watch_raw).expanduser()
    if not c.get("watchEnabled", True):
        return {"ok": True, "enabled": False, "watchDir": str(watch_dir), "ingested": [], "queued": [], "pendingStable": []}

    try:
        watch_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"ok": False, "enabled": True, "watchDir": str(watch_dir), "error": str(exc), "ingested": [], "queued": [], "pendingStable": []}

    tracker = stability_tracker if stability_tracker is not None else {}
    seen = _load_seen_files(conn)
    now_mono = time.monotonic()

    ingested: list[dict[str, Any]] = []
    queued: list[dict[str, Any]] = []
    pending_stable: list[str] = []

    candidates = sorted(
        (p for p in watch_dir.iterdir() if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in VIDEO_EXTS),
        key=lambda p: p.stat().st_mtime,
    )

    for fp in candidates:
        try:
            st = fp.stat()
        except OSError:
            continue
        if st.st_size <= 0:
            continue
        sig = f"{fp.name}:{st.st_size}:{int(st.st_mtime)}"
        if sig in seen:
            continue

        # 稳定性检查：需要连续观测文件 size & mtime 不变达 stable_sec
        if stable_sec > 0:
            prev = tracker.get(str(fp))
            if prev is None or prev[0] != st.st_size or prev[1] != st.st_mtime:
                tracker[str(fp)] = (st.st_size, st.st_mtime, now_mono)
                pending_stable.append(fp.name)
                continue
            if (now_mono - prev[2]) < stable_sec:
                pending_stable.append(fp.name)
                continue

        # 文件已稳定且未处理过
        active_item = workflow.load_active_item(conn)
        if active_item is None:
            runner = ingest_fn or workflow.ingest_video
            try:
                res = runner(conn, video_path=str(fp), cfg=c)
                h_cnt = len(res.get("hookCandidates") or [])
                t_cnt = len(res.get("titleCandidates") or [])
                push_inbox_item(
                    conn,
                    dedup_key=f"raw_video:{sig}",
                    kind="raw_video",
                    severity="high",
                    title=f"新原片已自动分析：{fp.stem[:24]}",
                    body=f"已自动完成转写、A/B-roll 与 editSpec，生成 {h_cnt} 条前 3 秒 Hook 建议和 {t_cnt} 个备选标题，等你拍板。",
                    route="#pub-pack",
                    payload={"videoPath": str(fp), "episodeId": (res.get("item") or {}).get("episodeId")},
                    cfg=c,
                    now=now,
                    notify=notify,
                )
                seen[sig] = db.now_iso()
                _save_seen_files(conn, seen)
                tracker.pop(str(fp), None)
                ingested.append({"file": fp.name, "path": str(fp), "hooks": h_cnt, "titles": t_cnt})
            except Exception as exc:
                push_inbox_item(
                    conn,
                    dedup_key=f"raw_video_err:{sig}",
                    kind="raw_video",
                    severity="normal",
                    title=f"新原片预处理失败：{fp.stem[:24]}",
                    body=f"文件 {fp.name} 触发自动解析时遇到错误：{str(exc)[:100]}",
                    route="#dashboard",
                    payload={"videoPath": str(fp), "error": str(exc)},
                    cfg=c,
                    now=now,
                    notify=notify,
                )
                seen[sig] = db.now_iso()
                _save_seen_files(conn, seen)
        else:
            push_inbox_item(
                conn,
                dedup_key=f"raw_video_queued:{sig}",
                kind="raw_video",
                severity="normal",
                title=f"收件箱有新原片排队：{fp.stem[:24]}",
                body=f"检测到新原片 {fp.name}；当前流水线正在推进《{str(active_item.get('title') or '')[:18]}》，完成当前项后即可接管。",
                route="#dashboard",
                payload={"videoPath": str(fp), "queued": True},
                cfg=c,
                now=now,
                notify=notify,
            )
            seen[sig] = db.now_iso()
            _save_seen_files(conn, seen)
            tracker.pop(str(fp), None)
            queued.append({"file": fp.name, "path": str(fp)})

    return {
        "ok": True,
        "enabled": True,
        "watchDir": str(watch_dir),
        "ingested": ingested,
        "queued": queued,
        "pendingStable": pending_stable,
    }


def _parse_pub_date(raw: str) -> datetime | None:
    s = str(raw or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    return None


def scan_signals_once(
    conn: sqlite3.Connection,
    cfg: dict[str, Any] | None = None,
    *,
    now: datetime | None = None,
    notify: bool = True,
) -> dict[str, Any]:
    """巡检 24h/72h 爆款信号、每周 KPI 节拍与停滞待拍板工位，写入去重收件箱。"""
    c = cfg or config.load_config()
    cur_dt = now or datetime.now()
    today_str = cur_dt.strftime("%Y-%m-%d")
    created_items: list[dict[str, Any]] = []

    an = metrics.build_analytics(conn)
    goals = an.get("goals") or {}
    weekly_goal = max(1, int(c.get("weeklyVideoGoal") or 3))
    weekly_done = int(goals.get("weeklyPublished") or 0)
    days_since = goals.get("daysSinceLastPublish")
    viral_mult = max(1.2, float(c.get("viralMultiplier") or 1.8))

    # 1. 24h/72h 爆款信号（扫描最近 4 天内发布的作品，对比创作者历史中位数基线）
    baseline_med = max(1000, int(goals.get("medianReachPerEp") or 0))
    threshold = int(round(baseline_med * viral_mult))
    rows = conn.execute(
        "SELECT platform, work_id, title, published_at, views, likes, comments, favorites, shares, url FROM platform_works WHERE views >= ?",
        (threshold,),
    ).fetchall()
    window_start = (cur_dt - timedelta(days=4)).replace(hour=0, minute=0, second=0, microsecond=0)
    for r in rows:
        pdt = _parse_pub_date(r["published_at"])
        if pdt is None or pdt < window_start:
            continue
        views = int(r["views"] or 0)
        ratio = round(views / max(1, baseline_med), 1)
        title_txt = str(r["title"] or r["work_id"] or "未命名作品").strip()
        age_h = max(1, int((cur_dt - pdt).total_seconds() // 3600))
        window_lbl = "24h" if age_h <= 30 else "72h"
        res = push_inbox_item(
            conn,
            dedup_key=f"viral:{r['platform']}:{r['work_id']}",
            kind="viral_signal",
            severity="good",
            title=f"🔥 {window_lbl} 爆款信号：{title_txt[:22]}",
            body=f"在 {r['platform']} 播放已达 {views:,}（历史中位数基线的 {ratio}x）。建议趁热追发 1 条同题延续/反差追问，并置顶引导评论。",
            route="#dashboard",
            payload={
                "platform": r["platform"],
                "workId": r["work_id"],
                "views": views,
                "baseline": baseline_med,
                "ratio": ratio,
                "url": r["url"] or "",
            },
            cfg=c,
            now=cur_dt,
            notify=notify,
        )
        if res["created"]:
            created_items.append(res["item"])

    # 2. 每周 KPI 节拍提醒（每日最多 1 条）
    if weekly_done < weekly_goal and (days_since is None or int(days_since) >= 3):
        left = weekly_goal - weekly_done
        gap_txt = f"距上次实发已停更 {days_since} 天，" if days_since is not None else ""
        res = push_inbox_item(
            conn,
            dedup_key=f"kpi:{today_str}",
            kind="kpi_pace",
            severity="high" if (days_since is not None and int(days_since) >= 7) else "normal",
            title=f"本周 KPI 进度 {weekly_done}/{weekly_goal}（还差 {left} 条）",
            body=f"{gap_txt}把拍好的原片丢进监听目录或直接告诉 Agent 今日选题，立刻推进下一条。",
            route="#dashboard",
            payload={"weeklyDone": weekly_done, "weeklyGoal": weekly_goal, "daysSinceLastPublish": days_since},
            cfg=c,
            now=cur_dt,
            notify=notify,
        )
        if res["created"]:
            created_items.append(res["item"])

    # 3. 停滞待人类拍板工位提醒（超过 4 小时未拍板）
    active_item = workflow.load_active_item(conn)
    if active_item and active_item.get("awaitingHuman"):
        upd_raw = str(active_item.get("updatedAt") or "")
        stalled = False
        if upd_raw:
            try:
                upd_dt = datetime.fromisoformat(upd_raw.replace("Z", "+00:00"))
                cur_utc = (cur_dt.astimezone(timezone.utc) if cur_dt.tzinfo else datetime.now(timezone.utc))
                if (cur_utc - upd_dt).total_seconds() >= 4 * 3600:
                    stalled = True
            except Exception:
                pass
        if stalled:
            step = str(active_item.get("step") or "decide")
            route = "#pub-confirm" if step == "approve_publish" else "#pub-pack"
            res = push_inbox_item(
                conn,
                dedup_key=f"stalled:{active_item.get('id')}:{step}:{today_str}",
                kind="stalled_step",
                severity="normal",
                title=f"待你拍板：《{str(active_item.get('title') or '')[:20]}》",
                body=f"当前内容停在「{step}」已超过 4 小时，花 1 分钟确认即可放行下一步。",
                route=route,
                payload={"itemId": active_item.get("id"), "step": step},
                cfg=c,
                now=cur_dt,
                notify=notify,
            )
            if res["created"]:
                created_items.append(res["item"])

    conn.execute("INSERT OR REPLACE INTO kv(k, v) VALUES (?, ?)", (LAST_SCAN_KV, db.now_iso()))
    conn.commit()
    return {
        "ok": True,
        "createdCount": len(created_items),
        "created": created_items,
        "unreadCount": len(list_inbox(conn, include_done=False)),
        "isQuietNow": is_quiet_hours(c, now=cur_dt),
    }


def get_proactive_status(conn: sqlite3.Connection, cfg: dict[str, Any] | None = None, *, now: datetime | None = None) -> dict[str, Any]:
    c = cfg or config.load_config()
    watch_dir = Path(str(c.get("watchDir") or config.DEFAULT_CONFIG["watchDir"]).strip()).expanduser()
    row = conn.execute("SELECT v FROM kv WHERE k=?", (LAST_SCAN_KV,)).fetchone()
    unread = list_inbox(conn, include_done=False)
    return {
        "enabled": bool(c.get("proactiveEnabled", True)),
        "watchEnabled": bool(c.get("watchEnabled", True)),
        "watchDir": str(watch_dir),
        "watchDirExists": watch_dir.is_dir(),
        "quietStart": str(c.get("proactiveQuietStart") or "17:30"),
        "quietEnd": str(c.get("proactiveQuietEnd") or "11:00"),
        "isQuietNow": is_quiet_hours(c, now=now),
        "viralMultiplier": float(c.get("viralMultiplier") or 1.8),
        "unreadCount": len(unread),
        "lastScanAt": (row["v"] if row and row["v"] else ""),
    }


class ProactiveWatcher:
    """随 FastAPI 主进程运行的轻量后台巡检线程（零额外 launchd 任务冲突）。"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._stability: dict[str, tuple[int, float, float]] = {}
        self._last_signal_mono = 0.0

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="yingxu-studio-proactive", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        import asyncio
        from . import benchmarks

        # 启动后稍等 3 秒再首次巡检，不拖慢冷启动
        if self._stop.wait(3.0):
            return
        while not self._stop.is_set():
            try:
                cfg = config.load_config()
                if cfg.get("proactiveEnabled", True):
                    if cfg.get("watchEnabled", True):
                        scan_watch_folder_once(self._conn, cfg, stability_tracker=self._stability)
                    sig_interval = max(60, int(cfg.get("signalPollSec") or 900))
                    now_m = time.monotonic()
                    if self._last_signal_mono == 0.0 or (now_m - self._last_signal_mono) >= sig_interval:
                        scan_signals_once(self._conn, cfg)
                        # 每日自动巡检已追踪的对标与老师账号（非静默且超 20 小时自动同步；不强拉离线 Chrome）
                        try:
                            if not is_quiet_hours(cfg):
                                bm_res = asyncio.run(
                                    benchmarks.sync_due_benchmark_accounts(
                                        self._conn,
                                        cfg=cfg,
                                        min_interval_hours=20.0,
                                        force=False,
                                        allow_launch_chrome=False,
                                    )
                                )
                                for hit in (bm_res.get("viralHits") or [])[:5]:
                                    push_inbox_item(
                                        self._conn,
                                        dedup_key=f"bm_viral:{hit.get('url') or hit.get('title')}",
                                        kind="benchmark_viral",
                                        severity="high",
                                        title=f"对标新爆款 {hit.get('multiple')}×：{hit.get('author')}《{str(hit.get('title') or '')[:18]}》",
                                        body=f"赞 {int(hit.get('likes') or 0):,} · 点击进入对标爆款库一键拆解并切入选题。",
                                        route="#feed",
                                        payload=hit,
                                        cfg=cfg,
                                        notify=True,
                                    )
                                # 每日增量全自动管线：对近 7 天新发布且未拆解的对标视频自动转写 + AI 拆解
                                if cfg.get("benchmarkAutoTeardown", True) and int(bm_res.get("synced") or 0) > 0:
                                    td_res = benchmarks.auto_teardown_recent_benchmarks(self._conn, cfg=cfg)
                                    for item in (td_res.get("processed") or [])[:5]:
                                        push_inbox_item(
                                            self._conn,
                                            dedup_key=f"bm_td:{item.get('id')}",
                                            kind="benchmark_teardown",
                                            severity="normal",
                                            title=f"已自动拆解对标新片：{item.get('author')}《{str(item.get('title') or '')[:18]}》",
                                            body=f"主线：{str(item.get('mainline') or '')[:60]} · 点进去直接挑 7 角度开写。",
                                            route="#feed",
                                            payload=item,
                                            cfg=cfg,
                                            notify=True,
                                        )
                        except Exception:
                            pass
                        self._last_signal_mono = now_m
                poll_s = max(3, int(cfg.get("watchPollSec") or 8))
            except Exception:
                poll_s = 15
            self._stop.wait(poll_s)

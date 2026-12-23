"""映序工坊 统一流程状态机（SOP Engine）与 3 套声明式流程模板。

严格守住人机边界：
- 人类掌控：选题与写稿（绝不代写初稿）、拍摄、前 3 秒 Hook 拍板、6 选 1 标题、动效轻/中/重档位、封面 Input、逐平台 Approve 发布。
- Agent 负责：流程驱动、KPI 跟踪、原片转写与粗剪、口播/非口播与 A/B-roll 规划、前 3 秒建议、6 标题备选、封面生成、全平台文案适配、专用 Chrome 填表与发后采数。
"""
from __future__ import annotations

import json
import re
import sqlite3
import subprocess
from pathlib import Path
from typing import Any

from . import ai, config, covers, cutter, db, editroom, events, metrics, platform_cli, platforms, projects, publisher

MOTION_TO_DENSITY = {"light": "低", "medium": "中", "heavy": "高"}
MOTION_LABELS = {"light": "轻动效", "medium": "中等动效", "heavy": "重动效"}

WORKFLOW_TEMPLATES: dict[str, dict[str, Any]] = {
    "talk_video": {
        "id": "talk_video",
        "name": "口播视频主流程",
        "desc": "人写稿 + 人拍原片 → Agent 接管转写/A-B roll/Hook建议/6标题 → 人拍板 → Agent 渲染+封面+填表 → 人逐平台 Approve",
        "steps": [
            {"id": "script", "label": "写稿", "owner": "human", "desc": "由你定题并亲手写核心口播稿（Agent 不代写初稿）"},
            {"id": "shoot", "label": "开拍交原片", "owner": "human", "desc": "录完口播原片后把文件路径交给 Agent"},
            {"id": "ingest_plan", "label": "转写与剪辑策划", "owner": "agent", "desc": "离线转写、标口误、判口播/非口播与 A/B-roll、出前 3 秒 Hook 建议与 6 动机标题"},
            {"id": "decide", "label": "拍板确认", "owner": "human", "desc": "审定前 3 秒 Hook、6 选 1 标题（或自写）、选动效档位（轻/中/重）与封面一句话想法"},
            {"id": "produce", "label": "渲染与打包", "owner": "agent", "desc": "按选定档位出片、生成 3 比例封面、适配所有启用平台中英文文案"},
            {"id": "approve_publish", "label": "预览并逐平台发布", "owner": "human", "desc": "Agent 填好表单截图留档，你在面板核对后逐一 Approve 发出"},
            {"id": "review", "label": "复盘追踪", "owner": "agent", "desc": "归档进复盘，自动采集播放触达与涨粉"},
        ],
    },
    "screen_or_broll": {
        "id": "screen_or_broll",
        "name": "非口播 / 录屏混剪流程",
        "desc": "跳过口播提词，直接交录屏或素材原片给 Agent 规划节奏、出 6 标题与封面后发布",
        "steps": [
            {"id": "ingest_plan", "label": "素材解析与策划", "owner": "agent", "desc": "识别画面节奏与语音、规划 A/B-roll 与前 3 秒抓手、出 6 动机标题"},
            {"id": "decide", "label": "拍板确认", "owner": "human", "desc": "选标题、定动效档位（轻/中/重）与封面想法"},
            {"id": "produce", "label": "渲染与打包", "owner": "agent", "desc": "出片、生成 3 比例封面并适配多平台文案"},
            {"id": "approve_publish", "label": "预览并逐平台发布", "owner": "human", "desc": "Agent 填好表，逐平台 Approve 发出"},
            {"id": "review", "label": "复盘追踪", "owner": "agent", "desc": "归档进复盘追踪触达"},
        ],
    },
    "text_card": {
        "id": "text_card",
        "name": "纯图文 / 英文短帖流程",
        "desc": "自己写核心观点 → Agent 适配中英文图文卡与各文字平台文案 → 逐平台 Approve",
        "steps": [
            {"id": "script", "label": "写核心观点", "owner": "human", "desc": "写下你想表达的核心判断与真实案例"},
            {"id": "decide", "label": "选标题与封面想法", "owner": "human", "desc": "敲定标题与图文卡主视觉方向"},
            {"id": "produce", "label": "生成图文卡与文案", "owner": "agent", "desc": "生成英文杂志图文卡与各平台本地化文案"},
            {"id": "approve_publish", "label": "逐平台 Approve 发布", "owner": "human", "desc": "核对预览并逐平台确认发出"},
            {"id": "review", "label": "复盘追踪", "owner": "agent", "desc": "归档进复盘"},
        ],
    },
}

KV_KEY = "workflow_active_item"


def list_workflows() -> list[dict[str, Any]]:
    return list(WORKFLOW_TEMPLATES.values())


def load_active_item(conn: sqlite3.Connection) -> dict[str, Any] | None:
    row = conn.execute("SELECT v FROM kv WHERE k=?", (KV_KEY,)).fetchone()
    if not row or not row["v"]:
        return None
    try:
        obj = json.loads(row["v"])
        if isinstance(obj, dict) and obj.get("title"):
            return obj
    except Exception:
        pass
    return None


def save_active_item(conn: sqlite3.Connection, item: dict[str, Any]) -> dict[str, Any]:
    item["updatedAt"] = db.now_iso()
    conn.execute(
        "INSERT OR REPLACE INTO kv(k, v) VALUES (?, ?)",
        (KV_KEY, json.dumps(item, ensure_ascii=False)),
    )
    conn.commit()
    return item


def clear_active_item(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM kv WHERE k=?", (KV_KEY,))
    conn.commit()


def _step_meta(workflow_id: str, step_id: str) -> dict[str, Any]:
    tpl = WORKFLOW_TEMPLATES.get(workflow_id) or WORKFLOW_TEMPLATES["talk_video"]
    for idx, s in enumerate(tpl["steps"]):
        if s["id"] == step_id:
            return {**s, "index": idx, "total": len(tpl["steps"])}
    return {"id": step_id, "label": step_id, "owner": "human", "desc": "", "index": 0, "total": len(tpl["steps"])}


def _build_agent_hint(item: dict[str, Any] | None, goals_summary: dict[str, Any]) -> str:
    if not item:
        wk_done = goals_summary.get("weeklyPublished", 0)
        wk_goal = goals_summary.get("weeklyGoal", 3)
        days_since = goals_summary.get("daysSinceLastPublish")
        gap_txt = f"本周 KPI 为 {wk_done}/{wk_goal} 条" + (f"（已停更 {days_since} 天）" if days_since is not None else "")
        return (
            f"当前流水线为空（Clean Slate），{gap_txt}。"
            "请询问用户：1）自己写好了什么选题/稿子（调用 studio_start_item 登记，严禁代写初稿），"
            "或者 2）是否已有录好的原片视频路径（直接调用 studio_ingest_video 接管后期）。"
        )
    st = item.get("step") or "script"
    title = item.get("title") or ""
    if st == "script":
        return f"当前产品《{title}》停在「写稿」：请等待用户自己写完稿子或提供录好的原片路径，不要替用户代写初稿。"
    if st == "shoot":
        return f"当前产品《{title}》稿件已就绪，正在等用户拍摄原片。拿到 .mp4/.mov 路径后立刻调用 studio_ingest_video。"
    if st == "decide":
        return (
            f"当前产品《{title}》已完成转写、A/B-roll 规划、前 3 秒 Hook 建议与 6 个标题备选，正等待用户拍板。"
            "请向用户展示 hookCandidates（前 3 秒建议）和 titleCandidates（6 个标题），"
            "向用户确认：① 采用哪个标题（或自写）、② 前 3 秒 Hook 怎么定、③ 动效档位（light/medium/heavy）、④ 封面一句话想法，"
            "确认后调用 studio_apply_decisions，再调用 studio_produce_package。"
        )
    if st == "produce":
        return f"用户已完成《{title}》的拍板（标题/动效档位/封面想法已锁定），请立刻调用 studio_produce_package 渲染成片（或在 Editroom 在线时进入多轨时间轴）、出 3 比例封面并适配全平台文案。"
    if st == "edit_in_editroom":
        return (
            f"《{title}》已进入最终剪辑阶段（Editroom 多轨时间轴）："
            "请直接按 activeItem.editSpec 调用 Editroom MCP 工具装配时间轴，完成后停下来让用户在 Editroom GUI 微调并导出成片，"
            "拿到导出后的 .mp4 路径后调用 studio_sync_editroom_export 自动续跑 3 比例封面与全平台文案打包。"
        )
    if st == "approve_publish":
        return (
            f"《{title}》的成片、封面与分平台文案已就绪！"
            "请提示用户在 映序工坊 桌面面板预览封面/文案；若尚未填表，调用 studio_prepare_publish 启动专用 Chrome 自动填表，"
            "随后等待用户逐平台 Approve 发出，发完后调用 studio_mark_published 或 studio_archive_item 归档进复盘。"
        )
    return f"《{title}》已进入复盘阶段，可调用 studio_archive_item 清理当前工位准备下一条。"


def get_studio_status(conn: sqlite3.Connection, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or config.load_config()
    an = metrics.build_analytics(conn)
    g = an.get("goals") or {}
    weekly_goal = max(1, int(cfg.get("weeklyVideoGoal") or 3))
    reach_goal = max(10000, int(cfg.get("reach30dGoal") or 1000000))
    weekly_done = int(g.get("weeklyPublished") or 0)
    reach_30d = int(g.get("reach30d") or 0)
    avg_reach = int(g.get("avgReachPerEp") or 0)

    goals_summary = {
        "weeklyPublished": weekly_done,
        "weeklyGoal": weekly_goal,
        "weeklyMet": weekly_done >= weekly_goal,
        "weekRangeLabel": g.get("weekRangeLabel") or "",
        "daysSinceLastPublish": g.get("daysSinceLastPublish"),
        "lastPublishDate": g.get("lastPublishDate") or "",
        "reach30d": reach_30d,
        "reach30dGoal": reach_goal,
        "reachAllTime": int(g.get("reachAllTime") or 0),
        "avgReachPerEp": avg_reach,
        "medianReachPerEp": int(g.get("medianReachPerEp") or 0),
        "episodesNeededAtCurrentAvg": (int((reach_goal + avg_reach - 1) // avg_reach) if avg_reach > 0 else None),
        "episodesNeededAt100k": max(1, int((reach_goal + 99999) // 100000)),
        "platformViews": an.get("platformViews") or {},
    }

    item = load_active_item(conn)
    if item:
        item = {
            **item,
            "stepMeta": _step_meta(item.get("workflow", "talk_video"), item.get("step", "script")),
            "workflowName": (WORKFLOW_TEMPLATES.get(item.get("workflow", "talk_video")) or {}).get("name", "口播视频主流程"),
        }

    ps = platforms.get_platform_status_map(conn)
    fol_map = platforms.get_followers_map(conn, days=30)
    connected = []
    unconnected = []
    for pid in platforms.PLAT_ORDER:
        info = ps.get(pid) or {}
        if info.get("disabled"):
            continue
        has_data = bool(fol_map.get(pid)) or (an.get("platformCounts", {}).get(pid, 0) > 0)
        entry = {
            "platform": pid,
            "name": platforms.PLATFORM_SPECS[pid]["name"],
            "followers": (list(fol_map[pid].values())[-1] if fol_map.get(pid) else 0),
            "works": an.get("platformCounts", {}).get(pid, 0),
            "views": (an.get("platformViews") or {}).get(pid, 0),
        }
        if has_data:
            connected.append(entry)
        else:
            unconnected.append(entry)

    try:
        inbox_unread = int(conn.execute("SELECT COUNT(*) AS c FROM inbox_items WHERE status='unread'").fetchone()["c"])
    except Exception:
        inbox_unread = 0

    return {
        "ok": True,
        "activeItem": item,
        "goals": goals_summary,
        "connectedPlatforms": connected,
        "unconnectedPlatforms": unconnected,
        "workflows": list_workflows(),
        "editroom": editroom.probe_editroom(cfg),
        "editEnginePreference": str(cfg.get("editEngine") or "auto"),
        "cliAdapters": platform_cli.list_adapters_status(cfg),
        "platformTransportMode": str(cfg.get("platformTransportMode") or "cli_first"),
        "inboxUnreadCount": inbox_unread,
        "watchDir": str(Path(str(cfg.get("watchDir") or config.DEFAULT_CONFIG["watchDir"])).expanduser()),
        "nextForAgent": _build_agent_hint(item, goals_summary),
        "rules": [
            "严禁代写初稿或擅自替用户挑题：核心选题和口播稿必须来自用户本人。",
            "动效不要求用户逐镜头挑选，只需让用户选 light（轻）/ medium（中）/ heavy（重）。",
            "标题必须提供 6 个不同动机的 candidates 让用户挑 1 个（或自写）。",
            "出封面之前需先询问用户对封面的一句话想法（cover_input）。",
            "Editroom 仅在最终 produce 阶段介入（Spec Table 阶段不调 Editroom），装配完交由用户在 GUI 微调并导出回流。",
            "多平台发布必须停在发布前，由用户逐平台 Approve 发出。",
        ],
    }


def start_item(
    conn: sqlite3.Connection,
    *,
    title: str,
    workflow: str = "talk_video",
    script: str = "",
) -> dict[str, Any]:
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("title 不能为空（核心选题必须由用户提供）")
    wf = workflow if workflow in WORKFLOW_TEMPLATES else "talk_video"
    ts = db.now_iso()
    has_script = len((script or "").strip()) >= 30

    # 同步登记到 topics（保留用户自己的稿子）
    cur = conn.execute(
        """INSERT INTO topics(title, stage, score, source_ref, body, hooks_json, picked_hook, audit_json, final_at, trash, created_at, updated_at)
           VALUES (?, ?, 15, 'Agent 登记', ?, '[]', 0, '{}', ?, 0, ?, ?)""",
        (clean_title, "剪" if has_script else "写", script or "", ts if has_script else None, ts, ts),
    )
    topic_id = int(cur.lastrowid)

    # 同步初始化剪辑工位（清空旧残留）
    crow = conn.execute("SELECT id FROM cut_projects ORDER BY id ASC LIMIT 1").fetchone()
    if crow:
        cut_id = int(crow["id"])
        conn.execute(
            """UPDATE cut_projects
               SET topic_id=?, title=?, source_file='', duration='', worktable_path='', hook_idx_json='[]', lines_json='[]', shots_json='[]', status='cutting', updated_at=?
               WHERE id=?""",
            (topic_id, clean_title, ts, cut_id),
        )
    else:
        c2 = conn.execute(
            """INSERT INTO cut_projects(topic_id, episode, title, source_file, duration, density, burn_subs, hook_idx_json, lines_json, shots_json, status, updated_at)
               VALUES (?, 1, ?, '', '', '中', 1, '[]', '[]', '[]', 'cutting', ?)""",
            (topic_id, clean_title, ts),
        )
        cut_id = int(c2.lastrowid)
    conn.execute("DELETE FROM kv WHERE k=?", (f"cut_plan:{cut_id}",))
    conn.execute(
        "INSERT OR REPLACE INTO kv(k, v) VALUES (?, ?)",
        (f"cut_meta:{cut_id}", json.dumps({"mode": "rough", "dropIdx": [], "pauseS": 0.8, "srtPath": "", "outputPath": "", "publishFolder": "", "videoInfo": None, "hasRealTranscript": False}, ensure_ascii=False)),
    )
    conn.commit()

    step = "shoot" if (wf == "talk_video" and has_script) else ("ingest_plan" if wf == "screen_or_broll" else "script")
    if wf == "text_card" and has_script:
        step = "decide"

    item = save_active_item(conn, {
        "id": f"item:{topic_id}",
        "title": clean_title,
        "workflow": wf,
        "step": step,
        "script": script or "",
        "topicId": topic_id,
        "cutId": cut_id,
        "episodeId": None,
        "videoPath": "",
        "outputPath": "",
        "transcript": "",
        "videoStyle": "口播" if wf == "talk_video" else "非口播",
        "abRollPlan": [],
        "hookCandidates": [],
        "hookApproved": "",
        "titleCandidates": [],
        "pickedTitle": clean_title,
        "motionLevel": "medium",
        "coverInput": "",
        "covers": {},
        "awaitingHuman": True,
    })
    db.log_event(conn, f"#{topic_id}", "Agent SOP", "登记新内容项", f"{clean_title[:24]} ({wf})")
    events.BUS.publish("item_started", {
        "itemId": item["id"],
        "title": clean_title,
        "route": "#dashboard",
        "toast": f"Agent 已登记在制内容《{clean_title[:16]}》",
    })
    return {"ok": True, "item": item, "status": get_studio_status(conn)}


def _analyze_edit_and_hooks(
    title: str,
    transcript: str,
    lines: list[dict[str, Any]],
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """调用本地 AI 判断口播/非口播、A/B-roll 切换建议，并生成 3 条前 3 秒 Hook 备选。"""
    sample = (transcript or "\n".join(f"[{l.get('ts', '00:00')}] {l.get('text', '')}" for l in lines[:40])).strip()
    # 开场只取时间轴上能实际前置的原话。首句已经在正文开头，不再重复播放。
    kept = [ln for ln in lines if not ln.get("cut") and str(ln.get("text") or "").strip()]
    choices = [ln for ln in kept[1:] if 0 < ln["end"] - ln["start"] <= cutter.videocut.MAX_HOOK_TOTAL_S]
    choices.sort(key=lambda ln: (not bool(re.search(r"[？?!！0-9]|为什么|结果|其实", ln["text"])),
                                 abs(ln["end"] - ln["start"] - 3)))
    originals = list(dict.fromkeys(ln["text"].strip() for ln in choices))
    fallback_hooks = originals[:3]
    fallback_ab = [
        {"ts": "00:00-00:05", "roll": "A-roll", "note": "真人口播直视镜头抛出前 3 秒 Hook，配居中大字强调"},
        {"ts": "00:05-00:25", "roll": "B-roll", "note": "切录屏/界面实操演示支撑核心论点"},
        {"ts": "00:25-结尾", "roll": "A-roll", "note": "切回真人口播做结论收口与行动号召"},
    ]
    if not sample:
        return {"videoStyle": "口播", "hookCandidates": fallback_hooks, "abRollPlan": fallback_ab}

    prompt = (
        "你是短视频后期导演助手。根据下面的视频标题和逐字稿，只输出严格 JSON（不要 markdown 代码块），包含：\n"
        '1. "videoStyle": "口播" 或 "非口播/录屏"\n'
        '2. "hookCandidates": 从原片逐字稿中逐字选择最多 3 条完整原句作为开场，勿改写，不要添加标签。没有合适原句则返回空数组。\n'
        '3. "abRollPlan": 长度为 3-5 的数组，每项含 {"ts": "00:00-00:10", "roll": "A-roll"或"B-roll", "note": "画面与剪辑建议"}\n\n'
        f"标题：{title}\n逐字稿：\n{sample[:3500]}"
    )
    try:
        res = ai.run_prompt(prompt, cfg=cfg, timeout=55)
        raw = str(res.get("text") or "").strip()
        m = re.search(r"\{[\s\S]*\}", raw)
        if m:
            obj = json.loads(m.group(0))
            hooks = [str(x).strip() for x in (obj.get("hookCandidates") or []) if str(x).strip() in originals]
            ab = obj.get("abRollPlan") if isinstance(obj.get("abRollPlan"), list) else []
            style = str(obj.get("videoStyle") or "口播").strip()
            return {
                "videoStyle": style or "口播",
                "hookCandidates": list(dict.fromkeys(hooks + fallback_hooks))[:3],
                "abRollPlan": ab[:6] or fallback_ab,
            }
    except Exception:
        pass
    return {"videoStyle": "口播", "hookCandidates": fallback_hooks, "abRollPlan": fallback_ab}


def ingest_video(
    conn: sqlite3.Connection,
    *,
    video_path: str,
    title: str = "",
    workflow: str = "",
    skip_transcribe: bool = False,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """接管已拍原片：校验 → 离线转写与标口误 → 判口播/A-B roll + 前 3 秒 Hook 建议 + 6 动机标题 → 等用户拍板。"""
    cfg = cfg or config.load_config()
    vp = Path(video_path).expanduser().resolve()
    if not vp.is_file():
        raise ValueError(f"找不到本地原片文件：{video_path}")

    item = load_active_item(conn)
    clean_title = (title or (item or {}).get("title") or vp.stem).strip()
    wf = workflow or (item or {}).get("workflow") or "talk_video"
    if not item:
        start_item(conn, title=clean_title, workflow=wf)
        item = load_active_item(conn) or {}

    cut_id = int(item.get("cutId") or 1)
    ts = db.now_iso()

    # 1. 探测原片信息
    try:
        vinfo = cutter.probe_video(vp)
    except Exception:
        vinfo = {"width": 0, "height": 0, "fps": 0, "durationText": "", "sizeMb": round(vp.stat().st_size / (1024 * 1024), 1)}

    # 2. 离线转写 + 标口误（若 skip_transcribe 或转写引擎未就绪则平滑回退用已有稿件）
    lines: list[dict[str, Any]] = []
    drop_idx: list[int] = []
    srt_path = ""
    tr = {}
    transcript = str(item.get("script") or "").strip()
    nearby_srt = vp.with_suffix(".srt")
    if nearby_srt.is_file():
        try:
            tr = cutter.parse_srt(nearby_srt)
        except cutter.CutError as exc:
            raise ValueError(str(exc)) from exc
        lines = tr["lines"]
        drop_idx = tr["drop"]
        srt_path = str(nearby_srt)
        transcript = "\n".join(l["text"] for l in lines if l["i"] not in drop_idx)
    elif not skip_transcribe:
        try:
            tr = cutter.transcribe_video(vp, cfg=cfg)
            lines = tr.get("lines") or []
            drop_idx = tr.get("dropIdx") or []
            srt_path = str(tr.get("srtPath") or "")
            if lines:
                transcript = "\n".join(str(l.get("text") or "") for l in lines if l.get("i") not in drop_idx)
        except Exception:
            pass

    conn.execute("DELETE FROM kv WHERE k=?", (f"cut_plan:{cut_id}",))
    if lines and tr.get("sentences"):
        saved_plan = {k: tr[k] for k in ("engine", "sentences", "marks", "lines", "drop", "hooks", "pause_s") if k in tr}
        conn.execute("INSERT OR REPLACE INTO kv(k,v) VALUES (?,?)",
                     (f"cut_plan:{cut_id}", json.dumps(saved_plan,ensure_ascii=False)))
    conn.execute(
        "UPDATE cut_projects SET title=?, source_file=?, duration=?, lines_json=?, hook_idx_json='[]', shots_json='[]', worktable_path='', status='cutting', updated_at=? WHERE id=?",
        (clean_title, str(vp), str(vinfo.get("durationText") or ""), json.dumps(lines, ensure_ascii=False), ts, cut_id),
    )
    conn.execute(
        "INSERT OR REPLACE INTO kv(k, v) VALUES (?, ?)",
        (f"cut_meta:{cut_id}", json.dumps({
            "mode": "rough",
            "dropIdx": drop_idx,
            "pauseS": 0.8,
            "srtPath": srt_path,
            "outputPath": "",
            "publishFolder": "",
            "videoInfo": vinfo,
            "hasRealTranscript": bool(lines),
        }, ensure_ascii=False)),
    )
    conn.commit()

    # 3. 确保有对应的发布期次记录（用于挂载 6 标题 candidates、封面与各平台文案）
    ep_id = item.get("episodeId")
    previous = publisher.get_episode(conn, int(ep_id)) if ep_id else None
    if not previous or previous.get("videoPath") or item.get("videoPath") != str(vp):
        max_ep = conn.execute("SELECT COALESCE(MAX(episode), 0) AS m FROM publish_episodes").fetchone()["m"]
        next_ep = int(max_ep) + 1
        pj = {"episode": next_ep, "title": clean_title, "description": "", "tags": [], "platforms": {}}
        cur = conn.execute(
            """INSERT INTO publish_episodes(episode, nick, title, campaign, schedule, video_path, cover_v_path, cover_h_path, publish_json, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (next_ep, clean_title[:24], clean_title, f"ep{next_ep}", "", "", "", "", json.dumps(pj, ensure_ascii=False), ts, ts),
        )
        ep_id = int(cur.lastrowid)
        for pid in platforms.PLAT_ORDER:
            conn.execute(
                "INSERT OR IGNORE INTO publish_tasks(episode_id, platform, state, detail, url, screenshot_path, metrics_json, updated_at) VALUES (?,?,'planned','等待打包后填表','','','{}',?)",
                (ep_id, pid, ts),
            )
        conn.commit()
    else:
        # 原片只保存在剪辑工程，不能作为可发布的视频写入发布台。
        conn.execute("UPDATE publish_episodes SET title=?, video_path='', cover_v_path='', cover_h_path='', updated_at=? WHERE id=?",
                     (clean_title, ts, int(ep_id)))
        conn.commit()

    # 4. AI 规划：口播/非口播 + A/B-roll + 前 3 秒 Hook 建议 + 6 个动机标题备选
    plan = _analyze_edit_and_hooks(clean_title, transcript, lines, cfg)
    try:
        t_res = publisher.generate_title_candidates(conn, int(ep_id), transcript=transcript, cfg=cfg)
        title_candidates = t_res.get("candidates") or []
    except Exception:
        title_candidates = [
            {"motive": "原题", "title": clean_title, "reason": "未生成候选标题，保留原题", "cover_text": clean_title[:12]},
        ]

    edit_spec = editroom.build_edit_spec(
        title=clean_title,
        video_path=str(vp),
        video_info=vinfo,
        lines=lines,
        drop_idx=drop_idx,
        ab_roll_plan=plan["abRollPlan"],
        hook_approved="",
        motion_level=str(item.get("motionLevel") or "medium"),
    )

    item.update({
        "title": clean_title,
        "workflow": wf,
        "step": "decide",
        "episodeId": int(ep_id),
        "videoPath": str(vp),
        "outputPath": "",
        "subtitlePath": "",
        "hookApproved": "",
        "pickedTitle": clean_title,
        "covers": {},
        "videoInfo": vinfo,
        "transcript": transcript,
        "videoStyle": plan["videoStyle"],
        "abRollPlan": plan["abRollPlan"],
        "editSpec": edit_spec,
        "hookCandidates": plan["hookCandidates"],
        "titleCandidates": title_candidates,
        "awaitingHuman": True,
    })
    save_active_item(conn, item)
    db.log_event(conn, f"EP{ep_id}", "Agent SOP", "原片预处理完成",
                 f"{plan['videoStyle']} · {len(title_candidates)} 个标题，{len(plan['hookCandidates'])} 个开场备选")
    events.BUS.publish("titles_ready", {
        "itemId": item["id"],
        "episodeId": int(ep_id),
        "route": "#pub-pack",
        "autoFocus": True,
        "toast": f"原片已接入，{len(plan['hookCandidates'])} 个开场与 {len(title_candidates)} 个标题备选，等待确认。",
    })
    return {
        "ok": True,
        "item": item,
        "videoInfo": vinfo,
        "linesCount": len(lines),
        "droppedFillersCount": len(drop_idx),
        "videoStyle": plan["videoStyle"],
        "abRollPlan": plan["abRollPlan"],
        "editSpec": edit_spec,
        "hookCandidates": plan["hookCandidates"],
        "titleCandidates": title_candidates,
        "status": get_studio_status(conn, cfg),
    }


def apply_decisions(
    conn: sqlite3.Connection,
    *,
    title: str = "",
    title_index: int | None = None,
    hook_approved: str = "",
    motion_level: str = "medium",
    cover_input: str = "",
    edit_engine: str = "",
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """录入人类拍板：选定或自写标题、前 3 秒 Hook 确认、动效档位（light/medium/heavy）、封面想法与可选剪辑引擎。"""
    cfg = cfg or config.load_config()
    item = load_active_item(conn)
    if not item:
        raise ValueError("当前流水线没有在制内容，请先调用 studio_start_item 或 studio_ingest_video")

    lvl = motion_level if motion_level in MOTION_TO_DENSITY else "medium"
    cands = item.get("titleCandidates") or []
    picked_title = (title or "").strip()
    picked_idx = title_index
    cover_text = (cover_input or "").strip()

    if not picked_title and picked_idx is not None and 0 <= picked_idx < len(cands):
        picked_title = str(cands[picked_idx].get("title") or "").strip()
        if not cover_text:
            cover_text = str(cands[picked_idx].get("cover_text") or "").strip()
    if not picked_title:
        picked_title = item.get("pickedTitle") or item.get("title") or ""

    ts = db.now_iso()
    if item.get("cutId"):
        conn.execute(
            "UPDATE cut_projects SET title=?, density=?, updated_at=? WHERE id=?",
            (picked_title, MOTION_TO_DENSITY[lvl], ts, int(item["cutId"])),
        )
    if item.get("topicId"):
        conn.execute("UPDATE topics SET title=?, updated_at=? WHERE id=?", (picked_title, ts, int(item["topicId"])))
    if item.get("episodeId"):
        try:
            publisher.pick_title_candidate(
                conn,
                int(item["episodeId"]),
                index=picked_idx,
                title=picked_title,
                cover_text=cover_text or picked_title[:18],
            )
        except Exception:
            conn.execute("UPDATE publish_episodes SET title=?, updated_at=? WHERE id=?", (picked_title, ts, int(item["episodeId"])))
            conn.commit()
    conn.commit()

    hook_final = (hook_approved or item.get("hookApproved") or "").strip()
    eng_pref = (edit_engine or item.get("editEngine") or "").strip().lower()
    if eng_pref not in ("", "auto", "ffmpeg", "editroom"):
        eng_pref = ""

    # 同步刷新 editSpec（把人类拍板后的标题、Hook、动效档位写进剪辑规范）
    existing_spec = item.get("editSpec") if isinstance(item.get("editSpec"), dict) else None
    if existing_spec:
        updated_spec = {
            **existing_spec,
            "title": picked_title,
            "hookApproved": hook_final,
            "motionLevel": lvl,
        }
    elif item.get("videoPath"):
        updated_spec = editroom.build_edit_spec(
            title=picked_title,
            video_path=str(item.get("videoPath") or ""),
            video_info=item.get("videoInfo") if isinstance(item.get("videoInfo"), dict) else None,
            ab_roll_plan=item.get("abRollPlan") if isinstance(item.get("abRollPlan"), list) else None,
            hook_approved=hook_final,
            motion_level=lvl,
        )
    else:
        updated_spec = None

    item.update({
        "title": picked_title,
        "pickedTitle": picked_title,
        "hookApproved": hook_final,
        "motionLevel": lvl,
        "coverInput": cover_text,
        "editEngine": eng_pref,
        "editSpec": updated_spec,
        "step": "produce",
        "awaitingHuman": False,
    })
    save_active_item(conn, item)
    db.log_event(conn, item.get("id", "SOP"), "人类拍板", "已确认标题/动效/封面方向", f"{MOTION_LABELS[lvl]} · {picked_title[:20]}")
    events.BUS.publish("decisions_applied", {
        "itemId": item["id"],
        "episodeId": item.get("episodeId"),
        "route": "#pub-pack",
        "toast": f"已锁定拍板：{MOTION_LABELS[lvl]} · 《{picked_title[:16]}》",
    })
    return {"ok": True, "item": item, "status": get_studio_status(conn, cfg)}


def _verified_output(path: str, source: str) -> Path:
    out = Path(path).expanduser().resolve()
    if not out.is_file() or not out.stat().st_size or out.suffix.lower() not in (".mp4", ".mov"):
        raise ValueError("待打包的成片必须是非空的 MP4 或 MOV 文件")
    original = Path(source).expanduser().resolve() if source else None
    if original and (original == out or (original.is_file() and out.samefile(original))):
        raise ValueError("不能把原片作为剪辑成片，请指定独立的导出文件。")
    try:
        info = cutter.probe_video(out, require_audio=False)
    except (cutter.CutError, OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"无法读取出片文件：{exc}") from exc
    if float(info.get("duration") or 0) <= 0:
        raise ValueError("成片没有有效时长，请重新导出。")
    return out


def _read_cut_state(conn, item):
    cut_id = int(item["cutId"])
    row = conn.execute("SELECT * FROM cut_projects WHERE id=?", (cut_id,)).fetchone()
    if not row or not row["source_file"] or Path(row["source_file"]).resolve() != Path(item["videoPath"]).resolve():
        raise ValueError("剪辑台原片已变更，请重新接入本期视频后再制作。")
    def load(key):
        rec = conn.execute("SELECT v FROM kv WHERE k=?", (f"{key}:{cut_id}",)).fetchone()
        return json.loads(rec["v"]) if rec else {}
    return dict(row), load("cut_plan"), load("cut_meta")


def _render_workflow_video(conn, item, title, cfg, burn_subs):
    row, plan, meta = _read_cut_state(conn, item)
    if not plan.get("sentences"):
        raise ValueError("尚无剪辑时间轴，请先转写、导入 SRT 字幕，或指定已剪好的独立成片。")
    drop = list(meta.get("dropIdx", plan.get("drop", [])))
    hooks = json.loads(row["hook_idx_json"] or "[]")
    approved = str(item.get("hookApproved") or "").strip()
    if approved and not hooks:
        # 仅前置真实原片中的连续语句，不凭文案臆造时间戳。
        def normalize(text):
            return re.sub(r"[\W_]+", "", text).casefold()
        goal = normalize(approved)
        sentences = plan["sentences"]
        for start in range(len(sentences)):
            text, ids = "", []
            for s in sentences[start:start + cutter.videocut.MAX_HOOKS]:
                if s["id"] in drop:
                    break
                text += normalize(s["text"])
                ids.append(s["id"])
                if goal and text == goal:
                    hooks = ids
                    break
                if not goal.startswith(text):
                    break
            if hooks:
                break
        if not hooks:
            raise ValueError("已选开场与原片台词不匹配，请在剪辑台勾选开场语句或指定已剪好的成片。")
    directory = projects.create_export_dir(title, cfg=cfg)
    target = directory / "final" / "上传" / "视频（全平台）.mp4"
    source = item["videoPath"]
    try:
        rendered = cutter.render_rough_cut(Path(source), plan, target, drop=drop, hooks=hooks, burn_subs=burn_subs,
                                           pause_s=float(meta.get("pauseS", 0.8)), aspect=meta.get("aspect") or "keep")
        result = _verified_output(str(target), source)
        subtitle_path = cutter.write_rendered_srt(target.parent, rendered.get("subtitleText", ""))
    except (cutter.CutError, OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"粗剪失败，未推进发布流程：{exc}") from exc
    if _read_cut_state(conn, item) != (row, plan, meta) or load_active_item(conn) != item:
        raise ValueError("渲染期间当前工程或剪辑方案已变更，未绑定旧成片，请重新制作。")
    item["transcript"] = "\n".join(s["text"] for s in plan["sentences"] if s["id"] not in drop)
    return result, subtitle_path


def produce_package(
    conn: sqlite3.Connection,
    *,
    burn_subs: bool = True,
    generate_covers: bool = True,
    localize_copy: bool = True,
    edit_engine: str = "",
    output_video_path: str = "",
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """按用户拍板执行最终出片与打包：
    - 当剪辑引擎解析为 `editroom` 且尚未提供成片路径时，直接交棒给 Editroom MCP 按 `editSpec` 摆时间轴，
      停在 `edit_in_editroom` 供人类在 Editroom GUI 微调并导出，随后经 `sync_editroom_export` 回流续跑封面与文案。
    - 否则（内置 `ffmpeg` / 纯图文 / 已拿到成片）直接生成 3 比例封面 + 全平台中英文案并进入 `approve_publish`。
    """
    cfg = cfg or config.load_config()
    item = load_active_item(conn)
    if not item:
        raise ValueError("当前流水线没有在制内容")

    ep_id = item.get("episodeId")
    title = item.get("pickedTitle") or item.get("title") or "未命名内容"
    ts = db.now_iso()
    wf = str(item.get("workflow") or "talk_video")

    # 1. 若有原片视频且未传入成片，解析是否交棒给 Editroom（只在最后 produce 阶段介入）
    requested_engine = (edit_engine or item.get("editEngine") or "").strip().lower()
    has_video_workflow = wf != "text_card" and bool(item.get("videoPath"))
    engine_res = editroom.resolve_edit_engine(
        cfg,
        requested=requested_engine,
        motion_level=str(item.get("motionLevel") or "medium"),
    ) if has_video_workflow else {"engine": "ffmpeg", "mode": "text_card", "online": False, "needsLaunch": False, "reason": "纯图文流程无需视频剪辑引擎"}

    if has_video_workflow and not output_video_path and engine_res["engine"] == "editroom":
        spec = item.get("editSpec") or editroom.build_edit_spec(
            title=title,
            video_path=str(item.get("videoPath") or ""),
            video_info=item.get("videoInfo") if isinstance(item.get("videoInfo"), dict) else None,
            ab_roll_plan=item.get("abRollPlan") if isinstance(item.get("abRollPlan"), list) else None,
            hook_approved=str(item.get("hookApproved") or ""),
            motion_level=str(item.get("motionLevel") or "medium"),
        )
        if engine_res.get("needsLaunch"):
            return {
                "ok": False,
                "needsEditroomLaunch": True,
                "editEngine": engine_res,
                "editSpec": spec,
                "error": engine_res["reason"],
                "status": get_studio_status(conn, cfg),
            }
        item.update({
            "step": "edit_in_editroom",
            "editEngineUsed": "editroom",
            "editSpec": spec,
            "awaitingHuman": True,
        })
        save_active_item(conn, item)
        db.log_event(conn, item.get("id", "SOP"), "Editroom 交棒", "进入多轨时间轴精剪", f"{title[:20]} · 等待 GUI 微调导出")
        events.BUS.publish("editroom_handoff", {
            "itemId": item["id"],
            "episodeId": item.get("episodeId"),
            "route": "#pub-pack",
            "toast": f"已按 editSpec 交棒 Editroom 装配时间轴：《{title[:16]}》，微调导出后自动续跑封面与发布",
        })
        return {
            "ok": True,
            "handoff": "editroom",
            "editEngine": engine_res,
            "editSpec": spec,
            "nextAction": (
                "请直接调用 Editroom MCP（import_media / set_sequence / add_clip / set_captions / set_audio）"
                "按 editSpec 摆好时间轴，停下来让用户在 Editroom GUI 微调并导出成片；"
                "拿到导出后的 .mp4 路径后调用 studio_sync_editroom_export 自动完成封面与发布打包。"
            ),
            "item": item,
            "status": get_studio_status(conn, cfg),
        }

    output_video = ""
    subtitle_path = ""
    if wf != "text_card":
        if output_video_path.strip():
            output_video = str(_verified_output(output_video_path.strip(), item.get("videoPath", "")))
        elif has_video_workflow:
            video, subtitle_path = _render_workflow_video(conn, item, title, cfg, burn_subs)
            output_video = str(video)
        else:
            raise ValueError("请先接入本期原片，或指定独立的导出成片。")

    if not ep_id or not publisher.get_episode(conn, int(ep_id)):
        max_ep = conn.execute("SELECT COALESCE(MAX(episode), 0) AS m FROM publish_episodes").fetchone()["m"]
        next_ep = int(max_ep) + 1
        pj = {"episode": next_ep, "title": title, "description": item.get("script") or "", "tags": [], "platforms": {}}
        cur = conn.execute(
            """INSERT INTO publish_episodes(episode, nick, title, campaign, schedule, video_path, cover_v_path, cover_h_path, publish_json, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (next_ep, title[:24], title, f"ep{next_ep}", "", output_video, "", "", json.dumps(pj, ensure_ascii=False), ts, ts),
        )
        ep_id = int(cur.lastrowid)
        for pid in platforms.PLAT_ORDER:
            conn.execute(
                "INSERT OR IGNORE INTO publish_tasks(episode_id, platform, state, detail, url, screenshot_path, metrics_json, updated_at) VALUES (?,?,'planned','等待填表','','','{}',?)",
                (ep_id, pid, ts),
            )
        conn.commit()
        item["episodeId"] = ep_id

    if output_video:
        video = Path(output_video)
        ep = publisher.get_episode(conn, int(ep_id))
        manifest = dict(ep.get("publishJson") or {})
        for k in ("folder", "cover_169_path", "copy_txt_path", "en_card_path", "subtitle_path"):
            manifest.pop(k, None)
        if subtitle_path:
            manifest["subtitle_path"] = subtitle_path
        if video.parent.name == "上传" and video.parent.parent.name == "final":
            manifest["folder"] = str(video.parents[2])
        manifest.update(title=title, transcript=item.get("transcript") or "")
        publisher.pack_episode(conn, int(ep_id), video_path=output_video, cover_v_path="", cover_h_path="",
                               publish_json=manifest)
        if item.get("cutId"):
            key = f"cut_meta:{item['cutId']}"
            stored = conn.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
            meta = json.loads(stored["v"]) if stored else {}
            meta.update(outputPath=output_video, subtitlePath=subtitle_path, publishFolder=manifest.get("folder", ""),
                        editEngine="editroom" if item.get("step") == "edit_in_editroom" else engine_res["engine"])
            conn.execute("INSERT OR REPLACE INTO kv(k,v) VALUES (?,?)", (key, json.dumps(meta, ensure_ascii=False)))
            conn.execute("UPDATE cut_projects SET status='done', updated_at=? WHERE id=?", (db.now_iso(), int(item["cutId"])))
            conn.commit()

    cov_result: dict[str, Any] = {}
    loc_result: dict[str, Any] = {}

    if generate_covers:
        try:
            headline = item.get("coverInput") or title
            cov_result = covers.generate_episode_covers(conn, int(ep_id), mode="local", headline=headline, cfg=cfg)
        except Exception as exc:
            cov_result = {"ok": False, "error": str(exc)}

    if localize_copy:
        try:
            loc_result = publisher.localize_episode_copy(conn, int(ep_id), cfg=cfg)
        except Exception as exc:
            loc_result = {"ok": False, "error": str(exc)}

    ep = publisher.get_episode(conn, int(ep_id)) or {}
    pj = ep.get("publishJson") or {}
    errors = [f"{name}：{result.get('error') or '制作失败'}" for name, requested, result in
              (("封面", generate_covers, cov_result), ("分平台文案", localize_copy, loc_result))
              if requested and not result.get("ok")]
    if (load_active_item(conn) or {}).get("id") != item.get("id"):
        raise ValueError("打包期间已切换工程，未推进新工程的发布流程。")
    item.update({
        "episodeId": int(ep_id),
        "outputPath": output_video,
        "subtitlePath": subtitle_path,
        "editEngineUsed": "editroom" if item.get("step") == "edit_in_editroom" else engine_res["engine"],
        "covers": {
            "v": ep.get("coverVPath") or pj.get("cover_v_path") or "",
            "h": ep.get("coverHPath") or pj.get("cover_h_path") or "",
            "w169": pj.get("cover_169_path") or "",
        },
        "step": "produce" if errors else "approve_publish",
        "awaitingHuman": True,
    })
    save_active_item(conn, item)
    if errors:
        message = "；".join(errors)
        db.log_event(conn, f"EP{ep_id}", "制作流程", "打包未完成", message[:240])
        return {"ok": False, "error": message, "item": item, "episode": ep, "editEngine": engine_res,
                "covers": cov_result, "localized": loc_result, "status": get_studio_status(conn, cfg)}
    db.log_event(conn, f"EP{ep.get('episode', ep_id)}", "Agent SOP", "成片与封面文案打包完成", f"{MOTION_LABELS.get(item.get('motionLevel', 'medium'), '中等动效')}")
    events.BUS.publish("package_ready", {
        "itemId": item["id"],
        "episodeId": int(ep_id),
        "route": "#pub-pack",
        "autoFocus": True,
        "toast": "所选制作步骤已完成，请在发布台核对成片与文案。",
    })
    return {
        "ok": True,
        "editEngine": engine_res,
        "item": item,
        "subtitlePath": subtitle_path,
        "episode": ep,
        "covers": cov_result,
        "localized": loc_result,
        "status": get_studio_status(conn, cfg),
    }


def sync_editroom_export(
    conn: sqlite3.Connection,
    *,
    output_path: str,
    generate_covers: bool = True,
    localize_copy: bool = True,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """回流 Editroom 导出的成片路径，自动绑定到发布期次并续跑封面生成与全平台文案打包。"""
    cfg = cfg or config.load_config()
    out_p = Path(output_path).expanduser().resolve()
    if not out_p.is_file():
        raise ValueError(f"找不到 Editroom 导出的成片文件：{output_path}")

    item = load_active_item(conn)
    if not item:
        raise ValueError("当前流水线没有在制内容，请先登记或导入原片")

    return produce_package(
        conn,
        generate_covers=generate_covers,
        localize_copy=localize_copy,
        edit_engine="ffmpeg",
        output_video_path=str(out_p),
        cfg=cfg,
    )

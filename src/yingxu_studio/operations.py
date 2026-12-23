"""映序工坊 运营闭环引擎（抖音评论商机雷达 · 合规回评护栏 · 作品转化效率 · 话术复盘）。

设计原则：
1. 100% 零假数据：所有评论、播放、线索与成交均来自真实 CLI / CDP 与 SQLite 落库。
2. 严守合规红线：
   - 仅回复公域评论，绝不主动向陌生人发私信；
   - 回评前强制走敏感引流词检测（禁止微信/外链/二维码等站外导流词）；
   - 必须由用户明确确认（confirmed=True）才发送真实回复。
3. 形成“好就保留，坏就复盘”的商业闭环：
   流量 → 高意向评论 → 合规承接回复 → 入库咨询客户 → 反向归因到具体作品与话术模板。
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any

from . import config, db, platform_cli

DOUYIN_CREATOR_COMMENT_URL = "https://creator.douyin.com/creator-micro/interactive/comment"

REPLY_TEMPLATES: dict[str, dict[str, str]] = {
    "dm_guide": {
        "key": "dm_guide",
        "short": "钩",
        "label": "钩 · 站内私信钩子",
        "desc": "确认对方需要的内容，资料核实后再回复",
        "text_list": "收到，你更需要工具清单还是具体操作步骤？可以在站内私信补充一下。",
        "text_consult": "欢迎在站内私信介绍一下你的项目和预期目标，我先了解一下需求。",
        "text_pain": "方便的话，站内私信说说你尝试了哪些方法、具体卡在哪一步？",
        "text_default": "感谢留言，欢迎在站内私信补充你的情况。",
    },
    "bio_guide": {
        "key": "bio_guide",
        "short": "干",
        "label": "干 · 干货直答建权威",
        "desc": "先在公域给 1 句高价值判断建立信任，不硬推销，顺手留私信口",
        "text_list": "建议先按视频里展示的步骤试一次。你想了解哪部分资料？",
        "text_consult": "项目范围、交付物和时间要求都会影响方案。你希望先解决什么问题？",
        "text_pain": "建议先用一小段内容跑完整个流程，确认效果后再扩大规模。",
        "text_default": "可以先确定想得到的结果，再从最小可验证的步骤开始。",
    },
    "direct_answer": {
        "key": "direct_answer",
        "short": "问",
        "label": "问 · 痛点追问升温",
        "desc": "不推销、先共情戳破卡点，反问 1 句把超弱评论拉成中等对话",
        "text_list": "你更想要入门教程、工具清单，还是完整示例？",
        "text_consult": "目前你已经有了初步方案，还是正在梳理需求？",
        "text_pain": "确实容易卡在这里，你遇到的具体情况是什么？",
        "text_default": "这个点很有意思，你在实际操作时最想解决什么问题？",
    },
}

RECOMMENDED_AVATAR_PERSONA_V2 = """## 人物简介
你是当前创作者授权的 AI 助手，负责整理评论、回应观众问题、记录合作需求。保持友善、简洁、有耐心。仅根据创作者提供的内容与资料介绍作品，不冒充本人，不编造履历、案例、服务或效果。

## 回复原则
1. 观众索取清单、教程或原文时，先核实是否有现成资料及公开入口。没有时坦诚说明，记录需求并等待创作者确认。
2. 观众遇到问题时，优先根据已有内容给出可验证的步骤。缺少必要信息时只追问一个关键条件。
3. 对咨询或合作留言，核实对方的目标与需求，等待创作者本人决定服务范围、报价和交付时间。
4. 不索取联系方式、不主动发送站外联系方式或导流链接、不做收益承诺。

## 回复格式
单条回复控制在 200 字以内，使用自然的中文。遇到不确定的信息，明确标注需要创作者确认。"""


_LIST_KEYWORDS = (
    "清单", "列表", "文档", "链接", "地址", "地止", "github", "开源", "安装包", "发我", "求发",
    "怎么装", "怎么用", "教程", "资料", "工具", "脚本", "模板", "skill", "cli", "工作台",
    "求分享", "怎么下", "哪里下", "求链接", "求一份", "发一份", "ai日报", "日报",
    "爆款拆解", "提示词", "prompt", "三连", "一键三", "求截图", "领资料", "诊断",
)
_CONSULT_KEYWORDS = (
    "多少钱", "价格", "报价", "收费", "付费", "怎么买", "购买", "咨询", "陪跑", "1v1",
    "一对一", "报名", "课程", "会员", "服务", "怎么收费", "能教", "带带",
    "指导", "指点", "定价", "交付", "找你", "后端产品",
)
_COOP_KEYWORDS = (
    "合作", "商务", "联系", "对接", "定制", "代做", "企业", "外包", "约聊", "私聊", "私信你",
)
_PAIN_KEYWORDS = (
    "没赚到", "没有赚钱", "没变现", "不懂流量", "迷茫", "自嗨", "卡点", "挣扎", "焦虑",
    "本地部署", "封号", "封了", "禁言", "头像", "太干了", "变现",
)
_QUESTION_HINTS = (
    "?", "？", "怎么", "如何", "为什么", "为啥", "能不能", "可以吗", "请问",
    "有没有", "区别", "封号", "风控", "卡住", "报错", "失败", "支持吗", "行不行", "是否可以",
)

# 评论区需求聚类定义（用于首页情报摘要与一键点击筛选）
DEMAND_CLUSTERS: list[dict[str, Any]] = [
    {
        "id": "daily_open",
        "label": "AI日报 / 开源地址",
        "keywords": ("日报", "开源", "github", "地址", "地止", "工作台", "三连", "一键三"),
        "recommendedShort": "钩",
        "recommendedKey": "dm_guide",
        "strategy": "统一用「钩」爽快引导站内私信领资料，再由 AI 分身发完资料反问 1 句现状",
    },
    {
        "id": "checklist",
        "label": "功能清单 / 工具模板",
        "keywords": ("功能清单", "功能列表", "清单", "列表", "模板", "脚本", "安装包", "资料"),
        "recommendedShort": "钩",
        "recommendedKey": "dm_guide",
        "strategy": "高意向口令回应人群，适合用「钩」批量承接进私信建第一波信任",
    },
    {
        "id": "cta_pack",
        "label": "爆款拆解 / 提示词 / 诊断",
        "keywords": ("爆款拆解", "提示词", "prompt", "诊断", "截图"),
        "recommendedShort": "钩",
        "recommendedKey": "dm_guide",
        "strategy": "对方法论有直接需求，引导私信领取后顺手问对方当前账号/产品阶段",
    },
    {
        "id": "consult_price",
        "label": "问咨询 / 交付 / 定价 / 求指导",
        "keywords": ("咨询", "交付", "定价", "收费", "多少钱", "价格", "指导", "指点", "陪跑", "1v1", "找你", "合作"),
        "recommendedShort": "干",
        "recommendedKey": "bio_guide",
        "strategy": "最高成交意图！优先用「干」先亮明 1 句交付标准建权威，再请对方私信发现状",
    },
    {
        "id": "monetize_pain",
        "label": "产品定位 / 变现与流量卡点",
        "keywords": ("没有赚钱", "没赚到", "变现", "不懂流量", "后端产品", "迷茫", "自嗨", "卡点", "本地部署", "挣扎", "焦虑"),
        "recommendedShort": "问",
        "recommendedKey": "direct_answer",
        "strategy": "高客单潜客池！严禁硬推销，用「问」共情戳破卡点并反问方向，聊热转 1v1",
    },
    {
        "id": "account_alert",
        "label": "账号头像 / 昵称异常提醒",
        "keywords": ("头像", "被封", "禁言", "id"),
        "recommendedShort": "干",
        "recommendedKey": "bio_guide",
        "strategy": "信任漏水预警：先去抖音 App 恢复头像和昵称，再轻松回复安抚老粉",
    },
    {
        "id": "tech_question",
        "label": "实操 / 封号 / 逻辑提问",
        "keywords": ("封号", "怎么", "如何", "请问", "区别", "国债", "录制", "逻辑", "?", "？"),
        "recommendedShort": "问",
        "recommendedKey": "direct_answer",
        "strategy": "认真回 1-2 句展示专业深度，既拉高算法互动权重又沉淀专业信任",
    },
]

# 站外导流高危词（评论区严禁出现，防限流/封号）
_UNSAFE_PATTERNS: list[tuple[str, str]] = [
    (r"(微信|微信号|v信|vx|加v|加微|wechat|绿泡泡)", "包含微信/站外联系方式引流词，评论区易触发限流或违规"),
    (r"(https?://|www\.|\.com\b|\.cn\b|\.io\b)", "包含外部网址链接，抖音评论区禁止直接贴外链"),
    (r"(qq群|加qq|加群|拉群|二维码|扫码加|公众号|小红书找|b站找)", "包含跨平台或拉群导流词，建议改为引导抖音站内私信"),
    (r"(1[3-9]\d{9})", "疑似包含手机号，存在隐私与违规引流风险"),
]


def check_reply_compliance(text: str) -> dict[str, Any]:
    """检测评论回复草稿是否包含站外引流高危词。"""
    s = (text or "").strip()
    warnings: list[str] = []
    for pat, msg in _UNSAFE_PATTERNS:
        if re.search(pat, s, flags=re.IGNORECASE):
            warnings.append(msg)
    return {"safe": len(warnings) == 0, "warnings": warnings}


def classify_comment(text: str) -> dict[str, Any]:
    """将一条真实评论分类为 high_intent（高意向潜客）/ question（痛点提问）/ general（普通互动）。"""
    raw = (text or "").strip()
    low = raw.lower()
    if any(k in low for k in _CONSULT_KEYWORDS):
        return {"intent": "high_intent", "tag": "问价格/咨询", "score": 95, "templateKey": "bio_guide"}
    if any(k in low for k in _COOP_KEYWORDS):
        return {"intent": "high_intent", "tag": "求合作/对接", "score": 92, "templateKey": "bio_guide"}
    if any(k in low for k in _LIST_KEYWORDS):
        return {"intent": "high_intent", "tag": "求清单/教程", "score": 88, "templateKey": "dm_guide"}
    if len(raw) >= 6 and (any(k in low for k in _PAIN_KEYWORDS) or any(k in low for k in _QUESTION_HINTS)):
        return {"intent": "question", "tag": "痛点提问", "score": 68, "templateKey": "direct_answer"}
    return {"intent": "general", "tag": "泛互动", "score": 20, "templateKey": "direct_answer"}


def build_compliant_draft(tag: str, template_key: str = "dm_guide") -> str:
    tpl = REPLY_TEMPLATES.get(template_key) or REPLY_TEMPLATES["dm_guide"]
    if tag in ("问价格/咨询", "求合作/对接"):
        return tpl["text_consult"]
    if tag == "求清单/教程":
        return tpl["text_list"]
    if tag == "痛点提问":
        return tpl.get("text_pain") or tpl["text_default"]
    return tpl["text_default"]


def match_comment_clusters(text: str) -> list[str]:
    low = (text or "").lower()
    hits: list[str] = []
    for cl in DEMAND_CLUSTERS:
        if any(k in low for k in cl["keywords"]):
            hits.append(cl["id"])
    return hits


def reclassify_leads(conn: sqlite3.Connection, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """用升级后的分类规则与话术重新归类所有已扫评论（不覆盖已回复或已手动修改的文案）。"""
    rows = conn.execute("SELECT work_id, comment_id, text, status, intent, intent_tag, draft_reply FROM comment_leads WHERE platform='douyin'").fetchall()
    now_iso = db.now_iso()
    updated = 0
    newly_surfaced = 0
    old_default_markers = ("马上发你", "我马上回你", "主页简介里啦", "把整理好的内容发你", "好问题！", "下期专门拆一讲")
    for r in rows:
        cls = classify_comment(str(r["text"] or ""))
        old_intent = str(r["intent"] or "")
        if old_intent == "general" and cls["intent"] in ("high_intent", "question"):
            newly_surfaced += 1
        cur_draft = str(r["draft_reply"] or "")
        is_pending = str(r["status"] or "") == "pending"
        looks_auto = (not cur_draft) or any(m in cur_draft for m in old_default_markers)
        if is_pending and looks_auto:
            new_draft = build_compliant_draft(cls["tag"], cls["templateKey"])
            conn.execute(
                """UPDATE comment_leads
                   SET intent=?, intent_tag=?, intent_score=?, template_key=?, draft_reply=?, updated_at=?
                   WHERE platform='douyin' AND work_id=? AND comment_id=?""",
                (cls["intent"], cls["tag"], int(cls["score"]), cls["templateKey"], new_draft, now_iso, r["work_id"], r["comment_id"]),
            )
        else:
            conn.execute(
                """UPDATE comment_leads
                   SET intent=?, intent_tag=?, intent_score=?, updated_at=?
                   WHERE platform='douyin' AND work_id=? AND comment_id=?""",
                (cls["intent"], cls["tag"], int(cls["score"]), now_iso, r["work_id"], r["comment_id"]),
            )
        updated += 1
    conn.commit()
    return {"ok": True, "reclassified": updated, "newlySurfaced": newly_surfaced, "overview": build_ops_overview(conn, cfg)}


def build_comment_intelligence(leads_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """对全部已扫评论做统计抽象：意图分布、高频需求聚类、可执行洞察。"""
    total = len(leads_rows)
    if total == 0:
        return {"total": 0, "clusters": [], "categoryBreakdown": [], "insights": []}

    cluster_counts: dict[str, int] = {cl["id"]: 0 for cl in DEMAND_CLUSTERS}
    cluster_samples: dict[str, str] = {}
    tag_counts: dict[str, int] = {}

    for r in leads_rows:
        txt = str(r.get("text") or "").strip()
        tag = str(r.get("intent_tag") or "泛互动")
        tag_counts[tag] = tag_counts.get(tag, 0) + 1
        for cid in match_comment_clusters(txt):
            cluster_counts[cid] += 1
            if cid not in cluster_samples and txt:
                cluster_samples[cid] = txt[:42]

    clusters_out: list[dict[str, Any]] = []
    for cl in DEMAND_CLUSTERS:
        cnt = cluster_counts[cl["id"]]
        if cnt <= 0:
            continue
        clusters_out.append({
            "id": cl["id"],
            "label": cl["label"],
            "count": cnt,
            "sharePct": round((cnt / total) * 100, 1),
            "recommendedShort": cl["recommendedShort"],
            "recommendedKey": cl["recommendedKey"],
            "strategy": cl["strategy"],
            "sample": cluster_samples.get(cl["id"], ""),
        })
    clusters_out.sort(key=lambda x: x["count"], reverse=True)

    cat_meta = [
        ("问价格/咨询", "干", "先亮交付标准，再引私信"),
        ("求合作/对接", "干", "确认需求背景，私信深聊"),
        ("求清单/教程", "钩", "爽快给私信口令，AI分身接力"),
        ("痛点提问", "问", "共情戳破卡点，反问升温"),
        ("泛互动", "问", "轻量互动拉权，不硬推销"),
    ]
    breakdown: list[dict[str, Any]] = []
    for tag, short_ch, strat in cat_meta:
        cnt = tag_counts.get(tag, 0)
        if cnt <= 0 and tag == "求合作/对接":
            continue
        breakdown.append({
            "tag": tag,
            "count": cnt,
            "sharePct": round((cnt / total) * 100, 1),
            "recommendedShort": short_ch,
            "strategy": strat,
        })

    insights: list[str] = []
    if clusters_out:
        top = clusters_out[0]
        insights.append(f"最集中需求是「{top['label']}」（{top['count']} 条，占 {top['sharePct']}%）——{top['strategy']}。")
    pain_cnt = cluster_counts.get("monetize_pain", 0)
    consult_cnt = cluster_counts.get("consult_price", 0)
    if consult_cnt + pain_cnt > 0:
        insights.append(f"发现 {consult_cnt} 条直接咨询/指导意向 + {pain_cnt} 条产品与变现卡点吐槽，是客单价最高的核心转化池，优先用「干 / 问」逐条深聊。")
    acc_cnt = cluster_counts.get("account_alert", 0)
    if acc_cnt >= 2:
        insights.append(f"⚠️ 有 {acc_cnt} 条评论提到头像/ID 异常，建议先在抖音 App 恢复头像与昵称，避免拉低私信信任率。")

    return {
        "total": total,
        "clusters": clusters_out,
        "categoryBreakdown": breakdown,
        "insights": insights,
    }


def batch_reply_leads(
    conn: sqlite3.Connection,
    *,
    items: list[dict[str, Any]],
    confirmed: bool = False,
    delay_s: float = 0.6,
) -> dict[str, Any]:
    """在用户二次确认（confirmed=True）后，串行限速批量回复合规评论（跳过已回复和含违规词条目）。"""
    if not confirmed:
        raise ValueError("安全拦截：批量回复必须经用户二次确认（confirmed=True）才能执行")
    if not items:
        return {"ok": True, "sent": 0, "skipped": 0, "failed": 0, "results": [], "overview": build_ops_overview(conn)}

    sent = 0
    skipped = 0
    failed = 0
    results: list[dict[str, Any]] = []

    for idx, it in enumerate(items[:40]):
        wid = str(it.get("workId") or "").strip()
        cid = str(it.get("commentId") or "").strip()
        txt = str(it.get("text") or "").strip()
        tkey = str(it.get("templateKey") or "dm_guide").strip()
        if not wid or not cid or not txt:
            skipped += 1
            results.append({"workId": wid, "commentId": cid, "status": "skipped", "reason": "缺少必要字段"})
            continue
        row = conn.execute(
            "SELECT status, replied_at FROM comment_leads WHERE platform='douyin' AND work_id=? AND comment_id=?",
            (wid, cid),
        ).fetchone()
        if row and (row["replied_at"] or row["status"] in ("replied", "converted")):
            skipped += 1
            results.append({"workId": wid, "commentId": cid, "status": "skipped", "reason": "已回复过，自动跳过"})
            continue
        comp = check_reply_compliance(txt)
        if not comp["safe"]:
            skipped += 1
            results.append({"workId": wid, "commentId": cid, "status": "skipped", "reason": "；".join(comp["warnings"])})
            continue
        try:
            reply_to_lead(conn, work_id=wid, comment_id=cid, text=txt, template_key=tkey, confirmed=True)
            sent += 1
            results.append({"workId": wid, "commentId": cid, "status": "sent"})
        except Exception as exc:
            failed += 1
            results.append({"workId": wid, "commentId": cid, "status": "failed", "reason": str(exc)[:120]})
        if delay_s > 0 and idx < len(items) - 1:
            time.sleep(delay_s)

    return {
        "ok": True,
        "sent": sent,
        "skipped": skipped,
        "failed": failed,
        "results": results,
        "overview": build_ops_overview(conn),
    }


def sync_douyin_comments(
    conn: sqlite3.Connection,
    cfg: dict[str, Any] | None = None,
    *,
    limit_works: int = 8,
    page_size: int = 30,
) -> dict[str, Any]:
    """从抖音官方 CLI 拉取近期作品的真实评论，分类高意向潜客与痛点提问，并同步到首页收件箱。"""
    ad = platform_cli.get_adapter("douyin")
    if ad and not ad.supports("comments"):
        return {
            "ok": False,
            "retired": True,
            "synced": 0,
            "highIntentNew": 0,
            "error": "抖音官方 CLI（v1.0.11）已下线评论拉取接口；已有评论情报与话术库完整保留，请点「打开抖音评论管理」在专用 Chrome 查看最新评论",
        }
    if not ad or not ad.status().get("ready"):
        return {"ok": False, "synced": 0, "highIntentNew": 0, "error": "抖音官方 CLI 尚未扫码授权就绪，请先在「系统」页连接"}

    # 先确保有最新作品列表（若本地还没采过作品，顺手从 CLI 拉一次）
    work_rows = conn.execute(
        "SELECT work_id, title FROM platform_works WHERE platform='douyin' ORDER BY published_ts DESC, collected_at DESC LIMIT ?",
        (max(1, min(20, int(limit_works))),),
    ).fetchall()
    if not work_rows:
        cli_works = ad.collect_works(count=max(5, int(limit_works))) or []
        if cli_works:
            from . import metrics
            norm = []
            for item in cli_works:
                pub_raw = item.get("published_at") or ""
                pub_ts = int(item.get("published_ts") or (int(pub_raw) if str(pub_raw).isdigit() else 0))
                pub_day = datetime.fromtimestamp(pub_ts, timezone.utc).strftime("%Y-%m-%d") if pub_ts else str(pub_raw)[:10]
                norm.append({**item, "platform": "douyin", "published_at": pub_day, "published_ts": pub_ts})
            metrics.upsert_works(conn, norm)
            work_rows = conn.execute(
                "SELECT work_id, title FROM platform_works WHERE platform='douyin' ORDER BY published_ts DESC, collected_at DESC LIMIT ?",
                (max(1, min(20, int(limit_works))),),
            ).fetchall()

    now_iso = db.now_iso()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    synced = 0
    high_intent_new = 0
    errors: list[str] = []

    for wr in work_rows:
        wid = str(wr["work_id"])
        wtitle = str(wr["title"] or wid)
        if not wid.isdigit():
            continue
        res = ad.list_comments(wid, page_size=page_size)
        if not res.get("ok"):
            errors.append(f"{wtitle[:18]}: {res.get('error') or '拉取失败'}")
            continue
        for cm in res.get("comments") or []:
            cid = str(cm["comment_id"])
            text = str(cm["text"])
            cls = classify_comment(text)
            draft = build_compliant_draft(cls["tag"], cls["templateKey"])
            existed = conn.execute(
                "SELECT status, draft_reply, template_key FROM comment_leads WHERE platform='douyin' AND work_id=? AND comment_id=?",
                (wid, cid),
            ).fetchone()
            if existed:
                conn.execute(
                    """UPDATE comment_leads
                       SET work_title=?, author_name=?, text=?, digg_count=?, reply_count=?,
                           comment_ts=?, intent=?, intent_tag=?, intent_score=?, collected_at=?, updated_at=?
                       WHERE platform='douyin' AND work_id=? AND comment_id=?""",
                    (
                        wtitle, cm["nickname"], text, int(cm["digg_count"]), int(cm["reply_count"]),
                        int(cm["create_time"]), cls["intent"], cls["tag"], int(cls["score"]),
                        now_iso, now_iso, wid, cid,
                    ),
                )
            else:
                conn.execute(
                    """INSERT INTO comment_leads(
                         platform, work_id, comment_id, work_title, author_name, text,
                         digg_count, reply_count, comment_ts, intent, intent_tag, intent_score,
                         status, draft_reply, template_key, collected_at, updated_at
                       ) VALUES ('douyin',?,?,?,?,?,?,?,?,?,?,?,'pending',?,?,?,?)""",
                    (
                        wid, cid, wtitle, cm["nickname"], text,
                        int(cm["digg_count"]), int(cm["reply_count"]), int(cm["create_time"]),
                        cls["intent"], cls["tag"], int(cls["score"]),
                        draft, cls["templateKey"], now_iso, now_iso,
                    ),
                )
                if cls["intent"] == "high_intent":
                    high_intent_new += 1
            synced += 1

    conn.execute("INSERT OR REPLACE INTO kv(k, v) VALUES ('ops_last_comment_sync', ?)", (now_str,))
    # 若发现新高意向潜客，推送一条聚合提醒到首页收件箱（去重）
    if high_intent_new > 0:
        dedup = f"ops_high_intent:{now_str[:13]}"
        conn.execute(
            """INSERT INTO inbox_items(dedup_key, kind, severity, title, body, route, payload_json, status, created_at, updated_at)
               VALUES (?, 'ops_lead', 'high', ?, ?, '#ops', ?, 'unread', ?, ?)
               ON CONFLICT(dedup_key) DO UPDATE SET title=excluded.title, body=excluded.body, updated_at=excluded.updated_at""",
            (
                dedup,
                f"抖音评论区发现 {high_intent_new} 位新高意向潜客",
                "已为你生成合规站内私信引导草稿，前往「运营 → 评论雷达」一键确认回复并记入客户。",
                json.dumps({"highIntentNew": high_intent_new, "synced": synced}, ensure_ascii=False),
                now_iso,
                now_iso,
            ),
        )
    db.log_event(conn, "运营", "抖音", "评论商机扫描", f"扫描 {len(work_rows)} 条作品 · {synced} 条评论 · 新增 {high_intent_new} 高意向")
    conn.commit()
    return {
        "ok": True,
        "worksScanned": len(work_rows),
        "synced": synced,
        "highIntentNew": high_intent_new,
        "errors": errors,
        "lastSyncAt": now_str,
        "overview": build_ops_overview(conn, cfg),
    }


def reply_to_lead(
    conn: sqlite3.Connection,
    *,
    work_id: str,
    comment_id: str,
    text: str,
    template_key: str = "custom",
    confirmed: bool = False,
) -> dict[str, Any]:
    """在用户确认后通过抖音官方 CLI 发送合规评论回复，并记录话术归因。"""
    if not confirmed:
        raise ValueError("安全拦截：请确认回复内容（confirmed=True）后再发送")
    clean = (text or "").strip()
    if not clean:
        raise ValueError("回复内容不能为空")
    comp = check_reply_compliance(clean)
    if not comp["safe"]:
        raise ValueError(f"合规拦截：{'；'.join(comp['warnings'])}")

    ad = platform_cli.get_adapter("douyin")
    if not ad:
        raise RuntimeError("未找到抖音官方 CLI 适配器")
    res = ad.reply_comment(work_id, comment_id, clean, confirmed=True)
    if not res.get("ok"):
        raise RuntimeError(res.get("error") or "发送评论回复失败")

    now_iso = db.now_iso()
    conn.execute(
        """UPDATE comment_leads
           SET status=CASE WHEN status='converted' THEN 'converted' ELSE 'replied' END,
               draft_reply=?, template_key=?, replied_text=?, replied_at=?, updated_at=?
           WHERE platform='douyin' AND work_id=? AND comment_id=?""",
        (clean, template_key or "custom", clean, now_iso, now_iso, str(work_id), str(comment_id)),
    )
    db.log_event(conn, "运营", "抖音", "合规回复评论", f"模板 {template_key} · {clean[:28]}")
    conn.commit()
    return {"ok": True, "reply": res, "overview": build_ops_overview(conn)}


def mark_lead_replied(
    conn: sqlite3.Connection,
    *,
    work_id: str,
    comment_id: str,
    text: str,
    template_key: str = "custom",
) -> dict[str, Any]:
    """在创作者中心手动粘贴回复后，合规校验并登记为已回复，确保 L3 回复率与话术复盘统计准确。"""
    clean = (text or "").strip()
    if not clean:
        raise ValueError("回复内容不能为空")
    comp = check_reply_compliance(clean)
    if not comp["safe"]:
        raise ValueError(f"合规拦截：{'；'.join(comp['warnings'])}")
    now_iso = db.now_iso()
    conn.execute(
        """UPDATE comment_leads
           SET status=CASE WHEN status='converted' THEN 'converted' ELSE 'replied' END,
               draft_reply=?, template_key=?, replied_text=?, replied_at=?, updated_at=?
           WHERE platform='douyin' AND work_id=? AND comment_id=?""",
        (clean, template_key or "custom", clean, now_iso, now_iso, str(work_id), str(comment_id)),
    )
    db.log_event(conn, "运营", "抖音", "登记手动回复", f"模板 {template_key} · {clean[:28]}")
    conn.commit()
    return {"ok": True, "overview": build_ops_overview(conn)}


def convert_lead_to_client(
    conn: sqlite3.Connection,
    *,
    work_id: str,
    comment_id: str,
    niche: str = "抖音潜客",
    amount: int = 0,
    next_step: str = "已引导私信，跟进需求与方案",
) -> dict[str, Any]:
    """一键将评论区高意向潜客转入咨询客户 CRM，并自动绑定来源作品与回复话术归因。"""
    row = conn.execute(
        "SELECT * FROM comment_leads WHERE platform='douyin' AND work_id=? AND comment_id=?",
        (str(work_id), str(comment_id)),
    ).fetchone()
    if not row:
        raise KeyError("未找到对应评论线索")
    if row["client_id"]:
        ex = conn.execute("SELECT * FROM clients WHERE id=?", (row["client_id"],)).fetchone()
        if ex:
            return {"ok": True, "alreadyExists": True, "client": dict(ex), "overview": build_ops_overview(conn)}

    now_iso = db.now_iso()
    wtitle = str(row["work_title"] or work_id)[:24]
    tpl_label = (REPLY_TEMPLATES.get(row["template_key"]) or {}).get("label") or row["template_key"] or "手动"
    source = f"抖音评论 · {wtitle}"
    note = f"意图：{row['intent_tag']}｜原评：{str(row['text'])[:80]}｜话术：{tpl_label}"
    cur = conn.execute(
        "INSERT INTO clients(name, niche, stage, amount, source, next_step, note, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (str(row["author_name"] or "抖音用户"), niche, "新线索", int(amount), source, next_step, note, now_iso),
    )
    cid = int(cur.lastrowid)
    conn.execute(
        "UPDATE comment_leads SET status='converted', client_id=?, updated_at=? WHERE platform='douyin' AND work_id=? AND comment_id=?",
        (cid, now_iso, str(work_id), str(comment_id)),
    )
    db.log_event(conn, "运营", "抖音", "评论线索入库客户", f"{row['author_name']} ← {wtitle}")
    conn.commit()
    client_obj = {
        "id": cid,
        "name": str(row["author_name"] or "抖音用户"),
        "niche": niche,
        "stage": "新线索",
        "amount": int(amount),
        "source": source,
        "next": next_step,
        "note": note,
    }
    return {"ok": True, "client": client_obj, "overview": build_ops_overview(conn)}


def convert_lead_to_topic(conn: sqlite3.Connection, *, work_id: str, comment_id: str) -> dict[str, Any]:
    """一键将评论区真实痛点提问转为下一期选题池条目。"""
    row = conn.execute(
        "SELECT * FROM comment_leads WHERE platform='douyin' AND work_id=? AND comment_id=?",
        (str(work_id), str(comment_id)),
    ).fetchone()
    if not row:
        raise KeyError("未找到对应评论")
    if row["topic_id"]:
        return {"ok": True, "alreadyExists": True, "topicId": int(row["topic_id"]), "overview": build_ops_overview(conn)}

    now_iso = db.now_iso()
    q_txt = str(row["text"]).strip()
    title = q_txt[:36] + ("…" if len(q_txt) > 36 else "")
    source_ref = f"抖音评论痛点 · {str(row['work_title'] or work_id)[:24]}（@{row['author_name']}）"
    body = f"来自真实观众提问（@{row['author_name']}）：\n> {q_txt}\n\n来源作品：{row['work_title']}\n"
    cur = conn.execute(
        "INSERT INTO topics(title, stage, score, source_ref, body, created_at, updated_at) VALUES (?,'写',16,?,?,?,?)",
        (title, source_ref, body, now_iso, now_iso),
    )
    tid = int(cur.lastrowid)
    conn.execute(
        "UPDATE comment_leads SET topic_id=?, updated_at=? WHERE platform='douyin' AND work_id=? AND comment_id=?",
        (tid, now_iso, str(work_id), str(comment_id)),
    )
    db.log_event(conn, "运营", "抖音", "评论痛点转选题", title)
    conn.commit()
    return {"ok": True, "topicId": tid, "title": title, "overview": build_ops_overview(conn)}


def build_ops_overview(conn: sqlite3.Connection, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    """聚合运营闭环全景：4 步真实漏斗 + 单条作品转化效率榜 + 话术 A/B 复盘 + 评论商机列表。"""
    works = [
        dict(r)
        for r in conn.execute(
            "SELECT work_id, title, url, published_at, published_ts, views, likes, comments, favorites, shares FROM platform_works WHERE platform='douyin' ORDER BY published_ts DESC, collected_at DESC"
        ).fetchall()
    ]
    leads_rows = [
        dict(r)
        for r in conn.execute(
            """SELECT * FROM comment_leads WHERE platform='douyin'
               ORDER BY
                 CASE status WHEN 'pending' THEN 0 WHEN 'replied' THEN 1 WHEN 'converted' THEN 2 ELSE 3 END,
                 intent_score DESC, digg_count DESC, comment_ts DESC"""
        ).fetchall()
    ]
    clients_rows = [dict(r) for r in conn.execute("SELECT * FROM clients ORDER BY id DESC").fetchall()]
    last_sync_row = conn.execute("SELECT v FROM kv WHERE k='ops_last_comment_sync'").fetchone()
    last_sync = str(last_sync_row["v"]) if last_sync_row else ""

    # 聚合每个作品的评论意向与转化
    by_work: dict[str, dict[str, Any]] = {}
    for w in works:
        by_work[str(w["work_id"])] = {
            "workId": str(w["work_id"]),
            "title": str(w["title"]),
            "url": str(w["url"] or ""),
            "publishedAt": str(w["published_at"] or ""),
            "views": int(w["views"] or 0),
            "likes": int(w["likes"] or 0),
            "commentsTotal": int(w["comments"] or 0),
            "scannedComments": 0,
            "highIntent": 0,
            "questions": 0,
            "replied": 0,
            "converted": 0,
        }

    tpl_agg: dict[str, dict[str, Any]] = {}
    leads_out: list[dict[str, Any]] = []
    high_intent_total = 0
    high_intent_pending = 0
    high_intent_replied = 0
    questions_total = 0
    converted_from_comments = 0

    for r in leads_rows:
        wid = str(r["work_id"])
        if wid not in by_work:
            by_work[wid] = {
                "workId": wid,
                "title": str(r["work_title"] or wid),
                "url": f"https://www.douyin.com/video/{wid}" if wid.isdigit() else "",
                "publishedAt": "",
                "views": 0,
                "likes": 0,
                "commentsTotal": 0,
                "scannedComments": 0,
                "highIntent": 0,
                "questions": 0,
                "replied": 0,
                "converted": 0,
            }
        bw = by_work[wid]
        bw["scannedComments"] += 1
        if r["intent"] == "high_intent":
            high_intent_total += 1
            bw["highIntent"] += 1
            if r["status"] == "pending":
                high_intent_pending += 1
            if r["status"] in ("replied", "converted") or r["replied_at"]:
                high_intent_replied += 1
        elif r["intent"] == "question":
            questions_total += 1
            bw["questions"] += 1

        if r["replied_at"] or r["status"] in ("replied", "converted"):
            bw["replied"] += 1
            tkey = str(r["template_key"] or "custom")
            ta = tpl_agg.setdefault(
                tkey,
                {
                    "key": tkey,
                    "label": (REPLY_TEMPLATES.get(tkey) or {}).get("label") or "自定义回复",
                    "sent": 0,
                    "converted": 0,
                },
            )
            ta["sent"] += 1
            if r["client_id"] or r["status"] == "converted":
                ta["converted"] += 1

        if r["client_id"] or r["status"] == "converted":
            converted_from_comments += 1
            bw["converted"] += 1

        comp = check_reply_compliance(str(r["draft_reply"] or ""))
        leads_out.append({
            "workId": wid,
            "commentId": str(r["comment_id"]),
            "workTitle": str(r["work_title"] or bw["title"]),
            "authorName": str(r["author_name"] or "抖音用户"),
            "text": str(r["text"]),
            "diggCount": int(r["digg_count"] or 0),
            "replyCount": int(r["reply_count"] or 0),
            "commentTs": int(r["comment_ts"] or 0),
            "intent": str(r["intent"]),
            "intentTag": str(r["intent_tag"]),
            "intentScore": int(r["intent_score"] or 0),
            "status": str(r["status"]),
            "draftReply": str(r["draft_reply"] or ""),
            "templateKey": str(r["template_key"] or "dm_guide"),
            "repliedText": str(r["replied_text"] or ""),
            "repliedAt": str(r["replied_at"] or ""),
            "clientId": r["client_id"],
            "topicId": r["topic_id"],
            "clusterIds": match_comment_clusters(str(r["text"])),
            "compliance": comp,
        })

    # 单条作品转化效率榜（按高意向数、千播意向率排序，突出“少播高转 > 高播零转”）
    work_efficiency: list[dict[str, Any]] = []
    for bw in by_work.values():
        views = bw["views"]
        hi = bw["highIntent"]
        sc = bw["scannedComments"]
        conv = bw["converted"]
        intent_per_1k = round((hi / views) * 1000, 2) if views > 0 else None
        intent_share = round((hi / sc) * 100, 1) if sc > 0 else 0.0
        if conv > 0 or hi >= 3 or (intent_per_1k is not None and intent_per_1k >= 1.0):
            verdict, verdict_label, verdict_cls = "keep", "高转化 · 保留复制", "good"
        elif views >= 3000 and sc >= 5 and hi == 0:
            verdict, verdict_label, verdict_cls = "revisit", "高播低转 · 复盘钩子", "warn"
        elif hi > 0:
            verdict, verdict_label, verdict_cls = "promising", "有意向 · 继续承接", "accent"
        else:
            verdict, verdict_label, verdict_cls = "watch", "待扫描/观察", ""
        work_efficiency.append({
            **bw,
            "intentPer1k": intent_per_1k,
            "intentShare": intent_share,
            "verdict": verdict,
            "verdictLabel": verdict_label,
            "verdictCls": verdict_cls,
        })
    work_efficiency.sort(key=lambda x: (x["converted"], x["highIntent"], x["intentPer1k"] or 0.0, x["scannedComments"], x["views"]), reverse=True)

    # 话术模板复盘
    template_stats = []
    for t in tpl_agg.values():
        rate = round((t["converted"] / t["sent"]) * 100, 1) if t["sent"] > 0 else 0.0
        template_stats.append({
            **t,
            "convRate": rate,
            "verdict": "保留" if (t["converted"] > 0 and rate >= 15.0) else ("观察中" if t["sent"] < 5 else "建议优化"),
        })
    template_stats.sort(key=lambda x: (x["converted"], x["sent"]), reverse=True)

    total_views = sum(int(w["views"] or 0) for w in works)
    total_scanned = len(leads_rows)
    total_clients = len(clients_rows)
    won_clients = sum(1 for c in clients_rows if c.get("stage") == "已成交")
    won_amount = sum(int(c.get("amount") or 0) for c in clients_rows if c.get("stage") == "已成交")

    funnel = {
        "totalViews": total_views,
        "worksCount": len(works),
        "scannedComments": total_scanned,
        "highIntent": high_intent_total,
        "highIntentPending": high_intent_pending,
        "highIntentReplied": high_intent_replied,
        "questions": questions_total,
        "convertedFromComments": converted_from_comments,
        "totalClients": total_clients,
        "wonClients": won_clients,
        "wonAmount": won_amount,
        "intentPer1kViews": round((high_intent_total / total_views) * 1000, 2) if total_views > 0 else None,
        "intentSharePct": round((high_intent_total / total_scanned) * 100, 1) if total_scanned > 0 else 0.0,
        "replyRatePct": round((high_intent_replied / high_intent_total) * 100, 1) if high_intent_total > 0 else 0.0,
        "leadToClientPct": round((converted_from_comments / high_intent_total) * 100, 1) if high_intent_total > 0 else 0.0,
    }

    ad = platform_cli.get_adapter("douyin")
    return {
        "funnel": funnel,
        "intelligence": build_comment_intelligence(leads_rows),
        "workEfficiency": work_efficiency[:15],
        "templateStats": template_stats,
        "leads": leads_out[:160],
        "templates": list(REPLY_TEMPLATES.values()),
        "recommendedAvatarPersonaV2": RECOMMENDED_AVATAR_PERSONA_V2,
        "commentApiAvailable": bool(ad and ad.supports("comments")),
        "creatorCommentUrl": DOUYIN_CREATOR_COMMENT_URL,
        "lastSyncAt": last_sync,
    }

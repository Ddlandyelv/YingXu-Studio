"""映序工坊 统一官方平台 CLI 适配器层（CLI 优先 → Chrome CDP 自动回退）。

架构原则：
1. 凡是开放了官方 CLI 的平台（首批：抖音 `douyin-open-cli`），只需实现 `PlatformCLIAdapter` 并注册进 `ADAPTERS`，
   即可在全链路（登录体检 / 粉丝采数 / 作品拉取 / 发布前方案预检 / 明确授权后的官方投稿）自动优先走官方通道。
2. 若本机未安装该平台官方 CLI、或尚未完成扫码授权、或 `platformTransportMode == "cdp_only"`，
   系统自动平滑回退到 映序工坊 原生 Chrome CDP，零配置中断。
3. 严守人机安全红线：
   - `prepare_publish_plan` 仅做文件/授权校验与本地 `--dry-run` 预演，绝不上传或发布；
   - `commit_publish` 必须显式传入 `confirmed=True`（由人类看过最终文件/标题/封面/可见范围后拍板）才会加 `--yes` 执行。
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from .win_tools import child_env, command_argv, find_tool

_STATUS_LOCK = threading.Lock()
_STATUS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_VERSION_CACHE: dict[str, str] = {}
_STATUS_TTL_S = 60.0


def invalidate_status_cache(platform: str | None = None) -> None:
    with _STATUS_LOCK:
        if platform is None:
            _STATUS_CACHE.clear()
        else:
            _STATUS_CACHE.pop(platform, None)


def _find_cli_binary(cli_name: str) -> str:
    return find_tool(cli_name)


def _parse_json_output(raw: str) -> dict[str, Any]:
    txt = (raw or "").strip()
    if not txt:
        return {}
    try:
        obj = json.loads(txt)
        return obj if isinstance(obj, dict) else {"data": obj}
    except json.JSONDecodeError:
        # 兼容前置警告行 + 尾随 JSON
        idx = txt.find("{")
        if idx >= 0:
            try:
                obj = json.loads(txt[idx:])
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                pass
    return {"raw": txt}


class PlatformCLIAdapter:
    """所有官方平台 CLI 适配器的统一协议基类。未来小红书/B站/YouTube 等开放官方 CLI 时直接继承并注册。"""

    platform: str = ""
    cli_name: str = ""
    display_name: str = ""
    install_doc_url: str = ""
    capabilities: dict[str, bool] = {}

    def supports(self, capability: str) -> bool:
        return bool(self.capabilities.get((capability or "").strip().lower(), False))

    def find_binary(self) -> str:
        return _find_cli_binary(self.cli_name)

    def run_cmd(self, args: list[str], *, timeout_s: float = 30.0) -> tuple[int, dict[str, Any], str]:
        binary = self.find_binary()
        if not binary:
            raise FileNotFoundError(f"未安装官方 CLI：{self.cli_name}")
        env = child_env()
        env.setdefault("METRICS_LOG_LEVEL", "none")
        proc = subprocess.run(
            command_argv([binary, *args]),
            encoding="utf-8", errors="replace",
            capture_output=True,
            text=True,
            timeout=timeout_s,
            env=env,
        )
        parsed = _parse_json_output(proc.stdout)
        err = (proc.stderr or "").strip()
        return proc.returncode, parsed, err

    def status(self) -> dict[str, Any]:
        raise NotImplementedError

    def login_begin(self) -> dict[str, Any]:
        raise NotImplementedError

    def login_complete(self) -> dict[str, Any]:
        raise NotImplementedError

    def prepare_publish_plan(
        self,
        *,
        title: str,
        desc: str,
        tags: list[str],
        video_path: str,
        cover_path: str = "",
        private_status: int = 0,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def commit_publish(
        self,
        *,
        title: str,
        desc: str,
        tags: list[str],
        video_path: str,
        cover_path: str = "",
        private_status: int = 0,
        confirmed: bool = False,
        existing_video_id: str = "",
        existing_image_id: str = "",
    ) -> dict[str, Any]:
        raise NotImplementedError

    def collect_followers(self) -> dict[str, Any] | None:
        return None

    def collect_works(self, *, count: int = 20) -> list[dict[str, Any]] | None:
        return None


class DouyinOpenCLIAdapter(PlatformCLIAdapter):
    """抖音开放平台官方 CLI（`douyin-open-cli`）适配器。"""

    platform = "douyin"
    cli_name = "douyin-open-cli"
    display_name = "抖音官方 CLI"
    install_doc_url = "https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md"
    # 对应 douyin-open-cli v1.0.11 官方能力矩阵：
    # 仍在线：works(video list)、video_text(video text/parse)、favorites(user favorites)、avatar(分身与自建代码)
    # 已下线（服务端 err_no=28001056）：publish(投稿)、followers(粉丝数/资料)、comments(评论读写) → 自动回退 Chrome CDP
    capabilities: dict[str, bool] = {
        "works": True,
        "video_text": True,
        "favorites": True,
        "avatar": True,
        "publish": False,
        "followers": False,
        "comments": False,
    }

    def _version(self, binary: str) -> str:
        with _STATUS_LOCK:
            if binary in _VERSION_CACHE:
                return _VERSION_CACHE[binary]
        try:
            proc = subprocess.run(command_argv([binary, "--version"]), capture_output=True, text=True,
                                  env=child_env(), encoding="utf-8", errors="replace", timeout=8.0)
            v = (proc.stdout or proc.stderr or "").strip().splitlines()[0] if (proc.stdout or proc.stderr) else ""
        except Exception:
            v = ""
        if v:
            with _STATUS_LOCK:
                _VERSION_CACHE[binary] = v
        return v

    def status(self, *, use_cache: bool = True) -> dict[str, Any]:
        binary = self.find_binary()
        if not binary:
            return {
                "platform": self.platform,
                "cliName": self.cli_name,
                "displayName": self.display_name,
                "installed": False,
                "binary": "",
                "version": "",
                "loggedIn": False,
                "ready": False,
                "openId": "",
                "reason": "cli_not_installed",
                "hint": f"未安装 {self.cli_name}，自动使用 Chrome CDP 回退方案",
                "installDocUrl": self.install_doc_url,
            }
        now_m = time.monotonic()
        if use_cache:
            with _STATUS_LOCK:
                hit = _STATUS_CACHE.get(self.platform)
                if hit and (now_m - hit[0]) < _STATUS_TTL_S:
                    return dict(hit[1])
        ver = self._version(binary)
        try:
            code, payload, err = self.run_cmd(["auth", "status"], timeout_s=15.0)
        except Exception as exc:
            res = {
                "platform": self.platform,
                "cliName": self.cli_name,
                "displayName": self.display_name,
                "installed": True,
                "binary": binary,
                "version": ver,
                "loggedIn": False,
                "ready": False,
                "openId": "",
                "reason": f"status_error: {exc}",
                "hint": "检查抖音官方 CLI 登录态失败，自动回退 Chrome CDP",
                "installDocUrl": self.install_doc_url,
            }
            return dict(res)

        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        logged_in = bool(data.get("logged_in"))
        cred_status = str(data.get("credential_status") or ("valid" if logged_in else "unknown"))
        open_id = str(data.get("open_id") or "")
        missing_scopes = data.get("missing_scopes") if isinstance(data.get("missing_scopes"), list) else []
        # v1.0.11 已下线 video.create，只校验仍在线的核心作品读取 scope（token 过期会由 CLI 自动续期）
        core_needed = {"user.video.list.info"}
        missing_core = [s for s in missing_scopes if s in core_needed]
        ready = bool(logged_in and not missing_core)

        if ready:
            hint = "抖音官方 CLI 已授权就绪（作品列表/口播文本与 AI 分身走官方通道；投稿/粉丝/评论自动回退 Chrome CDP）"
        elif logged_in and missing_core:
            hint = f"抖音官方 CLI 缺少必要权限（{', '.join(missing_core)}），请重新扫码或使用 Chrome CDP 回退"
        else:
            reason_code = str(data.get("reauthorization_reason") or cred_status or err or "not_logged_in")
            hint = f"已安装 {self.cli_name}（{ver or 'ready'}），尚未扫码授权（{reason_code}），当前自动回退 Chrome CDP"

        res = {
            "platform": self.platform,
            "cliName": self.cli_name,
            "displayName": self.display_name,
            "installed": True,
            "binary": binary,
            "version": ver,
            "loggedIn": logged_in,
            "ready": ready,
            "openId": open_id,
            "credentialStatus": cred_status,
            "missingScopes": missing_scopes,
            "capabilities": dict(self.capabilities),
            "exitCode": code,
            "reason": "" if ready else str(data.get("reauthorization_reason") or cred_status or "not_logged_in"),
            "hint": hint,
            "installDocUrl": self.install_doc_url,
        }
        with _STATUS_LOCK:
            _STATUS_CACHE[self.platform] = (time.monotonic(), res)
        return dict(res)

    def login_begin(self) -> dict[str, Any]:
        code, payload, err = self.run_cmd(["auth", "login", "--begin"], timeout_s=25.0)
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        qr_path = str(data.get("qr_image_path") or "")
        ver_url = str(data.get("verification_url") or "")
        already = bool(data.get("logged_in") and not qr_path)
        return {
            "ok": code == 0 or bool(qr_path) or already,
            "platform": self.platform,
            "alreadyLoggedIn": already,
            "qrImagePath": qr_path,
            "verificationUrl": ver_url,
            "expiresAt": str(data.get("expires_at") or ""),
            "retryAfterSeconds": int(data.get("retry_after_seconds") or 3),
            "error": err if (code != 0 and not qr_path and not already) else "",
        }

    def login_complete(self) -> dict[str, Any]:
        code, payload, err = self.run_cmd(["auth", "login", "--complete"], timeout_s=20.0)
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        st_str = str(data.get("status") or "").lower()
        logged_in = bool(data.get("logged_in") or st_str in ("authorized", "success", "completed"))
        pending = bool(not logged_in and st_str == "pending")
        if logged_in:
            invalidate_status_cache(self.platform)
        return {
            "ok": logged_in or pending,
            "platform": self.platform,
            "loggedIn": logged_in,
            "pending": pending,
            "openId": str(data.get("open_id") or ""),
            "retryAfterSeconds": int(data.get("retry_after_seconds") or 3),
            "error": err if (not logged_in and not pending) else "",
        }

    @staticmethod
    def _compose_douyin_text(title: str, desc: str, tags: list[str]) -> str:
        clean_title = (title or "").strip()
        clean_desc = (desc or "").strip()
        tag_line = " ".join(f"#{t.lstrip('#').strip()}" for t in (tags or []) if str(t).strip())
        base = clean_title if (not clean_desc or clean_desc == clean_title) else f"{clean_title}\n{clean_desc}"
        if tag_line and "#" not in base:
            return f"{base} {tag_line}".strip()
        return base.strip()

    def prepare_publish_plan(
        self,
        *,
        title: str,
        desc: str,
        tags: list[str],
        video_path: str,
        cover_path: str = "",
        private_status: int = 0,
    ) -> dict[str, Any]:
        """准备官方 CLI 投稿方案：严格核验文件、授权与文案，不做任何远端上传或发布。"""
        st = self.status()
        vp = Path(video_path).expanduser() if video_path else None
        has_video = bool(vp and vp.is_file() and vp.stat().st_size > 0)
        cp = Path(cover_path).expanduser() if cover_path else None
        has_cover = bool(cp and cp.is_file() and cp.stat().st_size > 0)
        final_text = self._compose_douyin_text(title, desc, tags)
        vis_map = {0: "公开可见", 1: "仅自己可见", 2: "好友可见"}

        dry_run_ok = False
        if st["ready"] and has_video and final_text:
            try:
                code, _, _ = self.run_cmd(
                    ["video", "publish", "--file", str(vp), "--title", final_text[:300], "--dry-run"],
                    timeout_s=15.0,
                )
                dry_run_ok = code == 0
            except Exception:
                dry_run_ok = False

        issues: list[str] = []
        if not st["ready"]:
            issues.append(st["hint"])
        if not has_video:
            issues.append("缺少有效的本地视频文件（.mp4 / .mov）")
        if not final_text:
            issues.append("标题/文案不能为空")

        return {
            "ok": bool(st["ready"] and has_video and final_text),
            "transport": "official_cli",
            "platform": self.platform,
            "cliName": self.cli_name,
            "dryRunOk": dry_run_ok,
            "issues": issues,
            "plan": {
                "accountOpenId": st.get("openId") or "",
                "videoPath": str(vp) if vp else "",
                "videoName": vp.name if vp else "",
                "videoSizeMb": round(vp.stat().st_size / (1024 * 1024), 1) if has_video and vp else 0.0,
                "coverPath": str(cp) if (has_cover and cp) else "",
                "coverName": cp.name if (has_cover and cp) else "",
                "title": title,
                "text": final_text,
                "tags": tags,
                "privateStatus": int(private_status),
                "visibilityLabel": vis_map.get(int(private_status), "公开可见"),
            },
        }

    def commit_publish(
        self,
        *,
        title: str,
        desc: str,
        tags: list[str],
        video_path: str,
        cover_path: str = "",
        private_status: int = 0,
        confirmed: bool = False,
        existing_video_id: str = "",
        existing_image_id: str = "",
    ) -> dict[str, Any]:
        """仅在用户明确确认（confirmed=True）后执行：官方上传视频 → 官方上传封面 → 官方投稿。"""
        if not confirmed:
            raise ValueError("安全拦截：必须由用户明确确认最终方案（confirmed=True）才能通过抖音官方 CLI 上传并投稿")

        vp = Path(video_path).expanduser() if video_path else None
        if not existing_video_id and (not vp or not vp.is_file()):
            raise ValueError(f"找不到本地视频文件：{video_path}")
        final_text = self._compose_douyin_text(title, desc, tags)
        if not final_text:
            raise ValueError("投稿标题/文案不能为空")

        # 1. 上传视频（若已有中断保留的 video_id 则直接复用，避免重复上传）
        video_id = (existing_video_id or "").strip()
        if not video_id:
            code_v, res_v, err_v = self.run_cmd(["video", "upload", "--file", str(vp), "--yes"], timeout_s=300.0)
            data_v = res_v.get("data") if isinstance(res_v.get("data"), dict) else {}
            vid_obj = data_v.get("video") if isinstance(data_v.get("video"), dict) else data_v
            video_id = str(vid_obj.get("video_id") or data_v.get("video_id") or "").strip()
            if code_v != 0 or not video_id:
                raise RuntimeError(f"抖音官方 CLI 视频上传失败：{err_v or res_v.get('error') or res_v}")

        # 2. 上传自定义封面（可选，拿到 image_id 传给 custom_cover_image_url）
        image_id = (existing_image_id or "").strip()
        cp = Path(cover_path).expanduser() if cover_path else None
        if not image_id and cp and cp.is_file() and cp.stat().st_size > 0:
            code_i, res_i, err_i = self.run_cmd(["video", "upload-image", "--file", str(cp), "--yes"], timeout_s=90.0)
            data_i = res_i.get("data") if isinstance(res_i.get("data"), dict) else {}
            img_obj = data_i.get("image") if isinstance(data_i.get("image"), dict) else data_i
            image_id = str(img_obj.get("image_id") or data_i.get("image_id") or "").strip()
            if code_i != 0 or not image_id:
                return {
                    "ok": False,
                    "transport": "official_cli",
                    "stage": "cover_upload_failed",
                    "videoId": video_id,
                    "imageId": "",
                    "error": f"封面上传失败（已保留 video_id 供续传，不重复传视频）：{err_i or res_i}",
                }

        # 3. 正式提交投稿（通过临时无 BOM UTF-8 JSON 文件传 --data @FILE）
        body: dict[str, Any] = {
            "video_id": video_id,
            "text": final_text,
            "private_status": int(private_status),
        }
        if image_id:
            body["custom_cover_image_url"] = image_id

        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json", delete=False) as tf:
            json.dump(body, tf, ensure_ascii=False)
            tmp_json = tf.name
        try:
            code_p, res_p, err_p = self.run_cmd(["video", "publish", "--data", f"@{tmp_json}", "--yes"], timeout_s=120.0)
        finally:
            try:
                Path(tmp_json).unlink(missing_ok=True)
            except OSError:
                pass

        data_p = res_p.get("data") if isinstance(res_p.get("data"), dict) else {}
        item_id = str(data_p.get("item_id") or data_p.get("video_id") or "").strip()
        share_url = str(data_p.get("share_url") or (f"https://www.douyin.com/video/{item_id}" if item_id.isdigit() else ""))
        ok_pub = bool(code_p == 0 and res_p.get("ok") is not False and (item_id or data_p))

        return {
            "ok": ok_pub,
            "transport": "official_cli",
            "platform": self.platform,
            "videoId": video_id,
            "imageId": image_id,
            "itemId": item_id,
            "shareUrl": share_url,
            "privateStatus": int(private_status),
            "error": "" if ok_pub else f"投稿提交失败（已保留 video_id/image_id）：{err_p or res_p.get('error') or res_p}",
        }

    def collect_followers(self) -> dict[str, Any] | None:
        if not self.supports("followers"):
            return None
        if not self.status().get("ready"):
            return None
        try:
            code, payload, _ = self.run_cmd(["user", "follower-count"], timeout_s=20.0)
        except Exception:
            return None
        if code != 0 or payload.get("ok") is False:
            return None
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        val = data.get("follower_count")
        if val is None and isinstance(data.get("data"), dict):
            val = data["data"].get("follower_count")
        # 严格校验：0 有效，但绝不把 None/字符串/错误当 0
        if not isinstance(val, int) or isinstance(val, bool) or val < 0:
            return None
        return {"total": val, "source": "official_cli", "note": "抖音官方 CLI 实测粉丝数"}

    def collect_works(self, *, count: int = 20) -> list[dict[str, Any]] | None:
        if not self.status().get("ready"):
            return None
        try:
            code, payload, _ = self.run_cmd(["video", "list", "--count", str(max(1, min(30, int(count))))], timeout_s=25.0)
        except Exception:
            return None
        if code != 0 or payload.get("ok") is False:
            return None
        out: list[dict[str, Any]] = []
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        inner = data.get("data") if isinstance(data.get("data"), dict) else data
        raw_list = (
            inner.get("AwemeList")
            or inner.get("Items")
            or inner.get("list")
            or inner.get("videos")
            or inner.get("VideoList")
            or inner.get("aweme_list")
            or data.get("list")
            or data.get("videos")
            or []
        )
        if not isinstance(raw_list, list):
            return None

        for it in raw_list:
            if not isinstance(it, dict):
                continue
            info = it.get("ItemInfo") if isinstance(it.get("ItemInfo"), dict) else it
            base = info.get("BaseInfo") if isinstance(info.get("BaseInfo"), dict) else info
            stats = (
                info.get("StatisticsInfo")
                if isinstance(info.get("StatisticsInfo"), dict)
                else (info.get("statistics") if isinstance(info.get("statistics"), dict) else info)
            )
            share = info.get("ShareInfo") if isinstance(info.get("ShareInfo"), dict) else {}

            wid = str(
                base.get("Id")
                or it.get("item_id")
                or it.get("video_id")
                or it.get("aweme_id")
                or it.get("VideoId")
                or ""
            ).strip()
            title = str(
                base.get("ItemTitle")
                or base.get("Desc")
                or it.get("title")
                or it.get("desc")
                or it.get("Title")
                or ""
            ).strip()
            if not wid and not title:
                continue

            pub_raw = base.get("CreateTime") or it.get("create_time") or it.get("published_at") or it.get("CreateTime") or ""
            pub_ts = int(pub_raw) if str(pub_raw).isdigit() else 0
            views = int(stats.get("PlayCount") or stats.get("play_count") or stats.get("views") or 0)
            likes = int(stats.get("DiggCountI64") or stats.get("DiggCount") or stats.get("digg_count") or stats.get("likes") or 0)
            comments = int(stats.get("CommentCountI64") or stats.get("CommentCount") or stats.get("comment_count") or stats.get("comments") or 0)
            favorites = int(stats.get("CollectCount") or stats.get("collect_count") or stats.get("favorites") or 0)
            shares = int(stats.get("ShareCountI64") or stats.get("ShareCount") or stats.get("share_count") or stats.get("shares") or 0)
            share_url = str(share.get("Url") or it.get("share_url") or (f"https://www.douyin.com/video/{wid}" if wid.isdigit() else ""))

            out.append({
                "work_id": wid or title[:32],
                "title": title or wid,
                "published_at": str(pub_raw),
                "published_ts": pub_ts,
                "views": views,
                "likes": likes,
                "comments": comments,
                "favorites": favorites,
                "shares": shares,
                "url": share_url,
                "source": "official_cli",
                "raw": {"cli_source": "douyin-open-cli", "cli_has_views": views > 0},
            })
        return out

    def user_profile(self) -> dict[str, Any]:
        """只读获取当前授权抖音账号昵称、粉丝数与作品数（v1.0.11 已下线该接口时直接短路避免无效耗时）。"""
        if not self.supports("followers"):
            return {"ok": False, "nickname": "", "followers": 0, "awemeCount": 0, "retired": True}
        if not self.status().get("ready"):
            return {"ok": False, "nickname": "", "followers": 0, "awemeCount": 0}
        try:
            code, payload, _ = self.run_cmd(["user", "profile"], timeout_s=15.0)
        except Exception:
            return {"ok": False, "nickname": "", "followers": 0, "awemeCount": 0}
        if code != 0 or payload.get("ok") is False:
            return {"ok": False, "nickname": "", "followers": 0, "awemeCount": 0}
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        inner = data.get("data") if isinstance(data.get("data"), dict) else data
        ui = inner.get("UserInfo") if isinstance(inner.get("UserInfo"), dict) else inner
        return {
            "ok": True,
            "nickname": str(ui.get("Nickname") or ui.get("nickname") or ""),
            "followers": int(ui.get("FollowerCount") or ui.get("follower_count") or 0),
            "awemeCount": int(ui.get("AwemeCount") or ui.get("aweme_count") or 0),
        }

    @staticmethod
    def _extract_comments_result(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], int, int, bool]:
        """兼容 douyin-open-cli comment list 的多层嵌套响应。"""
        def _find(obj: Any) -> dict[str, Any] | None:
            if isinstance(obj, dict):
                if isinstance(obj.get("comments"), list):
                    return obj
                for v in obj.values():
                    hit = _find(v)
                    if hit is not None:
                        return hit
            elif isinstance(obj, list):
                for it in obj:
                    hit = _find(it)
                    if hit is not None:
                        return hit
            return None

        node = _find(payload) or {}
        raw_comments = node.get("comments") if isinstance(node.get("comments"), list) else []
        total = int(node.get("total") or len(raw_comments))
        cursor = int(node.get("cursor") or 0)
        has_more = bool(node.get("has_more"))
        return raw_comments, total, cursor, has_more

    def list_comments(self, video_id: str, *, page_size: int = 30, cursor: int = 0) -> dict[str, Any]:
        """拉取指定作品的真实评论列表。"""
        if not self.supports("comments"):
            return {
                "ok": False,
                "retired": True,
                "comments": [],
                "total": 0,
                "error": "抖音官方 CLI（v1.0.11）已下线评论拉取接口，现有评论情报与话术库仍可正常使用；请直接打开抖音创作者中心查看最新评论",
            }
        if not self.status().get("ready"):
            return {"ok": False, "comments": [], "total": 0, "error": "抖音官方 CLI 未就绪"}
        args = ["comment", "list", "--video-id", str(video_id), "--page-size", str(max(1, min(50, int(page_size))))]
        if cursor > 0:
            args.extend(["--cursor", str(int(cursor))])
        try:
            code, payload, err = self.run_cmd(args, timeout_s=20.0)
        except Exception as exc:
            return {"ok": False, "comments": [], "total": 0, "error": str(exc)}
        if code != 0 or payload.get("ok") is False:
            return {"ok": False, "comments": [], "total": 0, "error": err or str(payload.get("error") or "拉取评论失败")}
        raw_comments, total, next_cursor, has_more = self._extract_comments_result(payload)
        items: list[dict[str, Any]] = []
        for cm in raw_comments:
            if not isinstance(cm, dict):
                continue
            cid = str(cm.get("cid") or cm.get("comment_id") or "").strip()
            text = str(cm.get("text") or "").strip()
            if not cid or not text:
                continue
            user_obj = cm.get("user") if isinstance(cm.get("user"), dict) else {}
            items.append({
                "comment_id": cid,
                "video_id": str(video_id),
                "nickname": str(cm.get("nickname") or user_obj.get("nickname") or "抖音用户"),
                "text": text,
                "digg_count": int(cm.get("digg_count") or 0),
                "reply_count": int(cm.get("reply_comment_total") or cm.get("reply_count") or 0),
                "create_time": int(cm.get("create_time") or 0),
            })
        return {"ok": True, "comments": items, "total": total, "cursor": next_cursor, "hasMore": has_more}

    def reply_comment(self, video_id: str, comment_id: str, text: str, *, confirmed: bool = False) -> dict[str, Any]:
        """在用户明确确认（confirmed=True）后回复指定评论。"""
        if not confirmed:
            raise ValueError("安全拦截：必须由用户明确确认回复正文（confirmed=True）后才能调用官方 CLI 发送评论")
        clean_text = (text or "").strip()
        if not clean_text:
            raise ValueError("回复内容不能为空")
        if not self.supports("comments"):
            return {
                "ok": False,
                "retired": True,
                "videoId": str(video_id),
                "commentId": str(comment_id),
                "text": clean_text,
                "error": "抖音官方 CLI（v1.0.11）已下线评论回复接口，请在评论雷达点「复制回复」前往抖音创作者中心粘贴并标记已回",
            }
        if not self.status().get("ready"):
            raise RuntimeError("抖音官方 CLI 尚未授权就绪，请先扫码登录")
        code, payload, err = self.run_cmd(
            ["comment", "reply", "--video-id", str(video_id), "--comment-id", str(comment_id), "--text", clean_text, "--yes"],
            timeout_s=25.0,
        )
        ok = bool(code == 0 and payload.get("ok") is not False)
        return {
            "ok": ok,
            "videoId": str(video_id),
            "commentId": str(comment_id),
            "text": clean_text,
            "error": "" if ok else (err or str(payload.get("error") or payload.get("data") or "发送评论失败")),
        }

    def avatar_status(self, *, fallback_nickname: str = "") -> dict[str, Any]:
        """只读查询当前账号的 AI 分身状态、已开通场景、运行方式与音色状态。"""
        st = self.status()
        if not st.get("ready"):
            return {
                "ok": False,
                "ready": False,
                "exists": False,
                "nickname": "",
                "scenes": [],
                "profile": "",
                "hasVoice": False,
                "hasCustomCode": False,
                "hint": st.get("hint") or "抖音官方 CLI 尚未授权就绪",
            }
        prof = self.user_profile() if self.supports("followers") else {}
        nickname = (prof.get("nickname") or "").strip() or (fallback_nickname or "").strip() or "抖音已授权账号"

        def _safe(args: list[str]) -> tuple[int, dict[str, Any]]:
            try:
                c, p, _ = self.run_cmd(args, timeout_s=15.0)
                return c, p
            except Exception:
                return 1, {}

        c_biz, p_biz = _safe(["avatar", "biz", "list"])
        biz_data = (p_biz.get("data") or {}).get("data") if isinstance((p_biz.get("data") or {}).get("data"), dict) else (p_biz.get("data") or {})
        biz_ids = biz_data.get("BizIdList") if isinstance(biz_data.get("BizIdList"), list) else []
        ext_ids = biz_data.get("ExternalBizIdList") if isinstance(biz_data.get("ExternalBizIdList"), list) else []

        c_prof, p_prof = _safe(["avatar", "profile", "get"])
        prof_data = (p_prof.get("data") or {}).get("data") if isinstance((p_prof.get("data") or {}).get("data"), dict) else (p_prof.get("data") or {})
        online_profile = str(prof_data.get("OnlineProfile") or "") if (c_prof == 0 and p_prof.get("ok") is not False) else ""
        online_key = str(prof_data.get("OnlineConfigKey") or "") if (c_prof == 0 and p_prof.get("ok") is not False) else ""

        c_voice, p_voice = _safe(["avatar", "voice", "query"])
        voice_data = (p_voice.get("data") or {}).get("data") if isinstance((p_voice.get("data") or {}).get("data"), dict) else (p_voice.get("data") or {})
        has_voice = bool(c_voice == 0 and voice_data.get("has_avatar_voice") and int(voice_data.get("generate_status") or 0) == 2)

        c_hc, p_hc = _safe(["high-code-avatar", "get"])
        hc_data = (p_hc.get("data") or {}).get("data") if isinstance((p_hc.get("data") or {}).get("data"), dict) else (p_hc.get("data") or {})
        has_custom_code = bool(c_hc == 0 and hc_data.get("Exists"))

        exists = bool(biz_ids or online_key or online_profile)
        scene_meta = [
            ("format", "AI 聊天", "粉丝在抖音分身聊天窗口主动对话时自动响应（v1.0.11 支持主动推消息）"),
            ("im_doppe_single_chat", "私信（被动承接）", "粉丝主动发单聊私信时 24h 自动承接，绝不主动群发私信"),
            ("comment", "作品评论区", "评论区有人 @ 你的账号时，由 AI 分身端内自动回复"),
        ]
        scenes = []
        for bid, label, desc in scene_meta:
            active = bid in biz_ids
            mode = "custom" if (active and bid in ext_ids) else ("official" if active else "off")
            mode_label = "自己写代码定制" if mode == "custom" else ("官方托管" if mode == "official" else "未开通")
            scenes.append({
                "id": bid,
                "label": label,
                "desc": desc,
                "active": active,
                "mode": mode,
                "modeLabel": mode_label,
            })

        return {
            "ok": True,
            "ready": True,
            "exists": exists,
            "nickname": nickname,
            "scenes": scenes,
            "activeCount": sum(1 for s in scenes if s["active"]),
            "profile": online_profile,
            "hasVoice": has_voice,
            "hasCustomCode": has_custom_code,
            "hint": "AI 分身已就绪" if exists else "当前账号尚未创建 AI 分身",
        }

    def avatar_toggle_scene(self, biz_id: str, enable: bool, *, confirmed: bool = False) -> dict[str, Any]:
        """开通或关闭单个 AI 分身场景（仅允许 format / im_doppe_single_chat / comment）。"""
        if not confirmed:
            raise ValueError("安全拦截：切换 AI 分身场景需要用户明确确认（confirmed=True）")
        allowed = {"format", "im_doppe_single_chat", "comment"}
        if biz_id not in allowed:
            raise ValueError("仅支持管理 AI 聊天、私信、作品评论区三个场景（不支持群聊）")
        action = "activate" if enable else "close"
        code, payload, err = self.run_cmd(["avatar", "biz", action, "--biz-id", biz_id, "--yes"], timeout_s=20.0)
        ok = bool(code == 0 and payload.get("ok") is not False)
        return {
            "ok": ok,
            "scene": biz_id,
            "enabled": enable,
            "error": "" if ok else (err or str(payload.get("error") or "切换场景失败")),
        }

    def avatar_update_profile(self, profile: str, *, confirmed: bool = False) -> dict[str, Any]:
        """更新官方托管 AI 分身的在线人设文本。"""
        if not confirmed:
            raise ValueError("安全拦截：修改分身人设需要用户明确确认（confirmed=True）")
        clean = (profile or "").strip()
        if not clean:
            raise ValueError("分身人设内容不能为空")
        code, payload, err = self.run_cmd(["avatar", "profile", "update", "--profile", clean, "--yes"], timeout_s=20.0)
        ok = bool(code == 0 and payload.get("ok") is not False)
        return {
            "ok": ok,
            "profile": clean,
            "error": "" if ok else (err or str(payload.get("error") or "更新人设失败")),
        }


# ── 全局官方 CLI 适配器注册表 ──

ADAPTERS: dict[str, PlatformCLIAdapter] = {}


def register_adapter(adapter: PlatformCLIAdapter) -> None:
    ADAPTERS[adapter.platform] = adapter


def get_adapter(pid: str) -> PlatformCLIAdapter | None:
    return ADAPTERS.get((pid or "").strip().lower())


def list_adapters_status(cfg: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    mode = str((cfg or {}).get("platformTransportMode") or "cli_first").strip().lower()
    out: dict[str, dict[str, Any]] = {}
    for pid, ad in ADAPTERS.items():
        st = ad.status()
        out[pid] = {
            **st,
            "activeTransport": "official_cli" if (mode != "cdp_only" and st["ready"]) else "cdp",
            "mode": mode,
        }
    return out


def resolve_transport(
    pid: str,
    cfg: dict[str, Any] | None = None,
    *,
    capability: str | None = None,
) -> dict[str, Any]:
    """统一通道路由：有官方 CLI 且已授权且支持目标 capability → official_cli；否则自动回退 Chrome CDP。"""
    mode = str((cfg or {}).get("platformTransportMode") or "cli_first").strip().lower()
    ad = get_adapter(pid)
    if mode == "cdp_only":
        return {"platform": pid, "transport": "cdp", "mode": mode, "cliInstalled": bool(ad and ad.find_binary()), "reason": "已配置仅用 Chrome CDP"}
    if not ad:
        return {"platform": pid, "transport": "cdp", "mode": mode, "cliInstalled": False, "reason": "该平台暂无官方 CLI，使用 Chrome CDP"}
    cap = (capability or "").strip().lower()
    if cap and not ad.supports(cap):
        return {
            "platform": pid,
            "transport": "cdp",
            "mode": mode,
            "capability": cap,
            "cliInstalled": bool(ad.find_binary()),
            "cliName": ad.cli_name,
            "capabilities": dict(ad.capabilities),
            "reason": f"{ad.display_name} 未开放或已下线 {cap} 接口，自动回退 Chrome CDP",
        }
    st = ad.status()
    if st["ready"]:
        return {
            "platform": pid,
            "transport": "official_cli",
            "mode": mode,
            "capability": cap,
            "cliInstalled": True,
            "cliName": ad.cli_name,
            "openId": st.get("openId") or "",
            "capabilities": dict(ad.capabilities),
            "reason": st["hint"],
        }
    return {
        "platform": pid,
        "transport": "cdp",
        "mode": mode,
        "capability": cap,
        "cliInstalled": st["installed"],
        "cliName": ad.cli_name,
        "capabilities": dict(ad.capabilities),
        "reason": st["hint"],
    }


# 注册首批官方适配器：抖音
register_adapter(DouyinOpenCLIAdapter())

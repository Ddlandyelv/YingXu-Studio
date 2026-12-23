"""统一本地 AI 引擎：默认支持 Gemini CLI（支持 neon / 自定义模型）、Claude Code CLI、Codex CLI 及可选 OpenAI 兼容 API。"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import httpx

from . import config
from .win_tools import child_env, command_argv, find_tool


class AIError(RuntimeError):
    """给用户看的清晰中文报错。"""


def _which(name: str) -> str | None:
    return find_tool(name) or None


def detect_agents() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for key, binary, hint in (
        ("agy", "agy", "安装 Antigravity CLI（antigravity.google）并运行 agy 登录"),
        ("gemini", "gemini", "安装 Gemini CLI 或改用 Antigravity CLI / GEMINI_API_KEY"),
        ("claude", "claude", "安装 Claude Code 后在终端运行 claude 登录"),
        ("codex", "codex", "安装 Codex CLI 后在终端运行 codex login"),
    ):
        path = _which(binary)
        out[key] = {"installed": bool(path), "path": path or "", "hint": hint}
    has_gkey = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
    out["gemini-api"] = {
        "installed": has_gkey,
        "path": "ENV:GOOGLE_API_KEY" if os.environ.get("GOOGLE_API_KEY") else ("ENV:GEMINI_API_KEY" if has_gkey else ""),
        "hint": "设置环境变量 GEMINI_API_KEY 或 GOOGLE_API_KEY（无需单独登录 CLI）",
    }
    return out


def _env() -> dict[str, str]:
    return child_env()


def _run_cli(runner: Any, argv: list[str], **kwargs):
    try:
        return runner(command_argv(argv), encoding="utf-8", errors="replace", **kwargs)
    except (OSError, RuntimeError) as exc:
        if getattr(exc, "winerror", None) == 206:
            raise AIError("内容超过 Windows 命令行长度限制，请分段处理或切换至支持标准输入的 Codex 或 API。") from exc
        raise AIError(f"无法启动本地工具：{exc}") from exc


def build_agy_argv(prompt: str, *, model: str = "") -> list[str]:
    binary = _which("agy") or "agy"
    argv = [binary, "-p", prompt, "--output-format", "text"]
    m = (model or "").strip()
    if m and m.lower() != "neon":
        argv += ["--model", m]
    return argv


def build_gemini_argv(prompt: str, *, model: str = "") -> list[str]:
    binary = _which("gemini") or "gemini"
    argv = [binary]
    m = (model or "").strip()
    if m:
        argv += ["-m", m]
    argv += ["-p", prompt, "-o", "text"]
    return argv


def build_claude_argv(prompt: str, *, model: str = "") -> list[str]:
    binary = _which("claude") or "claude"
    argv = [binary, "-p", prompt, "--output-format", "text"]
    m = (model or "").strip()
    if m and not m.lower().startswith("gemini") and m.lower() != "neon":
        argv += ["--model", m]
    return argv


def build_codex_argv(out_file: str, *, model: str = "") -> list[str]:
    binary = _which("codex") or "codex"
    argv = [binary, "exec", "--ignore-user-config", "--skip-git-repo-check",
            "-c", 'sandbox_mode="read-only"', "-o", out_file]
    m = (model or "").strip()
    if m and not m.lower().startswith("gemini") and m.lower() != "neon":
        argv += ["-m", m]
    argv += ["--ephemeral", "-"]
    return argv


def _clean_cli_output(text: str) -> str:
    # 去掉 Gemini/Codex CLI 常见的状态杂音行
    lines = []
    for ln in (text or "").splitlines():
        s = ln.strip()
        if s.startswith(("Loaded cached credentials", "Hook registry", "Warning:", "[WARN]")):
            continue
        lines.append(ln)
    return "\n".join(lines).strip()


def run_prompt(
    prompt: str,
    *,
    system: str = "",
    cfg: dict[str, Any] | None = None,
    timeout: int = 120,
    runner: Any = subprocess.run,
) -> dict[str, Any]:
    """统一执行一次 AI 请求，返回 {"text", "backend", "model"}。"""
    cfg = cfg or config.load_config()
    backend = str(cfg.get("aiBackend") or "gemini").strip().lower()
    model = str(cfg.get("aiModel") or "").strip()
    full_prompt = f"<instructions>\n{system.strip()}\n</instructions>\n\n{prompt.strip()}" if system.strip() else prompt.strip()

    if backend == "api":
        return _run_api(full_prompt, cfg=cfg, timeout=timeout)

    if backend == "gemini-api":
        return _run_gemini_api(full_prompt, model=model, cfg=cfg, timeout=timeout)

    if backend == "agy":
        if not _which("agy") and runner is subprocess.run:
            if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
                return _run_gemini_api(full_prompt, model=model, cfg=cfg, timeout=timeout)
            raise AIError("本机未检测到 agy（Antigravity CLI），可前往 antigravity.google 安装，或直接改用 Gemini API（自动读取 GOOGLE_API_KEY / GEMINI_API_KEY）")
        argv = build_agy_argv(full_prompt, model=model)
        try:
            done = _run_cli(runner, argv, capture_output=True, text=True, timeout=timeout, env=_env(), check=False)
        except subprocess.TimeoutExpired as exc:
            raise AIError(f"Antigravity CLI (agy) 超时（>{timeout}s），请稍后重试") from exc
        if done.returncode != 0:
            detail = (done.stderr or done.stdout or "未知错误").strip()[-280:]
            raise AIError(f"Antigravity CLI (agy) 执行失败：{detail}")
        text = _clean_cli_output(done.stdout)
        if not text:
            raise AIError("Antigravity CLI (agy) 返回为空，请检查登录状态")
        return {"text": text, "backend": "agy", "model": model or "default"}

    if backend == "gemini":
        if not _which("gemini") and runner is subprocess.run:
            if _which("agy"):
                return run_prompt(prompt, system=system, cfg={**cfg, "aiBackend": "agy"}, timeout=timeout, runner=runner)
            if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
                return _run_gemini_api(full_prompt, model=model, cfg=cfg, timeout=timeout)
            raise AIError("本机未检测到 gemini / agy CLI，且未设置 GEMINI_API_KEY / GOOGLE_API_KEY")
        argv = build_gemini_argv(full_prompt, model=model)
        try:
            done = _run_cli(runner, argv, capture_output=True, text=True, timeout=timeout, env=_env(), check=False)
        except subprocess.TimeoutExpired as exc:
            raise AIError(f"Gemini CLI 超时（>{timeout}s），请稍后重试") from exc
        if done.returncode != 0 and model:
            # 如果指定的模型别名（如 neon）不被当前 CLI 版本识别，自动退回默认模型再试一次
            err_low = (done.stderr or "").lower()
            if any(k in err_low for k in ("model", "not found", "invalid", "404")):
                fallback_argv = build_gemini_argv(full_prompt, model="")
                done = _run_cli(runner, fallback_argv, capture_output=True, text=True, timeout=timeout, env=_env(), check=False)
                if done.returncode == 0:
                    model = "default (fallback)"
        if done.returncode != 0:
            # 个人版 gemini-cli Code Assist 停服时，自动无缝回退到 Antigravity CLI 或本机 GOOGLE_API_KEY / GEMINI_API_KEY
            if runner is subprocess.run:
                if _which("agy"):
                    return run_prompt(prompt, system=system, cfg={**cfg, "aiBackend": "agy"}, timeout=timeout, runner=runner)
                if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
                    return _run_gemini_api(full_prompt, model=model, cfg=cfg, timeout=timeout)
            detail = (done.stderr or done.stdout or "未知错误").strip()[-280:]
            raise AIError(f"Gemini CLI 执行失败：{detail}")
        text = _clean_cli_output(done.stdout)
        if not text:
            raise AIError("Gemini CLI 返回为空，请检查登录状态（终端运行 gemini 确认）")
        return {"text": text, "backend": "gemini", "model": model or "default"}

    if backend == "claude":
        if not _which("claude") and runner is subprocess.run:
            raise AIError("本机未检测到 claude CLI，请先安装并运行 claude 登录")
        argv = build_claude_argv(full_prompt, model=model)
        done = _run_cli(runner, argv, capture_output=True, text=True, timeout=timeout, env=_env(), check=False)
        if done.returncode != 0:
            raise AIError(f"Claude CLI 执行失败：{(done.stderr or done.stdout or '').strip()[-260:]}")
        text = (done.stdout or "").strip()
        if not text:
            raise AIError("Claude CLI 返回为空")
        return {"text": text, "backend": "claude", "model": model or "default"}

    if backend == "codex":
        if not _which("codex") and runner is subprocess.run:
            raise AIError("本机未检测到 codex CLI，请先安装并运行 codex login")
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as tmp:
            out_path = tmp.name
        try:
            argv = build_codex_argv(out_path, model=model)
            done = _run_cli(runner, argv, input=full_prompt, capture_output=True, text=True, timeout=timeout, env=_env(), check=False)
            if done.returncode != 0:
                raise AIError(f"Codex CLI 执行失败：{(done.stderr or done.stdout or '').strip()[-260:]}")
            text = Path(out_path).read_text(encoding="utf-8", errors="replace").strip() if Path(out_path).is_file() else ""
            if not text:
                text = (done.stdout or "").strip()
            if not text:
                raise AIError("Codex CLI 返回为空")
            return {"text": text, "backend": "codex", "model": model or "default"}
        finally:
            try:
                Path(out_path).unlink(missing_ok=True)
            except OSError:
                pass

    raise AIError(f"不支持的 AI 后端：{backend}")


def _post_json_with_retry(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    payload: dict[str, Any],
    timeout: int,
    label: str,
) -> httpx.Response:
    import time

    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            return httpx.post(
                url,
                params=params,
                headers=headers,
                json=payload,
                timeout=timeout,
            )
        except httpx.TransportError as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(0.8 * (attempt + 1))
                continue
            raise AIError(
                f"{label} 网络连接失败（{type(exc).__name__}: {str(exc)[:140]}）。请检查代理是否稳定后重试，或在「系统 → 全局 Agent」切换其他引擎。"
            ) from exc
    raise AIError(f"{label} 请求失败：{last_exc}")


def _run_gemini_api(prompt: str, *, model: str = "", cfg: dict[str, Any], timeout: int) -> dict[str, Any]:
    key = str(cfg.get("geminiApiKey") or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or cfg.get("apiKey") or "").strip()
    if not key:
        raise AIError("未找到 GEMINI_API_KEY 或 GOOGLE_API_KEY，请在环境变量中设置或改用 Antigravity CLI (agy)")
    m = (model or "").strip()
    if not m or m.lower() in ("neon", "default", "default (fallback)") or not m.lower().startswith("gemini"):
        m = "gemini-2.5-flash"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
    resp = _post_json_with_retry(
        url,
        params={"key": key},
        headers={"Content-Type": "application/json"},
        payload={"contents": [{"parts": [{"text": prompt}]}]},
        timeout=timeout,
        label="Gemini API",
    )
    if resp.status_code == 404 and m != "gemini-2.5-flash":
        m = "gemini-2.5-flash"
        resp = _post_json_with_retry(
            f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
            params={"key": key},
            headers={"Content-Type": "application/json"},
            payload={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=timeout,
            label="Gemini API",
        )
    if resp.status_code >= 400:
        raise AIError(f"Gemini API 返回 {resp.status_code}：{resp.text[:220]}")
    data = resp.json()
    parts = (((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
    text = "".join(str(p.get("text") or "") for p in parts).strip()
    if not text:
        raise AIError("Gemini API 返回为空")
    return {"text": text, "backend": "gemini-api", "model": m}


def _run_api(prompt: str, *, cfg: dict[str, Any], timeout: int) -> dict[str, Any]:
    base = str(cfg.get("apiBaseUrl") or "https://api.deepseek.com/v1").rstrip("/")
    is_local = any(h in base.lower() for h in ("127.0.0.1", "localhost", "0.0.0.0"))
    key = str(cfg.get("apiKey") or os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("OPENAI_API_KEY") or ("ollama" if is_local else "")).strip()
    if not key:
        raise AIError("选择了可选 API 模式但未填写 API Key（请在「系统 → 全局 Agent」填写 API Key，或切回本机 Gemini / Antigravity / Claude / Codex）")
    model = str(cfg.get("apiModel") or "deepseek-chat")
    resp = _post_json_with_retry(
        f"{base}/chat/completions",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        payload={"model": model, "messages": [{"role": "user", "content": prompt}]},
        timeout=timeout,
        label="可选 API",
    )
    if resp.status_code >= 400:
        raise AIError(f"API 返回 {resp.status_code}：{resp.text[:200]}")
    data = resp.json()
    text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
    if not text:
        raise AIError("API 返回为空")
    return {"text": text, "backend": "api", "model": model}


def extract_json_block(text: str) -> Any:
    """从 AI 返回文本中安全提取 JSON 对象或数组。"""
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    cand = m.group(1).strip() if m else text.strip()
    try:
        return json.loads(cand)
    except ValueError:
        for opener, closer in (("{", "}"), ("[", "]")):
            i, j = cand.find(opener), cand.rfind(closer)
            if i != -1 and j > i:
                try:
                    return json.loads(cand[i : j + 1])
                except ValueError:
                    pass
    return None


def run_cut_prompt(
    prompt: str,
    *,
    system: str = "",
    cfg: dict[str, Any] | None = None,
    timeout: int = 120,
    runner: Any = subprocess.run,
) -> dict[str, Any]:
    """按系统设置中的「独立剪辑 Agent」（cutAgentBackend / cutAgentModel / cutAgentCmd）执行剪辑规划或指令。"""
    cfg = cfg or config.load_config()
    cut_backend = str(cfg.get("cutAgentBackend") or "inherit").strip().lower()
    if not cut_backend or cut_backend == "inherit":
        return run_prompt(prompt, system=system, cfg=cfg, timeout=timeout, runner=runner)

    if cut_backend == "custom":
        cmd_tpl = str(cfg.get("cutAgentCmd") or "").strip()
        if not cmd_tpl:
            raise AIError("独立剪辑 Agent 选了「自定义命令」，但未填写 CLI 命令")
        if not cfg.get("cutAgentAllowExec"):
            raise AIError("尚未授权执行自定义剪辑命令，请先在系统设置中核对命令并授权。")
        done = runner(cmd_tpl, input=prompt, shell=True, encoding="utf-8", errors="replace", capture_output=True, text=True, timeout=timeout, env=_env(), check=False)
        if done.returncode != 0:
            raise AIError(f"自定义剪辑命令执行失败：{(done.stderr or done.stdout or '').strip()[-260:]}")
        return {"text": (done.stdout or "").strip(), "backend": "custom", "model": cmd_tpl.split()[0]}

    override = {
        **cfg,
        "aiBackend": cut_backend,
        "aiModel": str(cfg.get("cutAgentModel") or "").strip(),
    }
    return run_prompt(prompt, system=system, cfg=override, timeout=timeout, runner=runner)


def run_agent_execute(
    prompt: str,
    *,
    cwd: Path,
    cfg: dict[str, Any] | None = None,
    timeout: int = 360,
    runner: Any = subprocess.run,
) -> dict[str, Any]:
    """在用户显式授权（cutAgentAllowExec=True）下，以 workspace-write 权限在当前期次工程目录中执行真实剪辑/封面生成任务。"""
    cfg = cfg or config.load_config()
    if not cfg.get("cutAgentAllowExec"):
        raise AIError("尚未授权剪辑 Agent 执行本地文件操作。请在「系统 → 独立剪辑 Agent」或「引导设置」开启「允许剪辑 Agent 在工程目录内读写并执行脚本」。")

    cut_backend = str(cfg.get("cutAgentBackend") or "inherit").strip().lower()
    eff_backend = str(cfg.get("aiBackend") or "gemini").strip().lower() if cut_backend in ("", "inherit") else cut_backend
    model = str(cfg.get("cutAgentModel") or (cfg.get("aiModel") if cut_backend in ("", "inherit") else "") or "").strip()

    cwd = Path(cwd).expanduser().resolve()
    cwd.mkdir(parents=True, exist_ok=True)
    env = _env()

    if cut_backend == "custom":
        cmd_tpl = str(cfg.get("cutAgentCmd") or "").strip()
        if not cmd_tpl:
            raise AIError("独立剪辑 Agent 选了「自定义命令」，但未填写 CLI 命令")
        if os.name == "nt":
            env["YINGXU_CUT_DIR"] = str(cwd)
            env["YINGXU_WORKTABLE"] = str(cwd / "analysis" / "worktable.json")
            cmd = cmd_tpl
            for placeholder, key in (("{dir}", "YINGXU_CUT_DIR"), ("{worktable}", "YINGXU_WORKTABLE")):
                cmd = cmd.replace(f'"{placeholder}"', placeholder).replace(placeholder, f'"%{key}%"')
        else:
            cmd = cmd_tpl.replace("{dir}", str(cwd)).replace("{worktable}", str(cwd / "analysis" / "worktable.json"))
        done = runner(cmd, input=prompt, shell=True, encoding="utf-8", errors="replace", cwd=str(cwd), capture_output=True, text=True, timeout=timeout, env=env, check=False)
        if done.returncode != 0:
            raise AIError(f"自定义剪辑命令执行失败：{(done.stderr or done.stdout or '').strip()[-280:]}")
        return {"text": (done.stdout or "").strip(), "backend": "custom", "model": cmd.split()[0], "executed": True}

    if eff_backend in ("api", "gemini-api"):
        raise AIError(
            "纯 API 模式（Gemini API / 可选 API）只能生成文本方案，无法直接执行本机剪辑脚本。"
            "请在「系统 → 独立剪辑 Agent」指定本机 CLI（Claude Code / Codex / Gemini CLI / Antigravity）以开启真剪辑与自动做封面。"
        )

    if eff_backend == "claude":
        binary = _which("claude")
        if not binary and runner is subprocess.run:
            raise AIError("本机未检测到 claude CLI，请先安装并运行 claude 登录")
        argv = [
            binary or "claude",
            "-p", prompt,
            "--output-format", "text",
            "--allowedTools", "Bash,Read,Write,Edit",
        ]
        if model and not model.lower().startswith("gemini") and model.lower() != "neon":
            argv += ["--model", model]
        done = _run_cli(runner, argv, cwd=str(cwd), capture_output=True, text=True, timeout=timeout, env=env, check=False)
        if done.returncode != 0:
            raise AIError(f"Claude Code 剪辑执行失败：{(done.stderr or done.stdout or '').strip()[-280:]}")
        return {"text": (done.stdout or "").strip() or "Claude Code 执行完成", "backend": "claude", "model": model or "default", "executed": True}

    if eff_backend == "codex":
        binary = _which("codex")
        if not binary and runner is subprocess.run:
            raise AIError("本机未检测到 codex CLI，请先安装并运行 codex login")
        with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as tmp:
            out_path = tmp.name
        try:
            argv = [
                binary or "codex",
                "exec",
                "--skip-git-repo-check",
                "-s", "workspace-write",
                "-C", str(cwd),
                "-o", out_path,
            ]
            if model and not model.lower().startswith("gemini") and model.lower() != "neon":
                argv += ["-m", model]
            argv += ["--ephemeral", "-"]
            done = _run_cli(runner, argv, input=prompt, cwd=str(cwd), capture_output=True, text=True, timeout=timeout, env=env, check=False)
            if done.returncode != 0:
                raise AIError(f"Codex 剪辑执行失败：{(done.stderr or done.stdout or '').strip()[-280:]}")
            text = Path(out_path).read_text(encoding="utf-8", errors="replace").strip() if Path(out_path).is_file() else ""
            if not text:
                text = (done.stdout or "").strip() or "Codex 执行完成"
            return {"text": text, "backend": "codex", "model": model or "default", "executed": True}
        finally:
            try:
                Path(out_path).unlink(missing_ok=True)
            except OSError:
                pass

    if eff_backend == "gemini":
        binary = _which("gemini")
        if not binary and runner is subprocess.run:
            raise AIError("本机未检测到 gemini CLI，请先安装或将剪辑 Agent 切换为 Claude Code / Codex")
        argv = [binary or "gemini"]
        if model:
            argv += ["-m", model]
        argv += ["--yolo", "-p", prompt, "-o", "text"]
        done = _run_cli(runner, argv, cwd=str(cwd), capture_output=True, text=True, timeout=timeout, env=env, check=False)
        if done.returncode != 0:
            raise AIError(f"Gemini CLI 剪辑执行失败：{(done.stderr or done.stdout or '').strip()[-280:]}")
        return {"text": _clean_cli_output(done.stdout) or "Gemini CLI 执行完成", "backend": "gemini", "model": model or "default", "executed": True}

    if eff_backend == "agy":
        binary = _which("agy")
        if not binary and runner is subprocess.run:
            raise AIError("本机未检测到 agy CLI，请安装 Antigravity CLI 或改用 Claude Code / Codex")
        argv = build_agy_argv(prompt, model=model)
        done = _run_cli(runner, argv, cwd=str(cwd), capture_output=True, text=True, timeout=timeout, env=env, check=False)
        if done.returncode != 0:
            raise AIError(f"Antigravity CLI 剪辑执行失败：{(done.stderr or done.stdout or '').strip()[-280:]}")
        return {"text": _clean_cli_output(done.stdout) or "Antigravity CLI 执行完成", "backend": "agy", "model": model or "default", "executed": True}

    raise AIError(f"不支持的剪辑执行引擎：{eff_backend}")

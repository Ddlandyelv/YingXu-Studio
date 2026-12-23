"""映序工坊 内置封面工坊（零跳出 Canva/PS）：

支持三种模式直接输出标准 3 比例封面到工程目录 `final/上传/`：
1. `local`（1 秒极速本地出图）：用本机 ffmpeg 自动从成片抽清晰关键帧（或生成深色杂志底图），用 Pillow 叠加渐变及智能断行标题，一键输出：
   - 竖封面（抖音、视频号）.png（1080×1440）
   - 横封面（抖音、小红书）.png（1280×960）
   - 16比9封面（B站、YouTube）.png（1920×1080）
2. `studio`（棚拍级原版出图，迁自 content-studio 成熟流程）：
   - 自动用 macOS Vision (`face_quality.swift`) 在原片采样 12 帧选人脸质量最高、表情最生动的单帧（支持录屏画中画自动裁切小窗人像）；
   - 用 `word_breaks.swift` 中文智能分词断行（不劈词、数字与量词绑定）；
   - 调用本机 `codex exec` + `image_gen` 融合生成 3:4 竖版与 4:3 横版棚拍封面（自动发现本机风格参考图，如 `~/.yingxu-studio/cover-styles/`）；
   - 用本机 `ffmpeg` 从 4:3 横版无缝模糊垫边生成 16:9（1920×1080）封面。
3. `agent`（全能剪辑/视觉 Agent 精做模式）：本机有 `codex` 时自动优先走 `studio` 棚拍级流程；否则回退到配置的剪辑 Agent，最后兜底 `local`。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

from . import ai, config, cutter, db, projects, publisher

NATIVE_DIR = Path(__file__).parent / "native"
FACE_QUALITY_SWIFT = NATIVE_DIR / "face_quality.swift"
WORD_BREAKS_SWIFT = NATIVE_DIR / "word_breaks.swift"

COVER_SPECS = [
    ("cover_v", "竖封面（抖音、视频号）.png", 1080, 1440, 110, 8),
    ("cover_h", "横封面（抖音、小红书）.png", 1280, 960, 94, 10),
    ("cover_169", "16比9封面（B站、YouTube）.png", 1920, 1080, 120, 12),
]

NUMERAL = "0123456789一二三四五六七八九十百千两几半"
MEASURE = "个万千百亿块元岁年月天周小时分秒次条张位倍%"
NO_LINE_START = "了的着过吗呢吧啊么得地"


def _pick_font_file() -> str:
    fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for cand in (
        os.environ.get("YINGXU_COVER_FONT", ""),
        str(fonts / "msyhbd.ttc"),
        str(fonts / "msyh.ttc"),
        str(fonts / "simhei.ttf"),
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if Path(cand).is_file():
            return cand
    return ""


def _wrap_headline(title: str, width: int) -> str:
    t = (title or "映序工坊").strip()
    if len(t) <= width:
        return t
    lines = textwrap.wrap(t, width=width)
    return "\n".join(lines[:3])


def _title_units(text: str) -> float:
    total = 0.0
    for ch in text:
        if ch.isspace():
            total += 0.3
        elif ord(ch) < 0x2E80:
            total += 0.62
        else:
            total += 1.0
    return total


def _word_breaks(text: str) -> set[int]:
    latin = {i for m in re.finditer(r"[A-Za-z0-9%]+", text) for i in range(m.start() + 1, m.end())}
    every = set(range(1, len(text))) - latin
    if sys.platform != "darwin" or not shutil.which("swift") or not WORD_BREAKS_SWIFT.is_file():
        return every
    try:
        done = subprocess.run(["swift", str(WORD_BREAKS_SWIFT), text], capture_output=True, text=True, timeout=20, check=False)
        if done.returncode != 0:
            return every
        found: set[int] = set()
        for ln in (done.stdout or "").splitlines():
            parts = ln.split("\t")
            if len(parts) == 2:
                try:
                    found.update((int(parts[0]), int(parts[1])))
                except ValueError:
                    continue
        found = {i for i in found if 0 < i < len(text)} - latin
        return found or every
    except Exception:
        return every


def _glued(text: str, i: int) -> bool:
    left = text[:i].rstrip()
    right = text[i:].lstrip()
    if not left or not right:
        return False
    return (left[-1] in NUMERAL and right[0] in MEASURE) or right[0] in NO_LINE_START


def split_title_smart(title: str, *, per_line: float = 6.5) -> list[str]:
    """中文封面智能断行：先按标点分句，再按本机分词在词与词之间均衡断行，绝不拆数字+量词或孤立标点。"""
    text = (title or "映序工坊").strip()
    if not text:
        return ["映序工坊"]
    breaks = _word_breaks(text)
    lines: list[str] = []
    offset = 0
    for ph in [p for p in re.split(r"(?<=[，。！？、：；,!?:;])", text) if p]:
        ph_start, offset = offset, offset + len(ph)
        if not ph.strip():
            continue
        if lines and _title_units(lines[-1] + ph) <= per_line:
            lines[-1] += ph
        elif _title_units(ph) <= per_line * 1.38:
            lines.append(ph.strip())
        else:
            local_breaks = {b - ph_start for b in breaks if ph_start < b < ph_start + len(ph)}
            cuts = sorted(
                i
                for i in local_breaks
                if 0 < i < len(ph) and not re.match(r"[，。！？、：；,!?:;）)」”]", ph[i]) and not _glued(ph, i)
            )
            pts = [0, *cuts, len(ph)]
            n = len(pts)
            best: list[tuple[int, float, list[int]] | None] = [None] * n
            best[0] = (0, 0.0, [0])
            for j in range(1, n):
                for i in range(j):
                    if best[i] is None:
                        continue
                    w = _title_units(ph[pts[i]:pts[j]].strip())
                    if w > per_line * 1.25 and j - i > 1:
                        continue
                    cnt, cost, path = best[i]
                    cand = (cnt + 1, cost + (per_line - w) ** 2, path + [j])
                    if best[j] is None or cand[:2] < best[j][:2]:
                        best[j] = cand
            path = best[-1][2] if best[-1] else [0, n - 1]
            lines.extend(ph[pts[a]:pts[b]].strip() for a, b in zip(path, path[1:]) if ph[pts[a]:pts[b]].strip())
    return [ln.strip() for ln in lines if ln.strip()] or [text]


def score_frames_vision(paths: list[Path]) -> dict[Path, float]:
    """调用 macOS Vision (`face_quality.swift`) 给候选帧人脸质量打分（0–1；无脸或多脸记 -1）。"""
    scores = {p: -1.0 for p in paths}
    if sys.platform != "darwin" or not shutil.which("swift") or not FACE_QUALITY_SWIFT.is_file():
        # 无 Vision 时，用曝光、局部对比度与边缘锐度筛选，结果仅表示图像质量。
        for path in paths:
            try:
                with Image.open(path) as frame:
                    frame.thumbnail((640, 480))
                    gray = frame.convert("L")
                    stat = ImageStat.Stat(gray)
                    exposure = max(0, 1 - abs(stat.mean[0] - 128) / 128)
                    contrast = min(1, stat.stddev[0] / 60)
                    edges = gray.filter(ImageFilter.FIND_EDGES)
                    sharpness = min(1, ImageStat.Stat(edges).mean[0] / 26)
                    scores[path] = exposure * 0.3 + contrast * 0.3 + sharpness * 0.4
            except (OSError, ValueError):
                continue
        return scores
    if not paths:
        return scores
    try:
        done = subprocess.run(
            ["swift", str(FACE_QUALITY_SWIFT), *(str(p) for p in paths)],
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        if done.returncode != 0:
            return scores
        for line in (done.stdout or "").splitlines():
            parts = line.rsplit("\t", 2)
            if len(parts) == 3:
                try:
                    faces, q = int(parts[1]), float(parts[2])
                except ValueError:
                    continue
                scores[Path(parts[0])] = q if faces == 1 else -1.0
    except Exception:
        pass
    return scores


def pick_best_portrait_frame(
    video_path: Path,
    work_dir: Path,
    *,
    sample_count: int = 12,
    pip_crop: str = "",
) -> dict[str, Any]:
    """从原片均匀采样候选帧并用 Vision 挑出人脸质量最高的一帧。若整屏录屏检不出人脸，自动尝试右下角画中画裁切打分。"""
    ff = cutter._which("ffmpeg")
    if not ff or not video_path.is_file():
        return {"path": None, "score": -1.0, "isPip": False, "at": 0.0}
    info = cutter.probe_video(video_path, require_audio=False)
    dur = float(info.get("duration") or 0.0)
    work_dir.mkdir(parents=True, exist_ok=True)

    def _sample(crop_expr: str, tag: str) -> list[tuple[float, Path]]:
        out: list[tuple[float, Path]] = []
        for i in range(max(1, sample_count)):
            at = round(max(0, dur - 0.08) * (0.04 + 0.88 * i / max(1, sample_count - 1)), 3)
            p = work_dir / f"{tag}-{i:02d}.jpg"
            vf_args = ["-vf", crop_expr] if crop_expr else []
            r = cutter._run(
                [ff, "-nostdin", "-hide_banner", "-v", "error", "-y", "-ss", str(at), "-i", str(video_path), *vf_args, "-frames:v", "1", "-q:v", "2", str(p)],
                timeout=30,
            )
            if r.returncode == 0 and p.is_file():
                out.append((at, p))
        return out

    # 若指定了画中画裁切直接用；否则先整帧检测，找不到单人人脸时自动兜底右下角摄像头小窗
    cands = _sample(pip_crop, "pip" if pip_crop else "full")
    scores = score_frames_vision([p for _, p in cands])
    best_at, best_p, best_sc, is_pip = 0.0, None, -1.0, bool(pip_crop)
    for at, p in cands:
        sc = scores.get(p, -1.0)
        if sc > best_sc:
            best_sc, best_at, best_p = sc, at, p

    if sys.platform == "darwin" and not pip_crop and best_sc < 0.05:
        pip_cands = _sample("crop=iw*0.30:ih*0.40:iw*0.70:ih*0.60", "pip")
        pip_scores = score_frames_vision([p for _, p in pip_cands])
        for at, p in pip_cands:
            sc = pip_scores.get(p, -1.0)
            if sc > best_sc:
                best_sc, best_at, best_p, is_pip = sc, at, p, True

    if best_p is None and cands:
        best_at, best_p = cands[len(cands) // 2]
    return {"path": best_p, "score": round(best_sc, 3), "isPip": is_pip, "at": best_at}


def widen_to_16x9(landscape_png: Path, out_png: Path) -> Path:
    """将 4:3 横封面通过模糊放大背景 + 居中清晰原图无缝垫成 16:9（1920×1080）封面。"""
    ff = cutter._which("ffmpeg")
    if not ff:
        raise RuntimeError("本机未安装 ffmpeg")
    out_png.parent.mkdir(parents=True, exist_ok=True)
    r = cutter._run(
        [
            ff, "-nostdin", "-hide_banner", "-v", "error", "-y",
            "-i", str(landscape_png),
            "-filter_complex",
            "[0]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,boxblur=30:3,eq=brightness=-0.06[bg];"
            "[0]scale=-2:1080[fg];[bg][fg]overlay=(W-w)/2:0",
            "-frames:v", "1", str(out_png),
        ],
        timeout=60,
    )
    if r.returncode != 0 or not out_png.is_file():
        raise RuntimeError(f"垫出 16:9 封面失败：{(r.stderr or '')[-200:]}")
    return out_png


def find_style_refs(cfg: dict[str, Any] | None = None) -> dict[str, Path]:
    """自动发现用户本机自定义封面风格参考图（不将个人人像提交进公开仓库）。"""
    cfg = cfg or config.load_config()
    search_dirs: list[Path] = []
    if cfg.get("coverStyleDir"):
        search_dirs.append(Path(str(cfg["coverStyleDir"])).expanduser())
    search_dirs.extend([
        config.data_dir() / "cover-styles",
    ])
    for d in search_dirs:
        if not d.is_dir():
            continue
        p34 = d / "style-3x4.png"
        p43 = d / "style-4x3.png"
        if not p34.is_file():
            p34 = next(iter(sorted(d.glob("*3x4*.png"))), Path())
        if not p43.is_file():
            p43 = next(iter(sorted(d.glob("*4x3*.png"))), Path())
        if p34.is_file() and p43.is_file():
            return {"3x4": p34, "4x3": p43}
    return {}


def _find_codex_bin() -> str:
    return cutter._which("codex") or ""


def generate_studio_covers(
    video_path: Path | None,
    upload_dir: Path,
    *,
    title: str,
    subtitle: str = "",
    style_hint: str = "",
    ep_dir: Path | None = None,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """棚拍级封面工坊（Vision 自动挑高分生动帧 + Codex image_gen 出 3:4 & 4:3 + ffmpeg 垫 16:9）。"""
    codex_exe = _find_codex_bin()
    if not codex_exe:
        raise RuntimeError("本机未检测到 codex CLI，无法运行棚拍级 image_gen 封面流程")
    cfg = cfg or config.load_config()
    upload_dir.mkdir(parents=True, exist_ok=True)
    analysis = (ep_dir or upload_dir.parent) / "analysis"
    analysis.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="cover-imagegen-", dir=analysis))
    (work / "out").mkdir()

    picked = {"path": None, "score": -1.0, "isPip": False, "at": 0.0}
    if video_path and video_path.is_file():
        picked = pick_best_portrait_frame(video_path, work / "cands")
        if picked["path"] and Path(picked["path"]).is_file():
            shutil.copyfile(picked["path"], work / "person.jpg")

    refs = find_style_refs(cfg)
    for k, rp in refs.items():
        shutil.copyfile(rp, work / f"style-{k}.png")

    p_lines = split_title_smart(title, per_line=6.8)
    l_lines = split_title_smart(title, per_line=5.6)
    has_person = (work / "person.jpg").is_file()
    person_clause = (
        "- 如果 person.jpg 无人像，以画面中的实际主体为准，不要添加人物。若有人像则执行下列要求。\n"
        "- person.jpg — SOLE PERSON SOURCE：本期视频里的真人截图。封面上的人必须就是他：同一张脸、同样发型、同样的衣服、帽子和手势。不要换脸、不要换衣服。两张封面里是同一个人、同一个状态，只是构图不同。去掉烧录字幕、圆角边框和杂乱背景。\n"
        + ("  （注意：person.jpg 来自画中画小窗，请完整自然地延展他的肩膀和外套，呈现出棚拍级半身人像，不要出现截断或圆角边框。）\n" if picked.get("isPip") else "")
        if has_person
        else "- 本期无真人截图：请生成纯设计感文字杂志海报封面。\n"
    )
    ref_clause = (
        "- style-3x4.png（竖版）和 style-4x3.png（横版）— STYLE REFERENCE ONLY：只学视觉语言与版式质感，不要用里面的人、衣服、手势或文字。\n"
        if refs
        else ""
    )
    style_desc = style_hint.strip() or (
        "暖米白纸张底色，带克制的纹理和斜向窗影光；左上、右下橙红色斜角装饰条；标题用超大、超粗、向右倾斜的紧凑黑体；标题下方一道干笔刷橙红下划线；人物为棚拍级高清融合半身人像，边缘干净无抠图感。"
    )
    prompt = (
        "用 image_gen 生成两张视频封面（竖版 3:4 与横版 4:3），直接生成，不用等我确认。当前目录里有：\n\n"
        f"{person_clause}{ref_clause}\n"
        f"视觉语言：{style_desc}\n"
        f"{f'副标题参考（若版面太满可省略）：{subtitle}' if subtitle.strip() else ''}\n"
        f"标题必须逐字一致，不能改字、不能加减字，不加多余英文或水印：\n{title}\n"
        "从标题里挑 1–2 个最有冲击力的短语（数字、反差、结果）用橙红色，其余黑色。\n\n"
        f"1) 竖版 3:4（1086×1448）：标题占上方约 40%，分 {len(p_lines)} 行「{' / '.join(p_lines)}」，字大到几乎顶满宽度；人物在下半部分胸口以上，自然占满宽度，头顶贴近笔刷下划线。保存为 out/cover-3x4.png。\n"
        f"2) 横版 4:3（1448×1086）：标题压左侧约 55% 宽，分 {len(l_lines)} 行「{' / '.join(l_lines)}」；人物压右侧胸口以上占满右侧高度，单独构图。保存为 out/cover-4x3.png。\n\n"
        "生成后自己逐字检查一遍，不合格则重生成（最多各试 2 次），最后保留最好的两张在 out/ 里。"
    )
    (work / "prompt.md").write_text(prompt, encoding="utf-8")

    codex_model = str(cfg.get("codexCoverModel") or cfg.get("codexModel") or "").strip()
    cmd = [codex_exe, "exec"]
    if codex_model:
        cmd.extend(["-m", codex_model])
    cmd.extend(["--skip-git-repo-check", "-s", "workspace-write", "-"])
    done = cutter._run(cmd, cwd=work, input_text=prompt, timeout=600)
    (work / "codex.log").write_text((done.stdout or "") + "\n" + (done.stderr or ""), encoding="utf-8")

    c34 = work / "out" / "cover-3x4.png"
    c43 = work / "out" / "cover-4x3.png"
    if not (c34.is_file() and c43.is_file()):
        tail = (done.stderr or done.stdout or "").strip().splitlines()[-3:]
        raise RuntimeError("Codex image_gen 未产出完整 3:4 / 4:3 封面：" + " / ".join(tail)[:200])

    c169 = work / "out" / "cover-16x9.png"
    widen_to_16x9(c43, c169)

    dst_v = upload_dir / "竖封面（抖音、视频号）.png"
    dst_h = upload_dir / "横封面（抖音、小红书）.png"
    dst_169 = upload_dir / "16比9封面（B站、YouTube）.png"
    shutil.copyfile(c34, dst_v)
    shutil.copyfile(c43, dst_h)
    shutil.copyfile(c169, dst_169)
    return {
        "ok": True,
        "mode": "studio",
        "covers": {"cover_v": str(dst_v), "cover_h": str(dst_h), "cover_169": str(dst_169)},
        "uploadDir": str(upload_dir),
        "pickedFrame": {"at": picked.get("at"), "score": picked.get("score"), "isPip": picked.get("isPip")},
        "usedStyleRefs": bool(refs),
    }


def _target_upload_dir(ep: dict[str, Any], cfg: dict[str, Any]) -> tuple[Path, Path]:
    """定位或创建当前期次的工程目录及 final/上传/。"""
    vp = Path(str(ep.get("videoPath") or "")).expanduser()
    if vp.is_file() and vp.parent.name == "上传" and vp.parent.parent.name == "final":
        return vp.parent.parent.parent, vp.parent
    ep_dir = projects.scaffold_episode_dir(ep.get("title") or f"EP{ep.get('episode', 1)}", cfg=cfg)
    up = ep_dir / "final" / "上传"
    up.mkdir(parents=True, exist_ok=True)
    return ep_dir, up


def _fit_font(lines: list[str], width: int, height: int, max_size: int) -> ImageFont.FreeTypeFont:
    """依据实际字体字宽和行距调整字号，保留全部标题。"""
    font_file = _pick_font_file()
    if not font_file:
        raise RuntimeError("未找到中文字体。请安装微软雅黑或用 YINGXU_COVER_FONT 指定字体文件。")
    size = min(max_size, int(height / (1.25 * len(lines))))
    while size >= 12:
        font = ImageFont.truetype(font_file, size)
        longest = max(font.getlength(s) for s in lines)
        if longest <= width:
            return font
        size = min(size - 1, int(size * width / longest))
    raise ValueError("封面文字过长，请精简标题或副标题")


def _cover_canvas(size: tuple[int, int], frame: Image.Image | None) -> Image.Image:
    w, h = size
    if frame is not None:
        image = ImageOps.fit(frame, size, method=Image.Resampling.LANCZOS)
    else:
        ramp = Image.linear_gradient("L").resize(size)
        image = ImageOps.colorize(ramp, "#256370", "#081420")
    # 底部增加渐变，使字号缩放后仍能读清。
    mask = Image.new("L", (1, h))
    mask.putdata([round(244 * min(1, max(0, (y / h - 0.12) / 0.70)) ** 0.83) for y in range(h)])
    return Image.composite(Image.new("RGB", size, "#07101c"), image, mask.resize(size))


def generate_local_covers(
    video_path: Path | None,
    upload_dir: Path,
    *,
    headline: str,
    subtitle: str = "",
    frame_ratio: float = 0.28,
) -> dict[str, Any]:
    """抽帧或使用渐变背景，离线排版 3:4、4:3、16:9 三种比例的 PNG。"""
    upload_dir.mkdir(parents=True, exist_ok=True)
    title = " ".join(headline.split()) or "映序工坊"
    subtitle = " ".join(subtitle.split())
    if len(title) > 160 or len(subtitle) > 160:
        raise ValueError("封面主标题和副标题请分别限制在 160 个字符以内")
    frame = None
    outputs: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        ff = cutter._which("ffmpeg")
        if ff and video_path and video_path.is_file():
            dur = float(cutter.probe_video(video_path, require_audio=False)["duration"])
            seek_s = max(0, min(dur - 0.12, dur * frame_ratio))
            keyframe = Path(tmp) / "keyframe.png"
            for at in (seek_s, 0):
                result = cutter._run([
                    ff, "-nostdin", "-hide_banner", "-v", "error", "-y", "-ss", f"{at:.3f}",
                    "-i", str(video_path), "-frames:v", "1", str(keyframe),
                ], timeout=30)
                if result.returncode == 0 and keyframe.is_file():
                    with Image.open(keyframe) as raw:
                        frame = raw.convert("RGB")
                    break

        for key, fname, w, h, max_size, wrap_width in COVER_SPECS:
            image = _cover_canvas((w, h), frame)
            draw = ImageDraw.Draw(image)
            margin = round(w * 0.06)
            usable = w - margin * 2
            lines = split_title_smart(title, per_line=wrap_width)
            font = _fit_font(lines, usable - 6, int(h * 0.43), max_size)
            line_height = round(font.size * 1.25)
            y = int(h * 0.925)
            if subtitle:
                sublines = split_title_smart(subtitle, per_line=wrap_width * 2.4)
                subfont = _fit_font(sublines, usable, int(h * 0.13), int(max_size * 0.43))
                substep = int(subfont.size * 1.28)
                y -= len(sublines) * substep
                for j, line in enumerate(sublines):
                    draw.text((margin, y + j * substep), line, font=subfont, fill="#d7e3ee", anchor="lt")
                y -= int(max_size * 0.26)
            y -= line_height * len(lines)
            draw.rectangle((margin, y - 45, margin + int(w * 0.092), y - 33), fill="#68ebcd")
            for j, line in enumerate(lines):
                draw.text((margin, y + j * line_height), line, font=font, fill="white", anchor="lt",
                          stroke_width=1, stroke_fill="white")
            out = upload_dir / fname
            image.save(out, "PNG")
            outputs[key] = str(out)

    return {"ok": True, "mode": "local", "covers": outputs, "uploadDir": str(upload_dir),
            "usedDrawtext": False, "renderer": "Pillow", "usedVideoFrame": frame is not None}


def generate_english_visual_card(
    upload_dir: Path,
    *,
    headline: str,
    bullets: list[str] | None = None,
    subtitle: str = "Notes from a Solo Builder",
) -> str:
    """在本地排版 1080×1350 的英文社交平台图文卡。"""
    upload_dir.mkdir(parents=True, exist_ok=True)
    out = upload_dir / "英文图文卡（IG、Meta、LinkedIn）.png"
    image = _cover_canvas((1080, 1350), None)
    draw = ImageDraw.Draw(image)
    draw.rectangle((72, 90, 198, 102), fill="#68ebcd")
    lines = _wrap_headline(headline or "Creator Notes", 22).splitlines()
    font = _fit_font(lines, 930, 275, 70)
    for i, line in enumerate(lines):
        draw.text((72, 150 + i * 88), line, font=font, fill="white", anchor="lt")
    for i, text in enumerate([str(b).strip() for b in (bullets or []) if str(b).strip()][:3]):
        lines = _wrap_headline(f"{i + 1}. {text[:76]}", 38).splitlines()
        font = _fit_font(lines, 930, 170, 39)
        for j, line in enumerate(lines):
            draw.text((72, 480 + i * 210 + j * 54), line, font=font, fill="#e3ecef", anchor="lt")
    draw.line((72, 1200, 1008, 1200), fill="#658493", width=2)
    sub = (subtitle or "映序工坊").strip()[:50]
    draw.text((72, 1240), sub, font=_fit_font([sub], 930, 50, 30), fill="#cfdfed", anchor="lt")
    image.save(out, "PNG")
    return str(out)


def generate_episode_covers(
    conn,
    episode_id: int,
    *,
    mode: str = "local",
    headline: str = "",
    subtitle: str = "",
    style_hint: str = "",
    frame_ratio: float = 0.28,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """为指定发布期次生成 3 张封面并自动回填到 SQLite + publish.json。"""
    ep = publisher.get_episode(conn, episode_id)
    if not ep:
        raise ValueError("找不到该发布期次")
    cfg = cfg or config.load_config()
    ep_dir, upload_dir = _target_upload_dir(ep, cfg)
    title = (headline or (ep.get("publishJson") or {}).get("title") or ep.get("title") or "").strip()
    vp = Path(str(ep.get("videoPath") or "")).expanduser() if ep.get("videoPath") else None

    effective_mode = mode
    agent_meta: dict[str, Any] = {}
    covers: dict[str, str] = {}

    if mode in ("studio", "agent") and not cfg.get("cutAgentAllowExec"):
        raise ValueError("请先在系统设置中授权剪辑 Agent 执行，或选择本地封面模式")
    if mode == "studio" or (mode == "agent" and _find_codex_bin()):
        try:
            gen = generate_studio_covers(
                vp,
                upload_dir,
                title=title,
                subtitle=subtitle,
                style_hint=style_hint,
                ep_dir=ep_dir,
                cfg=cfg,
            )
            covers = gen["covers"]
            effective_mode = "studio"
            agent_meta = {"backend": "codex-image-gen", "pickedFrame": gen.get("pickedFrame"), "usedStyleRefs": gen.get("usedStyleRefs")}
        except Exception as exc:
            if mode == "studio":
                raise
            agent_meta = {"studioFallbackReason": str(exc)[:200]}

    if mode == "agent" and not any(covers.values()):
        kf = upload_dir / "_keyframe_ref.png"
        ff = cutter._which("ffmpeg")
        if ff and vp and vp.is_file():
            cutter._run(
                [ff, "-nostdin", "-hide_banner", "-y", "-ss", "2", "-i", str(vp), "-frames:v", "1", str(kf)],
                timeout=25,
            )
        prompt = (
            f"请为短视频《{title}》制作 3 张高点击率、设计感克制的杂志风封面 PNG，直接保存到当前目录的 `final/上传/` 下，文件名严格为：\n"
            f"1. `final/上传/竖封面（抖音、视频号）.png` (1086x1448)\n"
            f"2. `final/上传/横封面（抖音、小红书）.png` (1448x1086)\n"
            f"3. `final/上传/16比9封面（B站、YouTube）.png` (1920x1080)\n\n"
            f"副标题/卖点：{subtitle or '无'}\n"
            f"参考风格：{style_hint or '暖米白底色 + 橙红斜角条 + 超粗黑橙大字，人物高清自然融合'}\n"
            f"可用原片关键帧参考：{str(kf) if kf.is_file() else '无（请生成纯排版杂志封面）'}\n"
            "请直接产出上述 3 张 PNG，确认文件均非空后简要汇报完成。"
        )
        res = ai.run_agent_execute(prompt, cwd=ep_dir, cfg=cfg, timeout=240)
        covers = {
            "cover_v": str(upload_dir / "竖封面（抖音、视频号）.png") if (upload_dir / "竖封面（抖音、视频号）.png").is_file() else "",
            "cover_h": str(upload_dir / "横封面（抖音、小红书）.png") if (upload_dir / "横封面（抖音、小红书）.png").is_file() else "",
            "cover_169": str(upload_dir / "16比9封面（B站、YouTube）.png") if (upload_dir / "16比9封面（B站、YouTube）.png").is_file() else "",
        }
        if not any(covers.values()):
            fallback = generate_local_covers(vp, upload_dir, headline=title, subtitle=subtitle, frame_ratio=frame_ratio)
            covers = fallback["covers"]
        agent_meta = {**agent_meta, "backend": res["backend"], "model": res["model"], "reply": res["text"][:300]}
    elif not any(covers.values()):
        gen = generate_local_covers(vp, upload_dir, headline=title, subtitle=subtitle, frame_ratio=frame_ratio)
        covers = gen["covers"]

    packed = publisher.pack_episode(
        conn,
        episode_id,
        cover_v_path=covers.get("cover_v") or ep.get("coverVPath") or "",
        cover_h_path=covers.get("cover_h") or covers.get("cover_169") or ep.get("coverHPath") or "",
        publish_json={
            **(ep.get("publishJson") or {}),
            "cover_v_path": covers.get("cover_v") or "",
            "cover_h_path": covers.get("cover_h") or "",
            "cover_169_path": covers.get("cover_169") or "",
        },
    )
    db.log_event(conn, f"EP{ep['episode']}", f"封面工坊({effective_mode})", "一键生成 3 比例封面", str(upload_dir))
    return {
        "ok": True,
        "mode": effective_mode,
        "covers": covers,
        "uploadDir": str(upload_dir),
        "agent": agent_meta,
        "episode": packed["episode"],
    }

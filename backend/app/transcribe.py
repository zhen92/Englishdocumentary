"""语音转写、无语音段落检测、字幕文件读写。

字幕统一用一种内部结构：
    segment = {"id", "start", "end", "text", "words": [word, ...]}
    word    = {"text", "core", "start", "end", "probability"}

word 里同时存 text（带标点，用于原样显示）和 core（去掉标点，用于挖空和判分）。
"""
from __future__ import annotations

import re
import subprocess
import threading
from pathlib import Path
from typing import Any

from .config import (
    MIN_SEGMENT_SEC,
    SILENCE_GAP_SEC,
    WHISPER_COMPUTE_TYPE,
    WHISPER_DEVICE,
    WHISPER_LANGUAGE,
    WHISPER_MODEL,
    ffmpeg_exe,
)

# 词尾标点，挖空时只挖 core，标点留在外面
_TRAIL_PUNCT = ".,!?;:\"')]}"
_LEAD_PUNCT = "\"'([{"


def _split_token(token: str) -> tuple[str, str]:
    """把 ' forest.' 拆成 ('forest', '.')。"""
    core = token.strip()
    trail = ""
    while core and core[-1] in _TRAIL_PUNCT:
        trail = core[-1] + trail
        core = core[:-1]
    lead = ""
    while core and core[0] in _LEAD_PUNCT:
        lead += core[0]
        core = core[1:]
    return core, lead + trail


def _tokenize_text(text: str, start: float, end: float) -> list[dict[str, Any]]:
    """把一段文本切成带时间戳的词。

    用于用户上传的字幕——没有词级时间戳，只能按字符长度在段内按比例分配，
    精度够用来做高亮和定位。
    """
    tokens = text.split()
    if not tokens:
        return []
    weights = [max(len(t), 1) for t in tokens]
    total = sum(weights)
    span = max(end - start, 0.0)
    words: list[dict[str, Any]] = []
    cursor = start
    for token, weight in zip(tokens, weights):
        dur = span * weight / total if total else 0.0
        core, punct = _split_token(token)
        if not core:
            continue
        words.append(
            {
                "text": core + punct,
                "core": core,
                "start": round(cursor, 3),
                "end": round(cursor + dur, 3),
                "probability": 1.0,
            }
        )
        cursor += dur
    return words


def _normalize_whisper_words(raw_words: list[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for w in raw_words or []:
        token = w.word if hasattr(w, "word") else w.get("word", "")
        core, punct = _split_token(token)
        if not core:
            continue
        out.append(
            {
                "text": core + punct,
                "core": core,
                "start": round(float(w.start), 3),
                "end": round(float(w.end), 3),
                "probability": round(float(getattr(w, "probability", 1.0)), 3),
            }
        )
    return out


_MODEL_CACHE: dict[tuple[str, str, str], Any] = {}
_MODEL_LOCK = threading.Lock()


def _get_model(model_size: str, device: str, compute_type: str) -> Any:
    """复用已加载的模型。

    small 模型加载要 45 秒以上，每部片子都重载一遍太浪费。
    """
    from faster_whisper import WhisperModel

    key = (model_size, device, compute_type)
    with _MODEL_LOCK:
        if key not in _MODEL_CACHE:
            _MODEL_CACHE[key] = WhisperModel(
                model_size, device=device, compute_type=compute_type
            )
        return _MODEL_CACHE[key]


def transcribe_media(
    media_path: Path,
    language: str = WHISPER_LANGUAGE,
    model_size: str = WHISPER_MODEL,
    progress: Any = None,
) -> tuple[list[dict[str, Any]], float]:
    """转写视频音轨，返回 (字幕分段, 音频时长)。

    faster-whisper 内部用 PyAV 解码，不需要系统 ffmpeg。
    progress 回调签名为 progress(message, pct)，pct 是 0-100 的进度。
    """
    if progress:
        progress("正在加载模型…", 0)
    model = _get_model(model_size, WHISPER_DEVICE, WHISPER_COMPUTE_TYPE)

    if progress:
        progress("正在识别语音…", 2)
    segment_iter, info = model.transcribe(
        str(media_path),
        language=language,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
    )

    duration = float(getattr(info, "duration", 0.0) or 0.0)
    segments: list[dict[str, Any]] = []
    for idx, seg in enumerate(segment_iter):
        words = _normalize_whisper_words(seg.words)
        segments.append(
            {
                "id": idx,
                "start": round(float(seg.start), 3),
                "end": round(float(seg.end), 3),
                "text": seg.text.strip(),
                "words": words,
            }
        )
        if progress:
            # 用已处理到的音频位置估算进度
            pct = int(min(99, seg.end / duration * 100)) if duration else 0
            progress(f"已识别 {idx + 1} 段…", pct)

    if not duration:
        duration = segments[-1]["end"] if segments else 0.0
    return segments, duration


def detect_silences(
    segments: list[dict[str, Any]],
    duration: float = 0.0,
    gap_threshold: float = SILENCE_GAP_SEC,
) -> list[dict[str, float]]:
    """找出没有语音的区间。

    纪录片里的空镜（风景、环境镜头）基本都对应旁白中断，
    所以用语音活动间隙来近似，比做画面识别简单也可靠得多。
    """
    silences: list[dict[str, float]] = []
    cursor = 0.0
    for seg in segments:
        gap = seg["start"] - cursor
        if gap >= gap_threshold:
            silences.append({"start": round(cursor, 3), "end": round(seg["start"], 3)})
        cursor = max(cursor, seg["end"])
    if duration and duration - cursor >= gap_threshold:
        silences.append({"start": round(cursor, 3), "end": round(duration, 3)})

    # 合并重叠区间
    merged: list[dict[str, float]] = []
    for s in silences:
        if merged and s["start"] <= merged[-1]["end"]:
            merged[-1]["end"] = max(merged[-1]["end"], s["end"])
        else:
            merged.append(s)
    return merged


def prune_segments(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """丢掉过短的孤立语音块（咳嗽、呼吸等）。"""
    return [s for s in segments if (s["end"] - s["start"]) >= MIN_SEGMENT_SEC]


# --------------------------------------------------------------------------
# 字幕文件读写
# --------------------------------------------------------------------------

def _ts(seconds: float, comma: bool = True) -> str:
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    sep = "," if comma else "."
    return f"{h:02d}:{m:02d}:{s:06.3f}".replace(".", sep)


def segments_to_srt(segments: list[dict[str, Any]]) -> str:
    blocks = []
    for i, seg in enumerate(segments, 1):
        blocks.append(
            f"{i}\n{_ts(seg['start'])} --> {_ts(seg['end'])}\n{seg['text']}\n"
        )
    return "\n".join(blocks)


def parse_srt(text: str) -> list[dict[str, Any]]:
    """解析 SRT（顺带兼容 WebVTT 的时间戳格式）。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text.startswith("WEBVTT"):
        text = text.split("\n", 1)[1] if "\n" in text else ""

    segments: list[dict[str, Any]] = []
    for block in re.split(r"\n\s*\n", text):
        lines = [ln.strip() for ln in block.strip().split("\n") if ln.strip()]
        if not lines:
            continue
        idx = 0
        if "-->" not in lines[0] and len(lines) > 1 and "-->" in lines[1]:
            idx = 1
        if "-->" not in lines[idx]:
            continue
        start_s, end_s = [s.strip() for s in lines[idx].split("-->")[:2]]
        body = " ".join(lines[idx + 1 :]).strip()
        if not body:
            continue
        start = _parse_ts(start_s)
        end = _parse_ts(end_s)
        if start is None or end is None:
            continue
        segments.append(
            {
                "id": len(segments),
                "start": start,
                "end": max(end, start + 0.1),
                "text": body,
                "words": _tokenize_text(body, start, max(end, start + 0.1)),
            }
        )
    return segments


def _parse_ts(value: str) -> float | None:
    value = value.split(" ")[0].strip().replace(",", ".")
    parts = value.split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
        return float(parts[0])
    except ValueError:
        return None


def probe_duration(media_path: Path) -> float:
    """用 ffmpeg 探测媒体时长（秒）。"""
    try:
        result = subprocess.run(
            [ffmpeg_exe(), "-hide_banner", "-i", str(media_path)],
            capture_output=True,
            text=True,
            errors="ignore",
        )
        match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)", result.stderr)
        if match:
            h, m, s = match.groups()
            return int(h) * 3600 + int(m) * 60 + float(s)
    except Exception:
        pass
    return 0.0


def probe_video(media_path: Path) -> dict[str, Any]:
    """探测视频编码、分辨率，以及有没有音轨。

    用来判断片子是不是已经能在手机浏览器里播：
    HEVC（H.265）只有部分安卓机和 iOS 能放，H.264 才是通吃的。
    """
    info: dict[str, Any] = {
        "codec": "",
        "width": 0,
        "height": 0,
        "has_audio": False,
        "duration": probe_duration(media_path),
    }
    try:
        result = subprocess.run(
            [ffmpeg_exe(), "-hide_banner", "-i", str(media_path)],
            capture_output=True,
            text=True,
            errors="ignore",
        )
    except Exception:
        return info

    for line in result.stderr.splitlines():
        if ": Audio: " in line:
            info["has_audio"] = True
        if info["codec"] or ": Video: " not in line:
            continue
        match = re.search(r": Video: (\w+).*?, (\d+)x(\d+)", line)
        if match:
            info["codec"] = match.group(1)
            info["width"] = int(match.group(2))
            info["height"] = int(match.group(3))
    return info

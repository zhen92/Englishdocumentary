"""全局配置：路径、ffmpeg 定位、Whisper 模型设置。

放在这里而不是散落在各处，是因为有两个环境相关的坑必须集中处理：
1. ffmpeg 不在系统 PATH 里（我们用 imageio-ffmpeg 从 pip 装的），需要动态定位；
2. HuggingFace 直连不通，必须设置镜像端点，否则模型权重下载会超时。
"""
from __future__ import annotations

import os
from pathlib import Path

# --- HuggingFace 镜像：必须在 import faster_whisper / huggingface_hub 之前设置 ---
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
# Windows 下符号链接需要开发者模式，禁用以免每次刷警告
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

# --- 目录布局 ---
BASE_DIR = Path(__file__).resolve().parents[2]  # docdict/
MEDIA_DIR = BASE_DIR / "media"        # 上传的视频原文件
SUBTITLE_DIR = BASE_DIR / "subtitles"  # 生成的/上传的字幕 (srt)
DATA_DIR = BASE_DIR / "data"          # 数据库与练习记录
EXPORT_DIR = BASE_DIR / "exports"     # 剪掉空镜后导出的视频

for _d in (MEDIA_DIR, SUBTITLE_DIR, DATA_DIR, EXPORT_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# --- Whisper 模型 ---
WHISPER_MODEL = os.environ.get("DOCDICT_WHISPER_MODEL", "small")
WHISPER_DEVICE = "cpu"
WHISPER_COMPUTE_TYPE = "int8"   # CPU 上量化，体积小速度快
WHISPER_LANGUAGE = "en"         # 英美纪录片课，固定英文

# --- 空镜（无语音段落）判定阈值 ---
# 相邻字幕之间的空隙超过这个秒数，就认为中间是无语音的空镜段
SILENCE_GAP_SEC = 1.5
# 短于此长度的孤立语音块视为噪声（咳嗽、呼吸等），不单独成句
MIN_SEGMENT_SEC = 0.4


def ffmpeg_exe() -> str:
    """返回 ffmpeg 可执行文件路径。

    优先用 imageio-ffmpeg 自带的静态编译版（pip 安装，无需系统级安装）。
    """
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        # 兜底：用户自行装了系统 ffmpeg
        return "ffmpeg"

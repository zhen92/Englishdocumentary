"""FastAPI 应用：上传、转写、练习、打分、导出。"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles

from . import store
from .auth import (
    COOKIE_NAME,
    TOKEN_TTL,
    access_password,
    check_password,
    make_token,
    verify_token,
)
from .config import DATA_DIR, EXPORT_DIR, MEDIA_DIR, SILENCE_GAP_SEC, SUBTITLE_DIR, ffmpeg_exe
from .practice import grade_blind, grade_cloze, make_cloze
from .transcribe import (
    detect_silences,
    parse_srt,
    probe_duration,
    probe_video,
    prune_segments,
    segments_to_srt,
    transcribe_media,
)

STATIC_DIR = Path(__file__).parent / "static"

# 分片上传：Cloudflare 免费版单次请求体上限 100MB，
# 所以一次只传 16MB 一片，多传几片就行。
UPLOAD_DIR = DATA_DIR / "uploads"
CHUNK_SIZE = 16 * 1024 * 1024
UPLOAD_TTL = 60 * 60 * 24  # 传了一半没传完的，24 小时后清掉

# 删片时给后台线程发的信号：正在转写/转码的片子要停下来
_cancelled: set[str] = set()
_cancelled_lock = threading.Lock()


class _Cancelled(Exception):
    pass


def _cancel(doc_id: str) -> None:
    with _cancelled_lock:
        _cancelled.add(doc_id)


def _is_cancelled(doc_id: str) -> bool:
    with _cancelled_lock:
        return doc_id in _cancelled


@asynccontextmanager
async def lifespan(app: FastAPI):
    store.init_db()
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    _cleanup_uploads()
    yield


app = FastAPI(title="纪录片听写练习", version="0.1.0", lifespan=lifespan)


# --------------------------------------------------------------------------
# 访问口令
# --------------------------------------------------------------------------

# 这些路径不拦：登录接口本身、静态资源、首页（首页里用浮层挡）
PUBLIC_PATHS = {
    "/",
    "/favicon.ico",
    "/api/auth",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/health",
}


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/tunnel")
def tunnel_url() -> dict[str, str]:
    """当前公网地址。快速隧道断了会换地址，所以要从文件里现读。"""
    path = DATA_DIR / "tunnel.txt"
    url = ""
    if path.exists():
        try:
            url = path.read_text(encoding="utf-8").strip()
        except OSError:
            url = ""
    return {"url": url}


@app.get("/api/auth")
def auth_status(request: Request) -> dict[str, Any]:
    required = bool(access_password())
    return {
        "required": required,
        "ok": (not required) or verify_token(request.cookies.get(COOKIE_NAME)),
    }


@app.post("/api/auth/login")
def auth_login(payload: dict[str, Any], response: Response) -> dict[str, Any]:
    password = str(payload.get("password", ""))
    if not check_password(password):
        raise HTTPException(status_code=401, detail="口令不对")
    response.set_cookie(
        COOKIE_NAME,
        make_token(),
        max_age=TOKEN_TTL,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return {"ok": True}


@app.post("/api/auth/logout")
def auth_logout(response: Response) -> dict[str, Any]:
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}



# --------------------------------------------------------------------------
# 视频流（支持 Range，浏览器拖动进度条需要）
# --------------------------------------------------------------------------

def _iter_file(path: Path, start: int, length: int, chunk_size: int = 1024 * 1024):
    """从 start 开始读 length 个字节。

    必须严格按 length 收：多读一点，和 Content-Length 对不上，
    uvicorn 会直接报 "Response content longer than Content-Length"。
    """
    remaining = length
    with path.open("rb") as f:
        f.seek(start)
        while remaining > 0:
            chunk = f.read(min(chunk_size, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _ranged_response(path: Path, request: Request, media_type: str) -> Response:
    file_size = path.stat().st_size
    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(
            path,
            media_type=media_type,
            headers={"Accept-Ranges": "bytes", "Content-Length": str(file_size)},
        )

    match = re.match(r"bytes=(\d*)-(\d*)", range_header)
    if not match:
        raise HTTPException(status_code=416, detail="Invalid Range header")

    start_str, end_str = match.groups()
    if start_str:
        start = int(start_str)
        end = int(end_str) if end_str else file_size - 1
    else:
        # bytes=-500 表示最后 500 字节
        length = int(end_str or 0)
        start = max(0, file_size - length)
        end = file_size - 1
    end = min(end, file_size - 1)
    if start > end or start >= file_size:
        return Response(status_code=416, headers={"Content-Range": f"bytes */{file_size}"})

    length = end - start + 1
    # 必须流式返回：浏览器先等响应头才开始解码，整个文件读进内存会让它卡住
    return StreamingResponse(
        _iter_file(path, start, length),
        status_code=206,
        media_type=media_type,
        headers={
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(length),
        },
    )


# --------------------------------------------------------------------------
# 文档
# --------------------------------------------------------------------------

def _doc_or_404(doc_id: str) -> dict[str, Any]:
    doc = store.get_document(doc_id)
    if not doc:
        raise HTTPException(status_code=404, detail="文档不存在")
    return doc


def _run_transcription(doc_id: str, media_path: Path) -> None:
    """后台线程里跑转写，并把进度写回数据库。"""

    def progress(message: str, pct: int = 0) -> None:
        if _is_cancelled(doc_id):
            raise _Cancelled()
        store.update_document(doc_id, progress=message, progress_pct=pct)

    try:
        duration = probe_duration(media_path)
        # 没有音轨的文件（纯空镜）转不出字幕，早点说清楚，
        # 不然 PyAV 会抛一句看不懂的 "tuple index out of range"
        if not probe_video(media_path)["has_audio"]:
            store.update_document(
                doc_id, status="error", error="这个文件没有音轨，转不出字幕"
            )
            return
        segments, audio_duration = transcribe_media(media_path, progress=progress)
        segments = prune_segments(segments)
        silences = detect_silences(segments, duration or audio_duration)
        store.update_document(
            doc_id,
            status="ready",
            progress="完成",
            progress_pct=100,
            duration=duration or audio_duration,
            segments=segments,
            silences=silences,
            error=None,
        )
    except _Cancelled:
        return
    except Exception as exc:  # noqa: BLE001
        store.update_document(doc_id, status="error", error=str(exc), progress="")


def _has_media(doc: dict[str, Any]) -> bool:
    """原片还在不在硬盘上。

    字幕可能比原片活得久（从别处恢复的、或者原片被单独删了），
    这种时候播放器没东西可放，前端要提示「去把原片传回来」。
    """
    raw = doc.get("media_path") or ""
    if not raw:
        return False
    web = doc.get("web_media_path") or ""
    if web and doc.get("web_status") == "ready" and Path(web).is_file():
        return True
    return Path(raw).is_file()


@app.get("/api/documents")
def list_documents() -> list[dict[str, Any]]:
    docs = store.list_documents()
    for d in docs:
        d["has_media"] = _has_media(d)
        d.pop("segments", None)
        d.pop("silences", None)
        d.pop("media_path", None)
    return docs


def _register_media(
    original: str, target: Path, content_hash: str, size: int
) -> dict[str, Any]:
    """落盘之后登记成文档并起转写线程。

    内容指纹相同说明是同一部片子，直接复用已有转写结果，不重复转写。
    """
    existing = store.find_by_hash(content_hash)
    if existing and existing["status"] in ("ready", "processing", "pending"):
        # 之前传过同一部片子：字幕直接复用，不重新转写。
        # 但要把 media_path 换成这次上传的文件——原片可能早就被删了，
        # 换掉之后播放器才有东西可放。
        store.update_document(
            existing["id"], media_path=str(target), file_size=size
        )
        return {
            "id": existing["id"],
            "title": existing["title"],
            "status": existing["status"],
            "duplicate": True,
        }

    title = Path(original).stem
    doc_id = store.create_document(
        title, original, target, content_hash=content_hash, file_size=size
    )

    thread = threading.Thread(
        target=_run_transcription, args=(doc_id, target), daemon=True
    )
    thread.start()

    return {"id": doc_id, "title": title, "status": "processing", "duplicate": False}


@app.post("/api/documents")
async def upload_document(file: UploadFile = File(...)) -> dict[str, Any]:
    original = file.filename or "upload.mp4"
    suffix = Path(original).suffix or ".mp4"
    target = MEDIA_DIR / f"{uuid.uuid4().hex[:12]}{suffix}"

    # 一边落盘一边算内容指纹，避免同一个片子存两份、还转写两遍
    digest = hashlib.blake2b(digest_size=16)
    size = 0
    with target.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            out.write(chunk)
            digest.update(chunk)
            size += len(chunk)

    return _register_media(original, target, digest.hexdigest(), size)


# --------------------------------------------------------------------------
# 分片上传
#
# Cloudflare 免费版一次请求最多 100MB，2GB 的原片整传会被拒。
# 拆成 16MB 一片逐片上传，最后再合并，走的是同一条登记/转写流程。
# --------------------------------------------------------------------------

def _upload_dir(upload_id: str) -> Path:
    if not upload_id.isalnum() or len(upload_id) > 32:
        raise HTTPException(status_code=400, detail="上传编号不合法")
    path = UPLOAD_DIR / upload_id
    if not path.is_dir():
        raise HTTPException(status_code=404, detail="上传会话不存在")
    return path


def _cleanup_uploads() -> None:
    """清掉传了一半就再也没动静的临时分片。"""
    if not UPLOAD_DIR.is_dir():
        return
    deadline = time.time() - UPLOAD_TTL
    for d in UPLOAD_DIR.iterdir():
        if not d.is_dir():
            continue
        try:
            if d.stat().st_mtime < deadline:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            continue


@app.post("/api/uploads")
async def create_upload(payload: dict[str, Any]) -> dict[str, Any]:
    _cleanup_uploads()
    filename = str(payload.get("filename") or "upload.mp4")
    size = int(payload.get("size") or 0)
    upload_id = uuid.uuid4().hex[:16]
    folder = UPLOAD_DIR / upload_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "meta.json").write_text(
        json.dumps({"filename": filename, "size": size}, ensure_ascii=False),
        encoding="utf-8",
    )
    return {"upload_id": upload_id, "chunk_size": CHUNK_SIZE}


@app.put("/api/uploads/{upload_id}/chunk/{index}")
async def put_chunk(upload_id: str, index: int, request: Request) -> dict[str, Any]:
    folder = _upload_dir(upload_id)
    if index < 0 or index > 100000:
        raise HTTPException(status_code=400, detail="分片序号不合法")
    part = folder / f"part-{index:06d}.bin"
    written = 0
    with part.open("wb") as out:
        async for chunk in request.stream():
            written += len(chunk)
            if written > CHUNK_SIZE * 2:
                raise HTTPException(status_code=413, detail="分片太大")
            out.write(chunk)
    return {"index": index, "size": written}


@app.post("/api/uploads/{upload_id}/complete")
async def complete_upload(upload_id: str) -> dict[str, Any]:
    folder = _upload_dir(upload_id)
    try:
        meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="上传会话已损坏，请重传")

    parts = sorted(folder.glob("part-*.bin"), key=lambda p: int(p.stem.split("-")[1]))
    if not parts:
        raise HTTPException(status_code=400, detail="还没有收到任何分片")

    original = str(meta.get("filename") or "upload.mp4")
    suffix = Path(original).suffix or ".mp4"
    target = MEDIA_DIR / f"{uuid.uuid4().hex[:12]}{suffix}"

    digest = hashlib.blake2b(digest_size=16)
    size = 0
    with target.open("wb") as out:
        for part in parts:
            with part.open("rb") as src:
                while chunk := src.read(1024 * 1024):
                    out.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)

    shutil.rmtree(folder, ignore_errors=True)
    return _register_media(original, target, digest.hexdigest(), size)


@app.delete("/api/uploads/{upload_id}")
async def abort_upload(upload_id: str) -> dict[str, str]:
    folder = _upload_dir(upload_id)
    shutil.rmtree(folder, ignore_errors=True)
    return {"status": "aborted"}


@app.get("/api/documents/{doc_id}")
def get_document(doc_id: str) -> dict[str, Any]:
    doc = _doc_or_404(doc_id)
    doc["has_media"] = _has_media(doc)
    doc.pop("media_path", None)
    return doc


def _unlink(path: Path) -> int:
    """删文件，返回释放的字节数。文件正被占用时先留着，后台再试。"""
    try:
        size = path.stat().st_size
    except OSError:
        size = 0
    try:
        path.unlink(missing_ok=True)
        return size
    except OSError:
        _unlink_later(path)
        return 0


def _unlink_later(path: Path) -> None:
    """文件被转写/转码占着时，过一会儿再删。"""

    def worker() -> None:
        for _ in range(120):
            try:
                path.unlink(missing_ok=True)
                return
            except OSError:
                time.sleep(1)

    threading.Thread(target=worker, daemon=True).start()


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: str) -> dict[str, Any]:
    doc = _doc_or_404(doc_id)
    _cancel(doc_id)

    freed = 0
    freed += _unlink(Path(doc["media_path"]))
    web_path = doc.get("web_media_path") or ""
    if web_path:
        web_file = Path(web_path)
        if web_file != Path(doc["media_path"]):
            freed += _unlink(web_file)
    trimmed = EXPORT_DIR / f"{doc_id}_trimmed.mp4"
    if trimmed.exists():
        freed += _unlink(trimmed)

    store.delete_document(doc_id)
    return {"status": "deleted", "freed_bytes": freed}


@app.get("/api/documents/{doc_id}/media")
def get_media(doc_id: str, request: Request) -> Response:
    doc = _doc_or_404(doc_id)
    # media_path 为空说明原片还没传上来（字幕是从别处恢复的），
    # Path("") 会变成当前目录，不挡一下会当成目录去 stat，直接 500
    raw_path = doc.get("media_path") or ""
    if not raw_path:
        raise HTTPException(status_code=404, detail="还没上传原片")
    path = Path(raw_path)
    # 有手机可播版就发那一份，播放器不用再等原片
    web_path = doc.get("web_media_path") or ""
    if web_path and doc.get("web_status") == "ready":
        candidate = Path(web_path)
        if candidate.exists():
            path = candidate
    if not path.is_file():
        raise HTTPException(status_code=404, detail="原片文件不在了，重新上传一次")
    media_type = "video/mp4" if path.suffix.lower() in (".mp4", ".m4v") else "application/octet-stream"
    return _ranged_response(path, request, media_type)


@app.post("/api/documents/{doc_id}/subtitle")
async def upload_subtitle(doc_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    doc = _doc_or_404(doc_id)
    raw = await file.read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("utf-8-sig", errors="ignore")

    segments = parse_srt(text)
    if not segments:
        raise HTTPException(status_code=400, detail="字幕解析失败，请确认是 SRT 或 VTT 格式")

    duration = doc["duration"] or (segments[-1]["end"] if segments else 0.0)
    silences = detect_silences(segments, duration)
    store.update_document(
        doc_id,
        segments=segments,
        silences=silences,
        source="uploaded",
        status="ready",
        progress="字幕已上传",
        duration=duration,
    )
    return {"segments": len(segments), "silences": len(silences)}


@app.get("/api/documents/{doc_id}/subtitle.srt")
def download_subtitle(doc_id: str) -> Response:
    doc = _doc_or_404(doc_id)
    srt = segments_to_srt(doc["segments"])
    return Response(
        content=srt,
        media_type="application/x-subrip",
        headers={
            "Content-Disposition": f'attachment; filename="{doc["id"]}.srt"'
        },
    )


# --------------------------------------------------------------------------
# 手机可播版
#
# 不少纪录片是 HEVC（H.265）1080p/30Mbps：安卓微信和电脑 Chrome 常常直接放不了，
# 手机在 4G 下也带不动这个码率。
# 这里转一份 H.264 720p（约 1.8Mbps），播放器优先发这一份，原片照旧留在硬盘上。
# --------------------------------------------------------------------------

WEB_HEIGHT = 720
WEB_VIDEO_BITRATE = "1800k"
WEB_AUDIO_BITRATE = "128k"


def _run_web_transcode(doc_id: str, source: Path, target: Path, duration: float) -> None:
    err_log = target.with_suffix(".ffmpeg.log")
    cmd = [
        ffmpeg_exe(),
        "-hide_banner",
        "-loglevel", "error",
        "-y",
        "-i", str(source),
        "-vf", f"scale=-2:{WEB_HEIGHT}",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-maxrate", WEB_VIDEO_BITRATE,
        "-bufsize", "3600k",
        "-c:a", "aac",
        "-b:a", WEB_AUDIO_BITRATE,
        "-movflags", "+faststart",
        "-progress", "pipe:1",
        "-nostats",
        str(target),
    ]
    try:
        with err_log.open("w", encoding="utf-8") as errf:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=errf, text=True, errors="ignore"
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                if _is_cancelled(doc_id):
                    proc.kill()
                    proc.wait()
                    target.unlink(missing_ok=True)
                    return
                if not line.startswith("out_time_us="):
                    continue
                try:
                    micros = int(line.split("=", 1)[1].strip() or 0)
                except ValueError:
                    continue
                if duration > 0:
                    pct = min(99.0, micros / 1_000_000 / duration * 100)
                    store.update_document(doc_id, web_progress_pct=round(pct, 1))
            proc.wait()

        if proc.returncode != 0 or not target.exists():
            detail = ""
            if err_log.exists():
                detail = err_log.read_text(encoding="utf-8", errors="ignore")[-400:]
            store.update_document(
                doc_id, web_status="error", web_error=detail or "转码失败"
            )
            target.unlink(missing_ok=True)
            return

        store.update_document(
            doc_id,
            web_media_path=str(target),
            web_status="ready",
            web_progress_pct=100.0,
        )
    except Exception as exc:  # noqa: BLE001
        store.update_document(doc_id, web_status="error", web_error=str(exc))
        target.unlink(missing_ok=True)
    finally:
        err_log.unlink(missing_ok=True)


@app.post("/api/documents/{doc_id}/web-version")
def create_web_version(doc_id: str) -> dict[str, Any]:
    doc = _doc_or_404(doc_id)
    if doc.get("web_status") == "processing":
        return {"status": "processing", "reused": False}

    source = Path(doc["media_path"])
    if not source.exists():
        raise HTTPException(status_code=404, detail="媒体文件缺失")

    info = probe_video(source)
    # 本来就是 H.264 且不高于 720p，手机能直接播，不用白转一遍
    if info["codec"] == "h264" and info["height"] and info["height"] <= WEB_HEIGHT:
        store.update_document(
            doc_id,
            web_media_path=str(source),
            web_status="ready",
            web_progress_pct=100.0,
        )
        return {"status": "ready", "reused": True}

    target = MEDIA_DIR / f"{doc_id}_web.mp4"
    store.update_document(
        doc_id, web_status="processing", web_error="", web_progress_pct=0.0
    )
    thread = threading.Thread(
        target=_run_web_transcode,
        args=(doc_id, source, target, doc.get("duration") or info["duration"]),
        daemon=True,
    )
    thread.start()
    return {"status": "processing", "reused": False}


# --------------------------------------------------------------------------
# 练习
# --------------------------------------------------------------------------

@app.post("/api/documents/{doc_id}/practice")
def create_practice(
    doc_id: str,
    start: float = 0.0,
    end: float = 0.0,
    ratio: float = 0.25,
    seed: int = 0,
) -> dict[str, Any]:
    doc = _doc_or_404(doc_id)
    if doc["status"] != "ready":
        raise HTTPException(status_code=409, detail="字幕还没准备好")

    end = end or doc["duration"] or 0.0
    practice = make_cloze(doc["segments"], start, end, ratio, seed)

    # 答案不下发给前端，只发空格位置和句子结构
    safe_blanks = [
        {"index": b["index"], "start": b["start"], "end": b["end"]} for b in practice["blanks"]
    ]
    return {
        "sentences": practice["sentences"],
        "blanks": safe_blanks,
        "total_words": practice["total_words"],
    }


@app.post("/api/documents/{doc_id}/practice/grade")
def grade_practice(doc_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    doc = _doc_or_404(doc_id)
    start = float(payload.get("start", 0.0))
    end = float(payload.get("end", 0.0)) or doc["duration"] or 0.0
    ratio = float(payload.get("ratio", 0.25))
    seed = int(payload.get("seed", 0))

    # 用同样的种子重新生成题目，保证答案一致
    practice = make_cloze(doc["segments"], start, end, ratio, seed)
    answers = payload.get("answers", {}) or {}
    result = grade_cloze(practice["blanks"], answers)

    _sync_wordbook(doc_id, practice, result)
    return result


def _sync_wordbook(doc_id: str, practice: dict[str, Any], result: dict[str, Any]) -> None:
    """判完分顺手更新生词本：写错/漏写的收进来，答对的标为已掌握。"""
    sentences = {s["id"]: s["text"] for s in practice.get("sentences", [])}
    for blank in practice.get("blanks", []):
        word = blank["answer"].lower()
        status = next(
            (r["status"] for r in result["results"] if r["index"] == blank["index"]),
            None,
        )
        if status == "correct":
            store.set_word_mastered(doc_id, word, True)
        elif status in ("wrong", "missing"):
            store.add_miss(
                doc_id,
                word,
                sentences.get(blank.get("segment_id"), ""),
                blank.get("start", 0.0),
                blank.get("end", 0.0),
            )


# --------------------------------------------------------------------------
# 生词本
# --------------------------------------------------------------------------

@app.get("/api/documents/{doc_id}/wordbook")
def get_wordbook(doc_id: str) -> dict[str, Any]:
    _doc_or_404(doc_id)
    words = store.list_words(doc_id)
    return {
        "words": words,
        "pending": sum(1 for w in words if not w["mastered"]),
        "mastered": sum(1 for w in words if w["mastered"]),
    }


@app.post("/api/documents/{doc_id}/wordbook/mastered")
def update_wordbook(doc_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    _doc_or_404(doc_id)
    word = str(payload.get("word", "")).strip()
    if not word:
        raise HTTPException(status_code=400, detail="缺少 word")
    store.set_word_mastered(doc_id, word, bool(payload.get("mastered", True)))
    return {"status": "ok"}


@app.delete("/api/documents/{doc_id}/wordbook")
def clear_wordbook(doc_id: str) -> dict[str, Any]:
    _doc_or_404(doc_id)
    store.clear_words(doc_id)
    return {"status": "cleared"}


@app.post("/api/documents/{doc_id}/blind/grade")
def grade_blind_practice(doc_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    doc = _doc_or_404(doc_id)
    start = float(payload.get("start", 0.0))
    end = float(payload.get("end", 0.0)) or doc["duration"] or 0.0
    user_text = str(payload.get("text", ""))
    return grade_blind(doc["segments"], start, end, user_text)


# --------------------------------------------------------------------------
# 导出剪掉空镜的视频
# --------------------------------------------------------------------------

@app.post("/api/documents/{doc_id}/export")
def export_trimmed(doc_id: str, gap_threshold: float = SILENCE_GAP_SEC) -> dict[str, Any]:
    doc = _doc_or_404(doc_id)
    if doc["status"] != "ready":
        raise HTTPException(status_code=409, detail="字幕还没准备好")

    source = Path(doc["media_path"])
    if not source.exists():
        raise HTTPException(status_code=404, detail="媒体文件缺失")

    # 有手机可播版就用它，剪起来快很多
    web_path = doc.get("web_media_path") or ""
    if web_path and doc.get("web_status") == "ready":
        candidate = Path(web_path)
        if candidate.exists():
            source = candidate

    duration = doc["duration"] or 0.0
    silences = detect_silences(doc["segments"], duration, gap_threshold)

    # 保留区间 = 全片减去无语音段
    keep: list[tuple[float, float]] = []
    cursor = 0.0
    for s in silences:
        if s["start"] > cursor:
            keep.append((cursor, s["start"]))
        cursor = max(cursor, s["end"])
    if duration and cursor < duration:
        keep.append((cursor, duration))

    if not keep:
        raise HTTPException(status_code=400, detail="没有可保留的内容")

    output = EXPORT_DIR / f"{doc_id}_trimmed.mp4"
    expr = "+".join(
        f"between(t\\,{a:.3f}\\,{b:.3f})" for a, b in keep
    )
    cmd = [
        ffmpeg_exe(),
        "-hide_banner",
        "-loglevel", "error",
        "-y",
        "-i", str(source),
        "-filter_complex",
        f"[0:v]select='{expr}',setpts=N/FRAME_RATE/TB[v];"
        f"[0:a]aselect='{expr}',asetpts=N/SR/TB[a]",
        "-map", "[v]",
        "-map", "[a]",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-c:a", "aac",
        str(output),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, errors="ignore")
    if result.returncode != 0 or not output.exists():
        raise HTTPException(status_code=500, detail=f"导出失败: {result.stderr[-500:]}")

    removed = sum(s["end"] - s["start"] for s in silences)
    return {
        "filename": output.name,
        "url": f"/api/documents/{doc_id}/export/file",
        "removed_seconds": round(removed, 1),
        "keep_segments": len(keep),
    }


@app.get("/api/documents/{doc_id}/export/file")
def download_export(doc_id: str) -> FileResponse:
    output = EXPORT_DIR / f"{doc_id}_trimmed.mp4"
    if not output.exists():
        raise HTTPException(status_code=404, detail="导出文件不存在")
    return FileResponse(output, media_type="video/mp4", filename=output.name)


# --------------------------------------------------------------------------
# 静态页面
# --------------------------------------------------------------------------

@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def no_cache_for_static(request: Request, call_next):
    """前端改完刷新就能看到新版，别让浏览器拿旧的缓存糊弄。"""
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.middleware("http")
async def auth_gate(request: Request, call_next):
    """设了口令就要先验口令，没口令就当没这道门（本地开发照旧）。"""
    if not access_password():
        return await call_next(request)

    path = request.url.path
    if path in PUBLIC_PATHS or path.startswith("/static/"):
        return await call_next(request)

    if not verify_token(request.cookies.get(COOKIE_NAME)):
        if path.startswith("/api/"):
            return JSONResponse({"detail": "需要访问口令"}, status_code=401)
        return RedirectResponse("/")

    return await call_next(request)

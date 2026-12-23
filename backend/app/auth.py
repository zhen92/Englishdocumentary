"""访问口令：把服务器从公网暴露出去时，至少要有一道门。

没设 DOCDICT_PASSWORD 时整道门是开的，本地开发照旧；
设了之后所有接口都要带一个签名 Cookie，口令错就进不来。

签名用 HMAC-SHA256，密钥默认落在 data/secret.key，
这样重启服务、刷新页面都不用重新登录。
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time

from .config import DATA_DIR

COOKIE_NAME = "docdict_session"
TOKEN_TTL = 60 * 60 * 24 * 30  # 30 天
SECRET_FILE = DATA_DIR / "secret.key"
PASSWORD_FILE = DATA_DIR / "access.txt"

_secret_cache: bytes | None = None


def access_password() -> str:
    """当前设置的口令；空字符串表示没设口令。

    两种给法：环境变量 DOCDICT_PASSWORD，或者把口令写进 data/access.txt。
    环境变量优先，方便临时开一扇门。
    """
    env = os.environ.get("DOCDICT_PASSWORD", "").strip()
    if env:
        return env
    if PASSWORD_FILE.exists():
        try:
            return PASSWORD_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            return ""
    return ""


def _secret() -> bytes:
    global _secret_cache
    if _secret_cache is not None:
        return _secret_cache

    env = os.environ.get("DOCDICT_SECRET", "").strip()
    if env:
        _secret_cache = env.encode("utf-8")
        return _secret_cache

    if SECRET_FILE.exists():
        _secret_cache = SECRET_FILE.read_bytes()
        return _secret_cache

    key = secrets.token_bytes(32)
    SECRET_FILE.write_bytes(key)
    _secret_cache = key
    return key


def _sign(payload: str) -> str:
    return hmac.new(_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()


def make_token(ttl: int = TOKEN_TTL) -> str:
    payload = str(int(time.time()) + ttl)
    return f"{payload}.{_sign(payload)}"


def verify_token(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    payload, sig = token.rsplit(".", 1)
    if not hmac.compare_digest(sig, _sign(payload)):
        return False
    try:
        expires_at = int(payload)
    except ValueError:
        return False
    return time.time() < expires_at


def check_password(candidate: str) -> bool:
    """比对口令。没设口令时一律放行。"""
    expected = access_password()
    if not expected:
        return True
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))

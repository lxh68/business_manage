import base64
import hashlib
import hmac
import json
import threading
import time

from fastapi import Depends, HTTPException, Request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy.orm import Session

from .config import DEV_AUTH, SESSION_SECRET, SESSION_TTL, TICKET_REPLAY_TTL, TICKET_SECRET
from .database import get_db
from .models import User

COOKIE_NAME = "kulon_sj_session"
_serializer = URLSafeTimedSerializer(SESSION_SECRET, salt="kulon-sj-session")

# jti 一次性防重放（单实例内存缓存，TTL 5 分钟）
_replay_lock = threading.Lock()
_replay_cache: dict[str, float] = {}


class AuthError(HTTPException):
    def __init__(self, detail: str = "身份校验失败，请重新打开页面"):
        super().__init__(status_code=401, detail=detail)


def _b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def verify_ticket(ticket: str) -> dict:
    parts = (ticket or "").split(".")
    if len(parts) != 3:
        raise AuthError("票据格式不正确")
    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode()
    expected = hmac.new(TICKET_SECRET.encode(), signing_input, hashlib.sha256).digest()
    try:
        actual = _b64decode(sig_b64)
    except Exception:
        raise AuthError("票据签名无效")
    if not hmac.compare_digest(expected, actual):
        raise AuthError("票据签名无效")

    try:
        payload = json.loads(_b64decode(payload_b64).decode("utf-8"))
    except Exception:
        raise AuthError("票据内容无法解析")

    if payload.get("iss") != "kulontool" or payload.get("aud") != "opportunity":
        raise AuthError("票据签发方不匹配")
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or exp <= time.time():
        raise AuthError("票据已过期，请重新打开页面")
    iat = payload.get("iat")
    if isinstance(iat, (int, float)) and iat > time.time() + 60:
        raise AuthError("票据签发时间异常")
    sub = (payload.get("sub") or "").strip().lower()
    if not sub:
        raise AuthError("票据缺少账号")

    jti = payload.get("jti") or f"{sub}:{exp}"
    now = time.time()
    with _replay_lock:
        for key, expires in list(_replay_cache.items()):
            if expires <= now:
                _replay_cache.pop(key, None)
        if jti in _replay_cache:
            raise AuthError("票据已使用，请重新打开页面")
        # 长效联调票据只锁定 5 分钟，生产 5 分钟票据等价于一次性
        _replay_cache[jti] = min(exp, now + TICKET_REPLAY_TTL)

    payload["sub"] = sub
    return payload


def issue_session(claims: dict) -> str:
    return _serializer.dumps({
        "sub": claims["sub"],
        "name": claims.get("name") or claims["sub"],
        "region": claims.get("region") or "",
    })


def read_session(token: str) -> dict | None:
    try:
        return _serializer.loads(token, max_age=SESSION_TTL)
    except (SignatureExpired, BadSignature):
        return None


def identity_from_request(request: Request) -> dict:
    ticket = request.query_params.get("ticket")
    if ticket:
        return verify_ticket(ticket)

    # 本机联调时 dev_user 优先于会话 Cookie，便于在多个角色间切换
    if DEV_AUTH and request.client and request.client.host in ("127.0.0.1", "::1"):
        dev = request.query_params.get("dev_user") or request.headers.get("X-Dev-User")
        if dev:
            return {"sub": dev.strip().lower(), "name": dev.strip(), "region": ""}

    token = request.cookies.get(COOKIE_NAME)
    if token:
        data = read_session(token)
        if data:
            return data

    raise AuthError("未登录或票据已失效，请从 KulonTool 重新打开")


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    claims = identity_from_request(request)
    user = db.query(User).filter(User.username == claims["sub"]).first()
    if not user or user.status != "active":
        raise HTTPException(status_code=403, detail="请联系管理员分配商机权限")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可操作")
    return user


def permissions_for(role: str) -> list[str]:
    common = ["customer.view", "opp.create", "opp.evidence", "opp.advance", "opp.pool", "opp.delete"]
    if role == "admin":
        return ["customer.view.all", "opp.view.all"]
    if role == "leader":
        return common + ["customer.view.team", "customer.dispatch", "customer.transfer",
                         "opp.view.team", "opp.view.mine"]
    return common + ["customer.view.own", "customer.transfer", "opp.view.mine"]


def menus_for(role: str) -> list[str]:
    return ["customers", "follow", "users"] if role == "admin" else ["customers", "follow"]

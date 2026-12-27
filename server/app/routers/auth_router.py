import hmac

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..auth import (
    COOKIE_NAME,
    SESSION_TTL,
    current_user,
    identity_from_request,
    issue_session,
    menus_for,
    permissions_for,
)
from ..config import ADMIN_PASSWORD, ADMIN_USERNAME, SESSION_COOKIE_SECURE, STAGES, TIERS
from ..database import get_db
from ..models import Team, User
from ..serializers import team_payload, user_payload

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _visible_users(db: Session, user: User) -> list[User]:
    q = db.query(User)
    if user.role == "admin":
        pass
    elif user.role == "leader":
        q = q.filter(User.team_id == user.team_id)
    else:
        q = q.filter(User.id == user.id)
    return q.order_by(User.id).all()


@router.api_route("/context", methods=["GET", "POST"])
def context(request: Request, response: Response, db: Session = Depends(get_db)):
    claims = identity_from_request(request)

    token = issue_session(claims)
    response.set_cookie(
        COOKIE_NAME, token, max_age=SESSION_TTL, httponly=True, samesite="lax",
        secure=SESSION_COOKIE_SECURE, path="/"
    )

    user = db.query(User).filter(User.username == claims["sub"]).first()
    if not user or user.status != "active":
        raise HTTPException(status_code=403, detail="请联系管理员分配商机权限")

    teams = db.query(Team)
    if user.role == "admin":
        teams = teams.all()
    elif user.team_id:
        teams = teams.filter(Team.id == user.team_id).all()
    else:
        teams = []

    return {
        "user": user_payload(user),
        "permissions": permissions_for(user.role),
        "menus": menus_for(user.role),
        "users": [user_payload(u) for u in _visible_users(db, user)],
        "teams": [team_payload(t) for t in teams],
        "stages": STAGES,
        "tiers": TIERS,
    }


class AdminLoginIn(BaseModel):
    username: str
    password: str


@router.post("/admin-login")
def admin_login(body: AdminLoginIn, response: Response, db: Session = Depends(get_db)):
    """管理员后台独立登录（KulonTool 不参与、不内嵌）。"""
    if not ADMIN_PASSWORD:
        raise HTTPException(status_code=400, detail="管理员登录未启用，请配置 KULON_ADMIN_PASSWORD")
    if (body.username or "").strip().lower() != ADMIN_USERNAME:
        raise HTTPException(status_code=401, detail="账号或密码错误")
    if not hmac.compare_digest(body.password or "", ADMIN_PASSWORD):
        raise HTTPException(status_code=401, detail="账号或密码错误")

    user = db.query(User).filter(User.username == ADMIN_USERNAME).first()
    if not user or user.role != "admin" or user.status != "active":
        raise HTTPException(status_code=403, detail="管理员账号不可用")

    token = issue_session({"sub": user.username, "name": user.name, "region": ""})
    response.set_cookie(
        COOKIE_NAME, token, max_age=SESSION_TTL, httponly=True, samesite="lax",
        secure=SESSION_COOKIE_SECURE, path="/"
    )
    return {"ok": True, "user": user_payload(user)}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {
        "user": user_payload(user),
        "permissions": permissions_for(user.role),
        "menus": menus_for(user.role),
    }


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}

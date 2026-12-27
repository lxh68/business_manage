import re

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..database import get_db
from ..models import Customer, Opportunity, Staff, Team, User
from ..schemas import (StaffIn, StaffUpdateIn, TeamCreateIn, TeamUpdateIn,
                       UserCreateIn, UserUpdateIn)
from ..serializers import staff_payload, team_payload, user_payload
from ..utils import audit, now_iso

router = APIRouter(prefix="/api", tags=["users"])

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{1,63}$")
ROLES = {"admin", "leader", "member"}


def _assign_leader_team(db: Session, user: User):
    if user.role != "leader":
        return
    team = db.get(Team, user.team_id) if user.team_id else None
    if team:
        team.leader_id = user.id


@router.get("/users")
def list_users(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    from sqlalchemy import func

    users = db.query(User).order_by(User.id).all()
    teams = db.query(Team).order_by(Team.id).all()
    total = dict(db.query(Opportunity.owner_id, func.count(Opportunity.id))
                 .group_by(Opportunity.owner_id).all())
    won = dict(db.query(Opportunity.owner_id, func.count(Opportunity.id))
               .filter(Opportunity.stage == "客户付款")
               .group_by(Opportunity.owner_id).all())
    amount = dict(db.query(Opportunity.owner_id, func.sum(Opportunity.amount))
                  .filter(Opportunity.stage == "客户付款")
                  .group_by(Opportunity.owner_id).all())
    out = []
    for u in users:
        item = user_payload(u)
        item["oppTotal"] = int(total.get(u.id) or 0)
        item["oppWon"] = int(won.get(u.id) or 0)
        item["wonAmount"] = round(float(amount.get(u.id) or 0), 2)
        out.append(item)
    return {"users": out, "teams": [team_payload(t) for t in teams]}


@router.get("/staff")
def list_staff(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    """人员档案（在职/离职），账号可复用；用于业绩归属与业务员档案展示。"""
    rows = db.query(Staff).order_by(Staff.joined_at.desc(), Staff.id.desc()).all()
    return {"staff": [staff_payload(s) for s in rows]}


@router.post("/staff")
def create_staff(body: StaffIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    name = (body.name or "").strip()
    account = (body.account or "").strip().lower()
    if not name or not account:
        raise HTTPException(status_code=400, detail="姓名与账号不能为空")
    row = Staff(name=name, account=account, region=(body.region or "").strip(),
                joined_at=(body.joinedAt or "").strip()[:10],
                left_at=(body.leftAt or "").strip()[:10])
    db.add(row)
    db.commit()
    audit(db, admin.username, "staff.create", account, "", f"{name}/{body.region}")
    return staff_payload(row)


@router.put("/staff/{sid}")
def update_staff(sid: int, body: StaffUpdateIn, admin: User = Depends(require_admin),
                 db: Session = Depends(get_db)):
    row = db.get(Staff, sid)
    if not row:
        raise HTTPException(status_code=404, detail="人员档案不存在")
    if body.name is not None:
        row.name = body.name.strip() or row.name
    if body.account is not None:
        row.account = body.account.strip().lower() or row.account
    if body.region is not None:
        row.region = body.region.strip()
    if body.joinedAt is not None:
        row.joined_at = body.joinedAt.strip()[:10]
    if body.leftAt is not None:
        row.left_at = body.leftAt.strip()[:10]
    db.commit()
    audit(db, admin.username, "staff.update", row.account, "", row.name)
    return staff_payload(row)


@router.post("/users")
def create_user(body: UserCreateIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    username = (body.username or "").strip().lower()
    if not USERNAME_RE.match(username):
        raise HTTPException(status_code=400, detail="账号需为小写字母/数字/._-，2-64 位")
    if db.query(User).filter(User.username == username).first():
        raise HTTPException(status_code=400, detail="该 KulonTool 账号已存在映射")
    if body.role not in ROLES:
        raise HTTPException(status_code=400, detail="角色不合法")
    if body.status not in ("active", "disabled"):
        raise HTTPException(status_code=400, detail="状态不合法")
    if body.teamId and not db.get(Team, body.teamId):
        raise HTTPException(status_code=400, detail="所属组不存在")
    user = User(
        username=username,
        name=(body.name or username).strip(),
        english_name=(body.englishName or "").strip()[:60],
        email=(body.email or "").strip().lower()[:160],
        role=body.role,
        region=(body.region or "").strip(),
        department=(body.department or "未分配").strip()[:40] or "未分配",
        team_id=body.teamId,
        status=body.status,
        joined_at=(body.joinedAt or "").strip()[:10],
        updated_at=now_iso(),
    )
    db.add(user)
    db.flush()
    _assign_leader_team(db, user)
    audit(db, admin.username, "user.create", username, "", f"{body.role}/{body.teamId}")
    db.commit()
    return user_payload(user)


@router.put("/users/{uid}")
def update_user(uid: int, body: UserUpdateIn, admin: User = Depends(require_admin),
                db: Session = Depends(get_db)):
    user = db.get(User, uid)
    if not user:
        raise HTTPException(status_code=404, detail="账号不存在")
    if body.role is not None and body.role not in ROLES:
        raise HTTPException(status_code=400, detail="角色不合法")
    if body.status is not None and body.status not in ("active", "disabled"):
        raise HTTPException(status_code=400, detail="状态不合法")
    if user.username == admin.username and body.status == "disabled":
        raise HTTPException(status_code=400, detail="不能停用当前管理员账号")
    before = f"{user.username}/{user.role}/{user.team_id}/{user.status}"
    if body.username is not None:
        new_name = (body.username or "").strip().lower()
        if new_name != user.username:
            if not USERNAME_RE.match(new_name):
                raise HTTPException(status_code=400, detail="账号需为小写字母/数字/._-，2-64 位")
            if db.query(User).filter(User.username == new_name).first():
                raise HTTPException(status_code=400, detail="该 KulonTool 账号已被占用")
            user.username = new_name
    if body.name is not None:
        user.name = body.name.strip() or user.name
    if body.englishName is not None:
        user.english_name = body.englishName.strip()[:60]
    if body.email is not None:
        user.email = body.email.strip().lower()[:160]
    if body.fumengCtId is not None:
        user.fumeng_ct_id = body.fumengCtId.strip()[:40]
    if body.fumengDeptKey is not None:
        user.fumeng_dept_key = body.fumengDeptKey.strip()[:40]
    if body.role is not None:
        user.role = body.role
    if body.region is not None:
        user.region = body.region.strip()
    if body.groupName is not None:
        user.group_name = body.groupName.strip()[:60]
    if body.department is not None:
        user.department = body.department.strip()[:40] or "未分配"
    if "teamId" in body.model_fields_set:
        if body.teamId and not db.get(Team, body.teamId):
            raise HTTPException(status_code=400, detail="所属组不存在")
        user.team_id = body.teamId
    if body.status is not None:
        user.status = body.status
    if body.joinedAt is not None:
        user.joined_at = (body.joinedAt or "").strip()[:10]
    if body.leftAt is not None:
        user.left_at = (body.leftAt or "").strip()[:10]
    user.updated_at = now_iso()
    _assign_leader_team(db, user)
    audit(db, admin.username, "user.update", user.username, before,
          f"{user.role}/{user.team_id}/{user.status}")
    db.commit()
    return user_payload(user)


@router.delete("/users/{uid}")
def delete_user(uid: int, transferTo: int | None = None,
                admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """删除账号：名下有客户/商机时必须先指定接收人（transferTo），避免数据丢失。"""
    user = db.get(User, uid)
    if not user:
        raise HTTPException(status_code=404, detail="账号不存在")
    if user.id == admin.id:
        raise HTTPException(status_code=400, detail="不能删除当前登录账号")
    if user.role == "admin":
        others = db.query(User).filter(User.role == "admin", User.status == "active",
                                       User.id != uid).count()
        if others == 0:
            raise HTTPException(status_code=400, detail="至少要保留一个可用的管理员账号")

    customers = db.query(Customer).filter(Customer.owner_id == uid).count()
    opps = db.query(Opportunity).filter(Opportunity.owner_id == uid).count()
    if customers or opps:
        if not transferTo:
            raise HTTPException(
                status_code=400,
                detail=f"该账号名下有 {customers} 个客户、{opps} 个商机，请先选择接收人（transferTo）再删除")
        target = db.get(User, transferTo)
        if not target or target.id == uid:
            raise HTTPException(status_code=400, detail="接收人不存在或与待删除账号相同")
        db.query(Customer).filter(Customer.owner_id == uid).update(
            {"owner_id": target.id, "team_id": target.team_id}, synchronize_session=False)
        db.query(Opportunity).filter(Opportunity.owner_id == uid).update(
            {"owner_id": target.id, "updated_at": now_iso()}, synchronize_session=False)

    for team in db.query(Team).filter(Team.leader_id == uid).all():
        team.leader_id = None
    before = f"{user.username}/{user.name}/{user.role}/{customers}客户/{opps}商机"
    db.delete(user)
    audit(db, admin.username, "user.delete", before, "", f"transferTo={transferTo or ''}")
    db.commit()
    return {"ok": True, "transferred": {"customers": customers, "opportunities": opps,
                                        "to": transferTo or None}}


@router.get("/teams")
def list_teams(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [team_payload(t) for t in db.query(Team).order_by(Team.id).all()]


@router.post("/teams")
def create_team(body: TeamCreateIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    name = (body.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="组名不能为空")
    leader = None
    if body.leaderUsername:
        leader = db.query(User).filter(User.username == body.leaderUsername.strip().lower()).first()
        if not leader:
            raise HTTPException(status_code=400, detail="组长账号不存在")
        if leader.role != "leader":
            raise HTTPException(status_code=400, detail="该账号角色不是组长")
    team = Team(name=name, region=(body.region or "").strip()[:60],
                leader_id=leader.id if leader else None, status="active")
    db.add(team)
    db.flush()
    if leader:
        leader.team_id = team.id
    audit(db, admin.username, "team.create", name, "", str(team.id))
    db.commit()
    return team_payload(team)


@router.put("/teams/{tid}")
def update_team(tid: int, body: TeamUpdateIn, admin: User = Depends(require_admin),
                db: Session = Depends(get_db)):
    team = db.get(Team, tid)
    if not team:
        raise HTTPException(status_code=404, detail="组不存在")
    before = f"{team.name}/{team.region or ''}/{team.leader_id or ''}"
    if body.name is not None:
        name = body.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="组名不能为空")
        team.name = name
    if body.region is not None:
        team.region = body.region.strip()[:60]
    if body.leaderUsername is not None:
        leader = None
        if body.leaderUsername.strip():
            leader = (db.query(User)
                      .filter(User.username == body.leaderUsername.strip().lower()).first())
            if not leader:
                raise HTTPException(status_code=400, detail="组长账号不存在")
            if leader.role != "leader":
                raise HTTPException(status_code=400, detail="该账号角色不是组长")
            leader.team_id = team.id
        team.leader_id = leader.id if leader else None
    audit(db, admin.username, "team.update", team.name, before,
          f"{team.name}/{team.region or ''}/{team.leader_id or ''}")
    db.commit()
    return team_payload(team)

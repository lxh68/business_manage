"""孚盟数据接口：商品下拉、枚举字典、同步状态与管理端同步动作。"""
import json

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..auth import current_user, require_admin
from ..config import FUMENG_ENABLED, FUMENG_MAIL_DB
from ..database import get_db
from ..models import Customer, FumengCustomer, FumengDict, FumengProduct, User
from ..services import fumeng_openapi

router = APIRouter(prefix="/api/fumeng", tags=["fumeng"])
admin_router = APIRouter(prefix="/api/admin/fumeng", tags=["fumeng-admin"])


@router.get("/status")
def fumeng_status(_: User = Depends(current_user), db: Session = Depends(get_db)):
    total = db.query(User).filter(User.role == "member", User.status == "active").count()
    bound = db.query(User).filter(User.fumeng_ct_id != "", User.fumeng_ct_id.isnot(None)).count()
    last = db.query(FumengProduct).first()
    return {
        "enabled": FUMENG_ENABLED,
        "mailDb": str(FUMENG_MAIL_DB),
        "mailDbExists": FUMENG_MAIL_DB.exists(),
        "products": db.query(FumengProduct).count(),
        "dictEntries": db.query(FumengDict).count(),
        "boundUsers": bound,
        "activeMembers": total,
        "syncedAt": last.synced_at if last else "",
    }


@router.get("/products")
def search_products(q: str = "", limit: int = Query(20, ge=1, le=50),
                    _: User = Depends(current_user), db: Session = Depends(get_db)):
    query = db.query(FumengProduct)
    keyword = (q or "").strip()
    if keyword:
        like = f"%{keyword}%"
        query = query.filter(or_(FumengProduct.spu_code.like(like),
                                 FumengProduct.spu_name.like(like),
                                 FumengProduct.en_name.like(like)))
    rows = query.order_by(FumengProduct.spu_code.desc()).limit(limit).all()
    out = []
    for p in rows:
        raw = {}
        if p.raw:
            try:
                raw = json.loads(p.raw)
            except ValueError:
                raw = {}
        out.append({
            "spuId": p.spu_id,
            "spuCode": p.spu_code or "",
            "spuName": p.spu_name or "",
            "enName": p.en_name or "",
            "unit": p.unit or "",
            "unitName": (raw.get("_convert") or {}).get("unit") or "个(pc)",
            "salePrice": p.sale_price or raw.get("recentSalesPriceUsd") or "",
            # 下单明细需要的商品档案属性（界面「产品名称/品牌/型号/HS Code/箱规」等）
            "productName": raw.get("customstr1") or raw.get("hsName") or p.spu_name or "",
            "spec": raw.get("spuSpec") or "",
            "hsCode": raw.get("hsCode") or "",
            "category": raw.get("category") or "",
            "unitGW": raw.get("unitGW") or 0,
            "unitNW": raw.get("unitNW") or 0,
            "unitVol": raw.get("unitVol") or 0,
            "unitQty": raw.get("unitQty") or 0,
            "grossPer": raw.get("customdecimal2") or 0,
            "volumePer": raw.get("customdecimal1") or 0,
        })
    return out


@router.get("/products/search")
def search_products_page(q: str = "", limit: int = Query(50, ge=1, le=200),
                         offset: int = Query(0, ge=0),
                         _: User = Depends(current_user), db: Session = Depends(get_db)):
    """商品检索（带总数、分页）：订单表单的下拉选择用，覆盖全部 10831 条商品档案。"""
    query = db.query(FumengProduct)
    keyword = (q or "").strip()
    if keyword:
        like = f"%{keyword}%"
        query = query.filter(or_(FumengProduct.spu_code.like(like),
                                 FumengProduct.spu_name.like(like),
                                 FumengProduct.en_name.like(like)))
    total = query.count()
    rows = query.order_by(FumengProduct.spu_code.desc()).offset(offset).limit(limit).all()
    items = []
    for p in rows:
        raw = {}
        if p.raw:
            try:
                raw = json.loads(p.raw)
            except ValueError:
                raw = {}
        items.append({
            "spuId": p.spu_id,
            "spuCode": p.spu_code or "",
            "spuName": p.spu_name or "",
            "enName": p.en_name or "",
            "unit": p.unit or "",
            "unitName": (raw.get("_convert") or {}).get("unit") or "个(pc)",
            "salePrice": p.sale_price or raw.get("recentSalesPriceUsd") or "",
            "productName": raw.get("customstr1") or raw.get("hsName") or p.spu_name or "",
            "spec": raw.get("spuSpec") or "",
            "hsCode": raw.get("hsCode") or "",
            "category": raw.get("category") or "",
            "unitGW": raw.get("unitGW") or 0,
            "unitNW": raw.get("unitNW") or 0,
            "unitVol": raw.get("unitVol") or 0,
            "unitQty": raw.get("unitQty") or 0,
            "grossPer": raw.get("customdecimal2") or 0,
            "volumePer": raw.get("customdecimal1") or 0,
        })
    return {"total": total, "offset": offset, "items": items}


@router.get("/customers/search")
def search_customers(kw: str = "", size: int = Query(30, ge=1, le=100),
                     _: User = Depends(current_user), db: Session = Depends(get_db)):
    """客户名称搜索：优先查本地全量孚盟客户档案（3800+），没有再查我方客户表/孚盟接口。"""
    keyword = (kw or "").strip()
    q = db.query(FumengCustomer)
    if keyword:
        like = f"%{keyword}%"
        q = q.filter(or_(FumengCustomer.cust_name.like(like),
                         FumengCustomer.cust_code.like(like),
                         FumengCustomer.mail.like(like)))
    rows = q.order_by(FumengCustomer.cust_name).limit(size).all()
    if rows:
        return [{
            "custId": c.cust_id,
            "custName": c.cust_name or "",
            "custCode": c.cust_code or "",
            "countryName": c.country_name or "",
            "countryId": c.country_id or 0,
            "email": c.mail or "",
        } for c in rows]

    query = db.query(Customer).filter(Customer.external_id != "")
    if keyword:
        like = f"%{keyword}%"
        query = query.filter(or_(Customer.company.like(like),
                                 Customer.fumeng_cust_code.like(like),
                                 Customer.email.like(like)))
    rows = query.order_by(Customer.company).limit(size * 2).all()
    if rows:
        countries = {r.label: r.code for r in
                     db.query(FumengDict).filter(FumengDict.kind == "country").all()}
        out, seen = [], set()
        for c in rows:
            if c.external_id in seen:
                continue
            seen.add(c.external_id)
            code = countries.get(c.country or "")
            out.append({
                "custId": c.external_id,
                "custName": c.company or "",
                "custCode": c.fumeng_cust_code or "",
                "countryName": c.country or "",
                "countryId": int(code) if code and str(code).isdigit() else 0,
                "email": c.email or "",
            })
            if len(out) >= size:
                break
        return out
    try:
        return fumeng_openapi.search_customers(kw, size)
    except fumeng_openapi.FumengError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/customer")
def customer_profile(custId: str = "", _: User = Depends(current_user),
                     db: Session = Depends(get_db)):
    """按客户ID取下单表头字段：优先本地全量客户档案，其次我方客户表，最后才查孚盟。"""
    key = (custId or "").strip()
    arc = db.get(FumengCustomer, key) if key else None
    if arc:
        return {
            "custId": key,
            "custName": arc.cust_name or "",
            "custCode": arc.cust_code or "",
            "custShortName": arc.cust_short or "",
            "countryId": arc.country_id or 0,
            "countryName": arc.country_name or "",
            "countryCode": "",
            "contId": "",
            "contName": arc.cont_name or "",
            "mailAddress": arc.mail or "",
            "custAddr": "",
            "ownerCtId": arc.owner_ct or "",
        }
    local = db.query(Customer).filter(Customer.external_id == key).first() if key else None
    if local and (local.fumeng_cust_code or local.company):
        country_id = 0
        if local.country:
            hit = (db.query(FumengDict)
                   .filter(FumengDict.kind == "country", FumengDict.label == local.country)
                   .first())
            if hit and str(hit.code).isdigit():
                country_id = int(hit.code)
        return {
            "custId": key,
            "custName": local.company or "",
            "custCode": local.fumeng_cust_code or "",
            "custShortName": local.fumeng_cust_short or "",
            "countryId": country_id,
            "countryName": local.country or "",
            "countryCode": "",
            "contId": "",
            "contName": local.contact or "",
            "mailAddress": local.email or "",
            "custAddr": "",
            "ownerCtId": "",
        }
    try:
        return fumeng_openapi.customer_profile(custId)
    except fumeng_openapi.FumengError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/rates")
def exchange_rates(_: User = Depends(current_user)):
    """美元汇率 / 本币汇率（取最近订单，缓存 10 分钟）。"""
    try:
        return fumeng_openapi.exchange_rates()
    except fumeng_openapi.FumengError:
        return {}


@router.get("/dict")
def dict_list(kind: str, _: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = (db.query(FumengDict)
            .filter(FumengDict.kind == kind.strip())
            .order_by(FumengDict.code).all())
    return [{"code": r.code, "label": r.label or ""} for r in rows]


@admin_router.post("/sync-products")
def sync_products(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        return fumeng_openapi.sync_products(db)
    except fumeng_openapi.FumengError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/customers")
def search_customers(q: str = "", limit: int = Query(20, ge=1, le=50),
                     _: User = Depends(current_user)):
    """客户档案检索：按客户名称 / 邮箱 / 客户编号模糊匹配，返回孚盟客户ID。"""
    try:
        rows = fumeng_openapi.customers()
    except fumeng_openapi.FumengError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    keyword = (q or "").strip().lower()
    out = []
    for row in rows:
        name = str(row.get("custName") or "")
        mail = str(row.get("mailAddress") or "")
        code = str(row.get("billCode") or "")
        if keyword and keyword not in name.lower() and keyword not in mail.lower() \
                and keyword not in code.lower():
            continue
        out.append({
            "custId": fumeng_openapi.cust_id_of(row),
            "custCode": code,
            "custName": name,
            "email": mail,
            "country": str((row.get("_convert") or {}).get("countryid") or ""),
        })
        if len(out) >= limit:
            break
    return out


@admin_router.post("/fill-custid")
def fill_cust_id(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    """给缺孚盟客户档案ID的我方客户补齐 external_id（邮箱 → 公司名）。"""
    try:
        return fumeng_openapi.sync_customer_ids(db)
    except fumeng_openapi.FumengError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@admin_router.post("/sync-people")
def sync_people(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        return fumeng_openapi.sync_dict_and_people(db)
    except fumeng_openapi.FumengError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

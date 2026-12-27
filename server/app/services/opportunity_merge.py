"""手动合并商机：同一业务员名下、同公司/同域名的多张商机卡合并成一张。

客户卡不再自动合并（不同 WhatsApp 号 / 不同联系人各建一张卡），
需要合并时由业务员在商机详情页手动选择；合并记录保留 30 天，可撤销。
"""
import json
from datetime import datetime, timezone

from ..models import (AiJudgement, AiWatermark, Customer, CustomerIdentity,
                      CustomerWhatsappNumber, Opportunity, OpportunityEvidence,
                      OpportunityLog, OpportunityMerge)
from ..utils import audit, now_iso
from . import customer_pipeline

MERGE_TTL_DAYS = 30
FILL_FIELDS = ["external_id", "country", "area", "industry", "industry_key", "contact",
               "email", "phone", "website", "cust_addr", "linkedin", "source",
               "fumeng_cust_code", "fumeng_cust_short", "customer_kind"]


def _company_key(name: str) -> str:
    return (name or "").strip().lower()


def _domain(email: str) -> str:
    return customer_pipeline.mail_domain((email or "").strip().lower())


def same_company(a: Customer, b: Customer) -> bool:
    """同公司判定：公司名一致 / 同一孚盟 custId / 同一非公共邮箱域名。"""
    ka, kb = _company_key(a.company), _company_key(b.company)
    if ka and ka == kb:
        return True
    ca, cb = (a.external_id or "").strip(), (b.external_id or "").strip()
    if ca and ca == cb:
        return True
    da, db_ = _domain(a.email), _domain(b.email)
    return bool(da and da == db_)


def _within_ttl(created_at: str) -> bool:
    try:
        dt = datetime.fromisoformat((created_at or "").replace("Z", "+00:00"))
    except ValueError:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - dt).days <= MERGE_TTL_DAYS


def merge(db, user, target_id: int, source_ids: list[int], reason: str = "") -> dict:
    """把 source_ids 商机卡并入 target_id：客户合并成一条、号码并入多号码表、卡片留一张。"""
    target = db.get(Opportunity, target_id)
    if not target or target.customer.is_deleted:
        raise ValueError("商机不存在")
    if target.owner_id != user.id:
        raise ValueError("只能合并自己名下的商机")
    if target.status == "pool":
        raise ValueError("丢单池中的商机不可合并")
    ids = sorted({int(x) for x in source_ids if int(x) != int(target_id)})
    if not ids:
        raise ValueError("请选择要合并的商机")
    tc = target.customer
    sources = []
    for sid in ids:
        o = db.get(Opportunity, sid)
        if not o or o.customer.is_deleted:
            raise ValueError(f"商机 #{sid} 不存在")
        if o.owner_id != user.id:
            raise ValueError(f"商机 #{sid} 不是你名下的卡，不能合并")
        if o.status == "pool":
            raise ValueError(f"商机 #{sid} 在丢单池，不能合并")
        if not same_company(tc, o.customer):
            raise ValueError(f"商机 #{sid}（{o.customer.company}）与当前卡不是同一公司/域名")
        sources.append(o)

    now = now_iso()
    payload = {"sources": [], "logs": [], "evidence": [], "judgements": [],
               "numbers": [], "numbers_created": [], "identities": [],
               "filled": {}, "watermark": None}
    target_tails = {x.wa_tail for x in db.query(CustomerWhatsappNumber)
                    .filter(CustomerWhatsappNumber.customer_id == tc.id).all()}

    for src in sources:
        sc = src.customer
        # 档案字段：当前卡为空的，用被并卡的补上（撤销时还原为空）
        for f in FILL_FIELDS:
            if not (getattr(tc, f) or "").strip() and (getattr(sc, f) or "").strip():
                if f not in payload["filled"]:
                    payload["filled"][f] = getattr(tc, f) or ""
                setattr(tc, f, getattr(sc, f))
        # 号码并入多号码表（同号不重复）
        for val in (sc.whatsapp, sc.phone):
            d = customer_pipeline.digits(val)
            if d and 7 <= len(d) <= 15 and d[-9:] not in target_tails:
                row = customer_pipeline.add_wa_number(db, tc, val, display_name=sc.contact or "")
                target_tails.add(d[-9:])
                if row is not None and row.id:
                    payload["numbers_created"].append(row.id)
        for row in db.query(CustomerWhatsappNumber).filter(
                CustomerWhatsappNumber.customer_id == sc.id).all():
            if row.wa_tail in target_tails:
                continue
            row.customer_id = tc.id
            target_tails.add(row.wa_tail)
            payload["numbers"].append([row.id, tc.id, sc.id])
        # 身份映射
        for ident in db.query(CustomerIdentity).filter(
                CustomerIdentity.customer_id == sc.id).all():
            dup = (db.query(CustomerIdentity)
                   .filter(CustomerIdentity.customer_id == tc.id,
                           CustomerIdentity.kind == ident.kind,
                           CustomerIdentity.value == ident.value).first())
            if dup:
                continue
            ident.customer_id = tc.id
            payload["identities"].append([ident.id, tc.id, sc.id])
        # 操作留痕 / 证据 / AI 判定
        for lg in db.query(OpportunityLog).filter(
                OpportunityLog.opportunity_id == src.id).all():
            lg.opportunity_id = target.id
            lg.text = f"[合并自商机#{src.id}] {(lg.text or '')}"[:2000]
            payload["logs"].append([lg.id, target.id, src.id])
        for ev in db.query(OpportunityEvidence).filter(
                OpportunityEvidence.opportunity_id == src.id).all():
            ev.opportunity_id = target.id
            payload["evidence"].append([ev.id, target.id, src.id])
        for j in db.query(AiJudgement).filter(
                (AiJudgement.opportunity_id == src.id)
                | (AiJudgement.customer_id == sc.id)).all():
            moved = []
            if j.opportunity_id == src.id:
                j.opportunity_id = target.id
                moved.append("opp")
            if j.customer_id == sc.id:
                j.customer_id = tc.id
                moved.append("cust")
            if moved:
                payload["judgements"].append([j.id, sc.id, src.id, ", ".join(moved)])
        # AI 水位：取最大值，撤销时还原
        wm_src = db.get(AiWatermark, sc.id)
        if wm_src:
            wm = db.get(AiWatermark, tc.id)
            if wm is None:
                wm = AiWatermark(customer_id=tc.id, last_wa_time=0, last_mail_time=0,
                                 updated_at=now)
                db.add(wm)
                db.flush()
            if payload["watermark"] is None:
                payload["watermark"] = {"last_wa_time": wm.last_wa_time or 0,
                                        "last_mail_time": wm.last_mail_time or 0}
            wm.last_wa_time = max(wm.last_wa_time or 0, wm_src.last_wa_time or 0)
            wm.last_mail_time = max(wm.last_mail_time or 0, wm_src.last_mail_time or 0)
            wm.updated_at = now
        payload["sources"].append({"oppId": src.id, "customerId": sc.id,
                                   "status": sc.status, "company": sc.company})
        sc.is_deleted = True
        sc.status = "merged"
        sc.updated_at = now

    ids_text = "、".join(f"#{s.id}" for s in sources)
    note = f"（说明：{reason}）" if (reason or "").strip() else ""
    db.add(OpportunityLog(opportunity_id=target.id, type="merge", stage=target.stage,
                          text=f"合并商机：{ids_text} 并入 #{target.id}{note}",
                          operator_id=user.id, at=now))
    tc.updated_at = now
    target.updated_at = now
    rec = OpportunityMerge(target_opp_id=target.id, target_customer_id=tc.id,
                           operator_id=user.id, payload=json.dumps(payload, ensure_ascii=False),
                           created_at=now)
    db.add(rec)
    db.flush()
    audit(db, user.username, "opportunity.merge", tc.company, f"target=#{target.id}",
          f"合并 {ids_text}")
    db.commit()
    return {"mergeId": rec.id, "merged": [s.id for s in sources], "customerId": tc.id}


def undo(db, user, merge_id: int) -> dict:
    """撤销一次合并：把记录搬回原卡、恢复被软删的客户卡。"""
    rec = db.get(OpportunityMerge, merge_id)
    if not rec or rec.undone:
        raise ValueError("合并记录不存在或已撤销")
    if not _within_ttl(rec.created_at):
        raise ValueError(f"超过 {MERGE_TTL_DAYS} 天，不能撤销")
    target = db.get(Opportunity, rec.target_opp_id)
    if not target:
        raise ValueError("商机不存在")
    if target.owner_id != user.id:
        raise ValueError("只能撤销自己卡片的合并")
    data = json.loads(rec.payload or "{}")
    tc = target.customer
    now = now_iso()
    for lid, to_id, from_id in data.get("logs", []):
        row = db.get(OpportunityLog, lid)
        if row and row.opportunity_id == to_id:
            row.opportunity_id = from_id
            row.text = (row.text or "").replace(f"[合并自商机#{from_id}] ", "", 1)
    for eid, to_id, from_id in data.get("evidence", []):
        row = db.get(OpportunityEvidence, eid)
        if row and row.opportunity_id == to_id:
            row.opportunity_id = from_id
    for jid, from_cust, from_opp, moved in data.get("judgements", []):
        row = db.get(AiJudgement, jid)
        if not row:
            continue
        if "opp" in moved and row.opportunity_id == target.id:
            row.opportunity_id = from_opp
        if "cust" in moved and row.customer_id == tc.id:
            row.customer_id = from_cust
    for nid, to_cust, from_cust in data.get("numbers", []):
        row = db.get(CustomerWhatsappNumber, nid)
        if row and row.customer_id == to_cust:
            row.customer_id = from_cust
    for nid in data.get("numbers_created", []):
        row = db.get(CustomerWhatsappNumber, nid)
        if row:
            db.delete(row)
    for iid, to_cust, from_cust in data.get("identities", []):
        row = db.get(CustomerIdentity, iid)
        if row and row.customer_id == to_cust:
            row.customer_id = from_cust
    wm = data.get("watermark")
    if wm:
        row = db.get(AiWatermark, tc.id)
        if row:
            row.last_wa_time = wm.get("last_wa_time") or 0
            row.last_mail_time = wm.get("last_mail_time") or 0
            row.updated_at = now
    for f, old in (data.get("filled") or {}).items():
        setattr(tc, f, old or "")
    for s in data.get("sources", []):
        sc = db.get(Customer, s.get("customerId"))
        if not sc:
            continue
        sc.is_deleted = False
        sc.status = s.get("status") or "customer"
        sc.updated_at = now
    db.add(OpportunityLog(opportunity_id=target.id, type="merge", stage=target.stage,
                          text=f"撤销合并（合并记录 #{rec.id}）：恢复 "
                               f"{'、'.join('#%s' % s['oppId'] for s in data.get('sources', []))}",
                          operator_id=user.id, at=now))
    tc.updated_at = now
    target.updated_at = now
    rec.undone = True
    rec.undone_at = now
    audit(db, user.username, "opportunity.merge_undo", tc.company,
          f"merge #{rec.id}", "已恢复被合并的商机卡")
    db.commit()
    return {"ok": True, "customerId": tc.id}


def list_merges(db, opp: Opportunity, limit: int = 5) -> list[dict]:
    rows = (db.query(OpportunityMerge)
            .filter(OpportunityMerge.target_opp_id == opp.id)
            .order_by(OpportunityMerge.id.desc()).limit(limit).all())
    out = []
    for r in rows:
        try:
            data = json.loads(r.payload or "{}")
        except ValueError:
            data = {}
        out.append({
            "id": r.id,
            "at": r.created_at,
            "undone": bool(r.undone),
            "canUndo": (not r.undone) and _within_ttl(r.created_at),
            "sources": [{"oppId": s.get("oppId"), "company": s.get("company") or ""}
                        for s in data.get("sources", [])],
        })
    return out

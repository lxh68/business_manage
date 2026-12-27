"""演示用 WhatsApp 聊天数据：为周正(eud1) / 杨辰颢(nad1) 的测试客户卡片生成模拟会话。

用法：
    python demo_wa.py --seed      # 写入演示聊天（幂等，已有则跳过）
    python demo_wa.py --clear     # 清除全部演示聊天（code 以 DEMO- 开头）

真实同步数据（孚盟接口拉取）不受影响。
"""
import argparse
import sys
from datetime import datetime, timedelta

sys.path.insert(0, r"c:\Users\Kulon\Desktop\商机系统\server")

from sqlalchemy import or_

from app.database import SessionLocal
from app.models import Customer, Opportunity, WaMessage
from app.services import fumeng_openapi as fm, whatsapp

DEMO_PREFIX = "DEMO-"
TARGETS = ("eud1", "nad1")

PRODUCTS = [
    ("LED driver", "KLD-100W"),
    ("DIN rail power supply", "DRS-240-48"),
    ("dimmable LED driver", "KLD-60W-D"),
    ("waterproof power supply", "KLP-150-12"),
]


def _ascii_name(value: str, fallback: str) -> str:
    text = str(value or "").strip()
    return text if text and all(ord(ch) < 128 for ch in text) else fallback


def conversation(owner_en: str, contact: str, product: str, model: str):
    """8 条往返消息：我方在右(out)、客户在左(in)。"""
    return [
        (2, f"Good morning, {contact}. This is {owner_en} from KULON. Thanks for your interest in our {product}."),
        (1, f"Hi {owner_en}, we need {product} for our project. Please quote 500 pcs."),
        (2, f"Sure. Model {model} is our best seller, 5 years warranty. I will send the quotation shortly."),
        (1, "What is the MOQ and lead time?"),
        (2, "MOQ 100 pcs, lead time 15-20 days after deposit. Price is USD 12.80/pc FOB Ningbo."),
        (1, "Please send the PI so we can arrange the payment."),
        (2, "The PI has been sent to your email, please check and confirm."),
        (1, "Received. We will arrange the payment this week. Thanks."),
    ]


def seed() -> None:
    db = SessionLocal()
    try:
        created = 0
        customers = 0
        for username in TARGETS:
            opps = [o for o in db.query(Opportunity).all() if o.owner.username == username]
            for idx, opp in enumerate(opps):
                c = opp.customer
                accounts = whatsapp.owner_accounts(db, opp.owner.fumeng_ct_id or "")
                if not accounts:
                    continue
                account = accounts[0]
                owner_en = opp.owner.english_name or opp.owner.name

                nums = set()
                for val in (c.whatsapp, c.phone):
                    d = whatsapp.digits(val)
                    if d:
                        nums.add(d)
                if str(c.external_id or "").strip():
                    try:
                        row = fm.customer_archive(c.external_id) or {}
                    except Exception:  # noqa: BLE001
                        row = {}
                    for key in ("whatsapp", "mobile", "tel"):
                        d = whatsapp.digits(row.get(key))
                        if d:
                            nums.add(d)

                # 该客户已有真实聊天则不生成演示数据
                if nums:
                    terms = [n[-9:] for n in nums if len(n) >= 9] or list(nums)
                    real = (db.query(WaMessage)
                            .filter(WaMessage.contact_wa == account,
                                    WaMessage.code.notlike(f"{DEMO_PREFIX}%"),
                                    or_(*[WaMessage.cust_wa.like("%" + t) for t in terms]))
                            .count())
                    if real:
                        continue
                if db.query(WaMessage).filter(WaMessage.code.like(f"{DEMO_PREFIX}{c.id}-%")).count():
                    continue

                num = sorted(nums)[0] if nums else ""
                if not num:
                    num = f"3706{c.id:07d}"
                if not whatsapp.digits(c.whatsapp):
                    c.whatsapp = num  # 让卡片在本地号码上直接匹配，不再依赖实时档案接口

                contact = _ascii_name(c.contact, "friend")
                product, model = PRODUCTS[idx % len(PRODUCTS)]
                msgs = conversation(owner_en, contact, product, model)
                base = datetime.now() - timedelta(days=20)
                for i, (flag, text) in enumerate(msgs):
                    at = base + timedelta(days=2 * i, hours=9 + (i % 4))
                    if at > datetime.now():
                        at = datetime.now() - timedelta(minutes=30 - i)
                    db.add(WaMessage(
                        code=f"{DEMO_PREFIX}{c.id}-{i + 1}",
                        session_id=f"{num}_{account}",
                        contact_wa=account,
                        cust_wa=num,
                        receive_flag=flag,
                        msg_type="conversation",
                        content=text,
                        msg_time=int(at.timestamp() * 1000),
                        push_name=_ascii_name(c.contact, c.company or "Customer"),
                        acc_name=owner_en,
                        delete_flag=0,
                        synced_at=datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
                    ))
                    created += 1
                customers += 1
        db.commit()
        print(f"demo seeded: customers={customers}, messages={created}")
    finally:
        db.close()


def clear() -> None:
    db = SessionLocal()
    try:
        n = db.query(WaMessage).filter(WaMessage.code.like(f"{DEMO_PREFIX}%")).delete(
            synchronize_session=False)
        db.commit()
        print(f"demo cleared: {n} messages")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", action="store_true")
    parser.add_argument("--clear", action="store_true")
    args = parser.parse_args()
    if args.clear:
        clear()
    else:
        seed()

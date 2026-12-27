import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from .config import EVIDENCE_DIR, SEED_DEMO, STAGES, normalize_region
from .models import Customer, Opportunity, OpportunityEvidence, OpportunityLog, Team, User
from .utils import now_iso

TEAM_NAME = "欧洲一组"

# 业务员英文名 ⇄ 业务员邮箱（孚盟侧标识），仅在字段为空时回填，不覆盖管理员修改
SALE_META = {
    "sad0": ("Alice", "alice@kulon.com"),
    "nad0": ("Amanda", "amanda@kulon.com"),
    "nad1": ("Andrew", "andrew@kulon.com"),
    "mad0": ("Carla", "carla@kulon.com"),
    "mad1": ("Charles", "charles@kulon.com"),
    "ead0": ("Chloe", "chloe@kulon.com"),
    "eud1": ("Eric", "eric@kulon.com"),
    "sad1": ("Helen", "helen@kulon.com"),
    "edu0": ("Monica", "monica@kulon.com"),
    "ead1": ("Rick", "rick@kulon.com"),
    "mob1": ("Allen.k", "allen.k@kulon.com"),
}


def _ago(days: float, hour: int = 10) -> str:
    dt = datetime.now(timezone.utc) - timedelta(days=days)
    dt = dt.replace(hour=hour, minute=0, second=0, microsecond=0)
    return dt.isoformat().replace("+00:00", "Z")


def _svg(company: str, stage: str, idx: int) -> bytes:
    hue = 150 + (idx % 3) * 8
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="800" height="520">
<rect width="800" height="520" fill="#F2F7F5"/>
<rect x="20" y="20" width="760" height="480" rx="12" fill="#FFFFFF" stroke="#CFE0D8"/>
<rect x="20" y="20" width="760" height="76" rx="12" fill="#0E7A5F"/>
<text x="48" y="68" font-family="Microsoft YaHei" font-size="24" fill="#FFFFFF">{company}</text>
<text x="48" y="150" font-family="Microsoft YaHei" font-size="20" fill="#123F33">阶段证据 · {stage}</text>
<rect x="48" y="180" width="520" height="14" rx="7" fill="#E4EDE9"/>
<rect x="48" y="212" width="430" height="14" rx="7" fill="#E4EDE9"/>
<rect x="48" y="244" width="480" height="14" rx="7" fill="#E4EDE9"/>
<rect x="48" y="300" width="200" height="90" rx="8" fill="hsl({hue},38%,92%)" stroke="#CFE0D8"/>
<text x="70" y="350" font-family="Microsoft YaHei" font-size="16" fill="#0B5341">邮件 / 聊天 / 单据截图</text>
<text x="48" y="450" font-family="Microsoft YaHei" font-size="14" fill="#8A9A93">KULON 商机管理 · 演示证据留痕</text>
</svg>""".encode("utf-8")


def _ensure_admin(db: Session) -> User:
    admin = db.query(User).filter(User.username == "admin").first()
    if not admin:
        admin = User(username="admin", name="张启明", role="admin", team_id=None,
                     status="active", department="管理员", updated_at=now_iso())
        db.add(admin)
        db.flush()
        db.commit()
    elif not admin.department:
        admin.department = "管理员"
        db.commit()
    return admin


def _ensure_users(db: Session) -> dict[str, User]:
    _ensure_admin(db)
    existing = {u.username: u for u in db.query(User).all()}
    if "chen.zq" not in existing:
        db.add(User(username="chen.zq", name="陈志强", role="leader", team_id=None,
                    status="active", department="国际商务部", updated_at=now_iso()))
    for username, name in (("lin.xy", "林小雨"), ("zhou.k", "周凯"), ("wang.m", "王敏")):
        if username not in existing:
            db.add(User(username=username, name=name, role="member", team_id=None,
                        status="active", department="国际商务部", updated_at=now_iso()))
    db.flush()
    users = {u.username: u for u in db.query(User).all()}

    # 演示区域：组长与一名组员同区，另外两名组员同区
    demo_regions = {"chen.zq": "欧洲区", "lin.xy": "欧洲区", "zhou.k": "北美区", "wang.m": "北美区"}
    for username, region in demo_regions.items():
        user = users.get(username)
        if user:
            if not (user.region or "").strip():
                user.region = region
            if not user.department:
                user.department = "国际商务部"

    team = db.query(Team).filter(Team.name == TEAM_NAME).first()
    if not team:
        team = Team(name=TEAM_NAME, leader_id=users["chen.zq"].id, status="active")
        db.add(team)
        db.flush()
    for username in ("chen.zq", "lin.xy", "zhou.k", "wang.m"):
        user = users.get(username)
        if user and not user.team_id:
            user.team_id = team.id
    db.commit()
    return users


def _ensure_sales_meta(db: Session):
    """业务员英文名 / 邮箱：与演示数据无关，生产也执行（只填空值）。"""
    users = {u.username: u for u in db.query(User).all()}
    for username, (en, mail) in SALE_META.items():
        user = users.get(username)
        if not user:
            continue
        if not (user.english_name or "").strip():
            user.english_name = en
        if not (user.email or "").strip():
            user.email = mail
    db.commit()


CUSTOMERS = [
    # 待分配
    dict(company="Nordlicht Automatisierung", country="德国", contact="J. Winter", email="j.winter@nordlicht-auto.de", source="AI获客", industry="Industrial automation", industry_key="industrial-automation", days=1),
    dict(company="Svenska Elteknik Nordic", country="瑞典", contact="A. Lindberg", email="a.lindberg@svenska-nordic.se", source="孚盟", industry="Other LED applications", industry_key="other-led", days=3),
    dict(company="Bayern SchaltSysteme", country="德国", contact="T. Bauer", email="t.bauer@bayern-schalt.de", source="孚盟", industry="Industrial automation", industry_key="industrial-automation", days=6),
    dict(company="Milano Power Srl", country="意大利", contact="G. Rossi", email="g.rossi@milanopower.it", source="孚盟", industry="Lighting", industry_key="lighting", days=20),
    dict(company="Oslo Automation AS", country="挪威", contact="H. Berg", email="h.berg@oslo-auto.no", source="AI获客", industry="Industrial automation", industry_key="industrial-automation", days=40),
    dict(company="Hamburg Antriebstechnik", country="德国", contact="L. Krüger", email="l.krueger@hamburg-antrieb.de", source="AI获客", industry="Industrial automation", industry_key="industrial-automation", days=0),
    dict(company="Lyon Automatisme", country="法国", contact="C. Moreau", email="c.moreau@lyon-auto.fr", source="孚盟", industry="Smart building", industry_key="smart-building", days=2),
    dict(company="Rotterdam Power Systems", country="荷兰", contact="J. de Vries", email="j.devries@rotterdam-power.nl", source="AI获客", industry="Lighting", industry_key="lighting", days=9),
    # 组长本人
    dict(company="Voltaic Systems GmbH", country="德国", contact="M. Hoffmann", email="m.hoffmann@voltaic-systems.de", source="孚盟", owner="chen.zq", days=40, opp=dict(stage="报价方案", tier=30, start=12, match=88, rating="A", status="opp", note="客户新产线需要 12 台工业电源，已确认预算", reason="客户已有明确项目预算，给予 30 天报价周期")),
    dict(company="Krones Automation", country="德国", contact="D. Fischer", email="d.fischer@krones-auto.de", source="AI获客", owner="chen.zq", days=6, opp=dict(stage="需求讨论", tier=7, start=3, match=78, rating="B", status="opp", note="客户新产线需要明纬导轨电源，正在确认数量", reason="新客户首次询盘，7 天内确认需求范围")),
    dict(company="Rittal Partner Nord", country="德国", contact="K. Neumann", email="k.neumann@rittal-nord.de", source="孚盟", owner="chen.zq", days=70, opp=dict(stage="录入订单", tier=60, start=40, match=91, rating="A", status="won", won=5, note="老客户扩产，直接进入报价", reason="老客户扩产，按 60 天框架周期跟进")),
    dict(company="Schaltschrankbau Süd", country="德国", contact="T. Bauer", email="t.bauer@schaltschrankbau-sued.de", source="孚盟", owner="chen.zq", days=35, opp=dict(stage="", tier=0, start=20, match=62, rating="C", status="pool", pool_reason="无采购需求但可持续开发", pool_days=6, note="", reason="")),
    dict(company="Aanvi Support", country="印度", contact="R. Sharma", email="r.sharma@aanvi-support.in", source="AI获客", owner="chen.zq", days=20, opp=dict(stage="需求讨论", tier=7, start=9, match=72, rating="B", status="opp", note="客户询问明纬电源替代方案", reason="客户需求不明确，7 天内完成需求澄清")),
    dict(company="Siemens Solution Partner", country="奥地利", contact="M. Hofer", email="m.hofer@siemens-partner.at", source="孚盟", owner="chen.zq", days=25, opp=dict(stage="PI制作", tier=15, start=5, match=90, rating="A", status="opp", note="客户已下试单，制作 PI 确认交期", reason="试单已确认，15 天内完成 PI 与回签")),
    # 林小雨
    dict(company="Lumina Lighting", country="瑞典", contact="E. Lindqvist", email="e.lindqvist@lumina.se", source="孚盟", owner="lin.xy", days=45, opp=dict(stage="PI制作", tier=15, start=10, match=86, rating="A", status="opp", note="客户确认 8 万台驱动电源项目，进入 PI", reason="客户确认 8 万台驱动电源项目，15 天内完成 PI")),
    dict(company="Nordic Panel AB", country="挪威", contact="J. Dahl", email="j.dahl@nordicpanel.no", source="孚盟", owner="lin.xy", days=28, opp=dict(stage="报价方案", tier=30, start=14, match=80, rating="B", status="opp", note="成套厂新项目，需要金升阳电源", reason="成套厂项目型采购，30 天报价有效期")),
    dict(company="EcoPower Solutions", country="意大利", contact="L. Bianchi", email="l.bianchi@ecopower.it", source="孚盟", owner="lin.xy", days=18, status="customer"),
    dict(company="PT Sinar Elektrik", country="印尼", contact="A. Wijaya", email="a.wijaya@sinar.co.id", source="AI获客", owner="lin.xy", days=50, opp=dict(stage="", tier=0, start=25, match=58, rating="C", status="pool", pool_reason="伪采购需求且不再持续开发", pool_days=12, note="", reason="")),
    dict(company="Helios Automation", country="波兰", contact="P. Nowak", email="p.nowak@helios.pl", source="AI获客", owner="lin.xy", days=9, opp=dict(stage="需求讨论", tier=7, start=2, match=76, rating="B", status="opp", note="客户询价英飞特驱动电源", reason="首次询价，7 天内确认型号与数量")),
    dict(company="Danfoss Power", country="丹麦", contact="L. Jensen", email="l.jensen@danfoss-power.dk", source="孚盟", owner="lin.xy", days=30, opp=dict(stage="报价方案", tier=30, start=14, match=86, rating="A", status="opp", note="客户询价 300 台金升阳电源", reason="300 台批量询价，30 天报价确认期")),
    dict(company="Vacon Drives", country="芬兰", contact="P. Mäkinen", email="p.makinen@vacon-drives.fi", source="孚盟", owner="lin.xy", days=90, opp=dict(stage="录入订单", tier=60, start=50, match=90, rating="A", status="won", won=12, note="客户年度框架订单", reason="年度框架客户，按 60 天周期跟进")),
    dict(company="Osram Digital", country="德国", contact="S. Weber", email="s.weber@osram-digital.de", source="孚盟", owner="lin.xy", days=12, opp=dict(stage="客户付款", tier=15, start=7, match=93, rating="A", status="opp", note="客户确认 PI 并安排付款", reason="PI 已回签，15 天内跟进付款")),
    # 周凯
    dict(company="Bergen Marine Electric", country="挪威", contact="O. Nilsen", email="o.nilsen@bergen-marine.no", source="AI获客", owner="zhou.k", days=15, opp=dict(stage="报价方案", tier=30, start=6, match=79, rating="B", status="opp", note="船用配电项目询价开关电源", reason="项目型采购，30 天报价周期")),
    dict(company="Tallinn Lighting OÜ", country="爱沙尼亚", contact="K. Tamm", email="k.tamm@tallinn-lighting.ee", source="孚盟", owner="zhou.k", days=22, opp=dict(stage="需求讨论", tier=7, start=8, match=84, rating="B", status="opp", note="客户寻找户外 LED 驱动替代供应商", reason="首次合作，7 天内确认样品需求")),
    dict(company="Praha Elektro", country="捷克", contact="J. Novák", email="j.novak@praha-elektro.cz", source="孚盟", owner="zhou.k", days=33, status="customer"),
    # 王敏
    dict(company="Iberia Iluminación", country="西班牙", contact="M. García", email="m.garcia@iberia-ilum.es", source="孚盟", owner="wang.m", days=11, opp=dict(stage="PI制作", tier=15, start=4, match=89, rating="A", status="opp", note="商业照明项目确认 2 万台驱动", reason="试单确认，15 天内完成 PI")),
    dict(company="Athens Display Tech", country="希腊", contact="N. Papadopoulos", email="n.papadopoulos@athens-display.gr", source="AI获客", owner="wang.m", days=27, opp=dict(stage="报价方案", tier=30, start=13, match=82, rating="B", status="opp", note="显示屏项目询价电源", reason="显示屏客户，30 天报价确认")),
    dict(company="Wien Medizintechnik", country="奥地利", contact="A. Gruber", email="a.gruber@wien-med.at", source="孚盟", owner="wang.m", days=19, opp=dict(stage="需求讨论", tier=7, start=5, match=68, rating="C", status="opp", note="医疗设备客户询问医疗级模块电源", reason="医疗客户，7 天内确认认证要求")),
]


INDUSTRY_BY_COMPANY = {
    "Voltaic Systems GmbH": ("Industrial automation", "industrial-automation"),
    "Krones Automation": ("Industrial automation", "industrial-automation"),
    "Rittal Partner Nord": ("Industrial automation", "industrial-automation"),
    "Schaltschrankbau Süd": ("Industrial automation", "industrial-automation"),
    "Aanvi Support": ("Industrial automation", "industrial-automation"),
    "Siemens Solution Partner": ("Industrial automation", "industrial-automation"),
    "Lumina Lighting": ("Lighting", "lighting"),
    "Nordic Panel AB": ("Lighting", "lighting"),
    "EcoPower Solutions": ("Lighting", "lighting"),
    "PT Sinar Elektrik": ("Lighting", "lighting"),
    "Helios Automation": ("Lighting", "lighting"),
    "Danfoss Power": ("Industrial automation", "industrial-automation"),
    "Vacon Drives": ("Industrial automation", "industrial-automation"),
    "Osram Digital": ("Lighting", "lighting"),
    "Bergen Marine Electric": ("Industrial automation", "industrial-automation"),
    "Tallinn Lighting OÜ": ("Lighting", "lighting"),
    "Praha Elektro": ("Lighting", "lighting"),
    "Iberia Iluminación": ("Lighting", "lighting"),
    "Athens Display Tech": ("Other LED applications", "other-led"),
    "Wien Medizintechnik": ("Medical equipment", "medical-equipment"),
}


COUNTRY_REGION = {
    "德国": "欧洲区", "意大利": "欧洲区", "瑞典": "欧洲区", "奥地利": "欧洲区", "挪威": "欧洲区",
    "捷克": "欧洲区", "荷兰": "欧洲区", "法国": "欧洲区", "西班牙": "欧洲区", "波兰": "欧洲区",
    "美国": "北美区", "加拿大": "北美区", "墨西哥": "北美区",
    "印度": "亚洲区", "日本": "亚洲区", "越南": "亚洲区", "阿联酋": "亚洲区",
    "澳大利亚": "东澳区", "南非": "中非区", "巴西": "南美洲",
}


def seed_demo(db: Session, users: dict[str, User]):
    team = db.query(Team).filter(Team.name == TEAM_NAME).first()
    stage_index = {s: i for i, s in enumerate(STAGES)}

    for item in CUSTOMERS:
        owner = users.get(item.get("owner") or "")
        created_at = _ago(item["days"], 9)
        industry, industry_key = INDUSTRY_BY_COMPANY.get(
            item["company"], (item.get("industry", "Other industry"), item.get("industry_key", "other-industry"))
        )
        customer = Customer(
            company=item["company"],
            country=item["country"],
            contact=item["contact"],
            email=item["email"],
            website="https://www." + item["email"].split("@")[1],
            industry=item.get("industry") or industry,
            industry_key=item.get("industry_key") or industry_key,
            source=item["source"],
            area=normalize_region(item.get("area") or COUNTRY_REGION.get(item["country"], "")),
            owner_id=owner.id if owner else None,
            team_id=team.id,
            status="unassigned" if not owner else "customer",
            created_at=created_at,
            dispatched_at=created_at if owner else None,
            updated_at=created_at,
            open_count=(hashlib.md5(item["email"].encode()).digest()[0] % 4) + 1,
            click_count=(hashlib.md5(item["email"].encode()).digest()[1] % 3),
        )
        db.add(customer)
        db.flush()

        cfg = item.get("opp")
        if not cfg:
            continue
        status = cfg["status"]
        if status == "pool":
            stage = ""
            pool_at = _ago(cfg["pool_days"])
        elif status == "won":
            stage = "录入订单"
            pool_at = None
        else:
            stage = cfg["stage"]
            pool_at = None
        lifecycle_start = _ago(cfg["start"])
        stage_at = _ago(max(0, cfg["start"] - 2))
        opp = Opportunity(
            customer_id=customer.id,
            owner_id=owner.id,
            stage=stage,
            tier=cfg["tier"],
            status=status,
            lifecycle_start=lifecycle_start,
            stage_at=stage_at,
            opp_note=cfg["note"],
            lifecycle_reason=cfg["reason"],
            pool_reason=cfg.get("pool_reason", ""),
            pool_at=pool_at,
            won_at=_ago(cfg["won"]) if status == "won" else None,
            match=cfg["match"],
            rating=cfg["rating"],
            alert_closed=status != "opp",
            created_at=created_at,
            updated_at=pool_at or (_ago(cfg["won"]) if status == "won" else stage_at),
        )
        db.add(opp)
        db.flush()
        customer.status = status
        customer.match = cfg["match"]
        customer.rating = cfg["rating"]

        db.add(OpportunityLog(
            opportunity_id=opp.id, type="transfer", stage=stage or "—",
            text=f"转入商机 · 阶段：{stage or '—'} · 成交周期 {cfg['tier']} 天 · {cfg['reason']} · "
                 f"AI 评估：行业匹配度 {cfg['match']} / {cfg['rating']} 级 · 商机说明：{cfg['note']}",
            operator_id=owner.id, at=created_at,
        ))

        if status == "pool":
            db.add(OpportunityLog(
                opportunity_id=opp.id, type="pool", stage="—",
                text=f"转入丢单池 · 原因：{cfg['pool_reason']}", operator_id=owner.id, at=pool_at,
            ))
            continue

        current_idx = stage_index.get(stage, 0)
        for prev_stage in STAGES[:current_idx]:
            db.add(OpportunityLog(
                opportunity_id=opp.id, type="advance", stage=prev_stage,
                text=f"进入下一阶段：{prev_stage} · 原因：本阶段资料齐备，客户确认继续推进",
                operator_id=owner.id, at=stage_at,
            ))

        # 为已进入过的阶段生成证据图片
        for i, ev_stage in enumerate(STAGES[:current_idx + 1]):
            folder = EVIDENCE_DIR / str(opp.id) / ev_stage
            folder.mkdir(parents=True, exist_ok=True)
            filename = f"seed_{i + 1}.svg"
            (folder / filename).write_bytes(_svg(customer.company, ev_stage, i))
            db.add(OpportunityEvidence(
                opportunity_id=opp.id, stage=ev_stage,
                filename=f"{ev_stage}证据-{i + 1}.svg", stored_name=filename,
                path=f"{opp.id}/{ev_stage}/{filename}",
                mime="image/svg+xml", size=(folder / filename).stat().st_size,
                uploader_id=owner.id, at=stage_at,
            ))
            db.add(OpportunityLog(
                opportunity_id=opp.id, type="evidence", stage=ev_stage,
                text=f"上传「{ev_stage}」阶段证据：{ev_stage}证据-{i + 1}.svg",
                operator_id=owner.id, at=stage_at,
            ))

        if status == "won":
            db.add(OpportunityLog(
                opportunity_id=opp.id, type="won", stage="录入订单",
                text="客户付款完成，商机成交，录入订单", operator_id=owner.id, at=opp.won_at,
            ))

    db.commit()


def seed_all(db: Session):
    _ensure_admin(db)
    _ensure_sales_meta(db)
    # 来源统一为「孚盟 / AI获客 / 未知」，便于筛选
    source_changed = False
    for c in db.query(Customer).all():
        src = c.source or ""
        if "孚盟" in src:
            norm = "孚盟"
        elif "ai" in src.lower():
            norm = "AI获客"
        elif src:
            norm = "未知"
        else:
            norm = ""
        if norm != src:
            c.source = norm
            source_changed = True
    if source_changed:
        db.commit()
    if SEED_DEMO:
        users = _ensure_users(db)
        # 区域标准化：旧值（欧洲/北美等）统一为 7 大区
        changed = False
        for u in db.query(User).all():
            region = normalize_region(u.region)
            if region != (u.region or ""):
                u.region = region
                changed = True
        for c in db.query(Customer).all():
            region = normalize_region(c.area) or COUNTRY_REGION.get(c.country or "") or ""
            if region != (c.area or ""):
                c.area = region
                changed = True
        if changed:
            db.commit()
        demo_team = db.query(Team).filter(Team.name == TEAM_NAME).first()
        if demo_team:
            # 只回填历史普通客户，不能把可开发池客户绑到演示组
            db.query(Customer).filter(
                Customer.team_id.is_(None), Customer.status == "unassigned",
                Customer.pool_state == ""
            ).update({Customer.team_id: demo_team.id}, synchronize_session=False)
            db.commit()
    if SEED_DEMO and db.query(Customer).count() == 0:
        seed_demo(db, users)

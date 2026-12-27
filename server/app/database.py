from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from .config import DB_PATH

engine = create_engine(
    f"sqlite:///{DB_PATH}",
    connect_args={"check_same_thread": False, "timeout": 10},
    future=True,
)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_conn, _record):
    cur = dbapi_conn.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA busy_timeout=5000")
    cur.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)
Base = declarative_base()


def ensure_columns():
    """SQLite 轻量迁移：为已存在的表补齐新增列。"""
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    additions = {
        "opportunities": {
            "approval_status": "VARCHAR(16) NOT NULL DEFAULT 'approved'",
            "approval_note": "VARCHAR(200)",
            "approval_by": "INTEGER",
            "approval_at": "VARCHAR(40)",
            "pending_stage": "VARCHAR(20) DEFAULT ''",
            "pending_reason": "VARCHAR(300) DEFAULT ''",
            "customer_created": "BOOLEAN NOT NULL DEFAULT 0",
            "ai_stage_confidence": "VARCHAR(10) DEFAULT ''",
            "amount": "FLOAT DEFAULT 0",
            "amount_at": "VARCHAR(40) DEFAULT ''",
            "payment_status": "VARCHAR(16) NOT NULL DEFAULT 'unpaid'",
            "payment_at": "VARCHAR(40) DEFAULT ''",
            "lifecycle_changes": "INTEGER NOT NULL DEFAULT 0",
            "lifecycle_modified": "BOOLEAN NOT NULL DEFAULT 0",
            "ai_stage_reason": "TEXT",
            "ai_stage_evidence": "TEXT",
            "ai_stage_at": "VARCHAR(40) DEFAULT ''",
            "enrich_tries": "INTEGER NOT NULL DEFAULT 0",
            "manual_stage_at": "VARCHAR(40) DEFAULT ''",
            "fumeng_bill_code": "VARCHAR(80) DEFAULT ''",
            "fumeng_master_key": "VARCHAR(80) DEFAULT ''",
            "fumeng_order_at": "VARCHAR(40) DEFAULT ''",
            "fumeng_order_status": "VARCHAR(20) DEFAULT ''",
            "fumeng_order_json": "TEXT",
            "order_payload": "TEXT",
            "credit_staff_id": "INTEGER",
            "credit_since": "VARCHAR(10) DEFAULT ''",
            "prev_credit_staff_id": "INTEGER",
        },
        "users": {
            "region": "VARCHAR(60) DEFAULT ''",
            "department": "VARCHAR(40) NOT NULL DEFAULT '未分配'",
            "english_name": "VARCHAR(60) DEFAULT ''",
            "email": "VARCHAR(160) DEFAULT ''",
            "fumeng_ct_id": "VARCHAR(40) DEFAULT ''",
            "fumeng_dept_key": "VARCHAR(40) DEFAULT ''",
            "group_name": "VARCHAR(60) DEFAULT ''",
            "joined_at": "VARCHAR(40) DEFAULT ''",
            "left_at": "VARCHAR(40) DEFAULT ''",
        },
        "opportunity_evidence": {
            "note": "VARCHAR(300) DEFAULT ''",
        },
        "push_batches": {
            "expired_count": "INTEGER NOT NULL DEFAULT 0",
            "unchanged_count": "INTEGER NOT NULL DEFAULT 0",
        },
        "customers": {
            "area": "VARCHAR(80) DEFAULT ''",
            "external_id": "VARCHAR(80) DEFAULT ''",
            "origin": "VARCHAR(16) NOT NULL DEFAULT 'legacy'",
            "archive_status": "VARCHAR(20) NOT NULL DEFAULT 'pending'",
            "customer_kind": "VARCHAR(16) NOT NULL DEFAULT ''",
            "cust_addr": "VARCHAR(300) DEFAULT ''",
            "industry_source": "VARCHAR(16) DEFAULT ''",
            "last_mail_at": "VARCHAR(40)",
            "last_wa_at": "VARCHAR(40)",
            "last_ai_at": "VARCHAR(40)",
            "fumeng_cust_code": "VARCHAR(80) DEFAULT ''",
            "fumeng_cust_short": "VARCHAR(120) DEFAULT ''",
            "pool_state": "VARCHAR(16) NOT NULL DEFAULT ''",
            "pool_batch": "VARCHAR(80) DEFAULT ''",
            "area_locked": "BOOLEAN NOT NULL DEFAULT 0",
            "content_hash": "VARCHAR(64) DEFAULT ''",
            "pushed_at": "VARCHAR(40)",
            "claimed_at": "VARCHAR(40)",
            "claimed_team_id": "INTEGER",
        },
        "wa_messages": {
            "acc_name": "VARCHAR(120) DEFAULT ''",
        },
        "teams": {
            "region": "VARCHAR(60) DEFAULT ''",
        },
        "doc_records": {
            "bill_code": "VARCHAR(80) DEFAULT ''",
        },
        "fumeng_customers": {
            "cust_addr": "VARCHAR(300) DEFAULT ''",
        },
        "fumeng_orders": {
            "is_ignored": "BOOLEAN NOT NULL DEFAULT 0",
        },
    }
    with engine.begin() as conn:
        for table, cols in additions.items():
            if table not in tables:
                continue
            existing = {c["name"] for c in insp.get_columns(table)}
            for name, ddl in cols.items():
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
    _ensure_ident_index()


def _ensure_ident_index():
    """同公司多联系人允许同一 custId/域名 挂在多张客户卡上：唯一索引改为按客户维度。"""
    if "customer_identities" not in set(inspect(engine).get_table_names()):
        return
    with engine.begin() as conn:
        rows = conn.execute(text(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name='ix_customer_identities_kind_value'"
        )).fetchall()
        ddl = (rows[0][0] or "") if rows else ""
        if "(customer_id" in ddl:
            return
        conn.execute(text("DROP INDEX IF EXISTS ix_customer_identities_kind_value"))
        conn.execute(text(
            "CREATE UNIQUE INDEX ix_customer_identities_kind_value "
            "ON customer_identities (customer_id, kind, value)"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

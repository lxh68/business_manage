from sqlalchemy import (Boolean, Column, DateTime, Float, ForeignKey, Index, Integer,
                        String, Text, UniqueConstraint)
from sqlalchemy.orm import relationship

from .database import Base


class Team(Base):
    __tablename__ = "teams"

    id = Column(Integer, primary_key=True)
    name = Column(String(80), nullable=False)
    # 区域分组（如「欧洲组」「北美组」）：组名与组长解耦，组长变动不影响组名
    region = Column(String(60), nullable=True, default="")
    leader_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    status = Column(String(16), nullable=False, default="active")

    leader = relationship("User", foreign_keys=[leader_id], post_update=True)
    members = relationship("User", back_populates="team", foreign_keys="User.team_id")


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String(64), nullable=False, unique=True, index=True)
    name = Column(String(80), nullable=False)
    english_name = Column(String(60), nullable=True, default="")  # 英文名，用于孚盟/邮件核对
    email = Column(String(160), nullable=True, default="", index=True)  # 业务员邮箱（允许多人共用）
    fumeng_ct_id = Column(String(40), nullable=True, default="")  # 孚盟「所属人」ID，下单必传
    fumeng_dept_key = Column(String(40), nullable=True, default="")  # 孚盟「所属部门」Key，下单必传
    wa_accounts = Column(String(200), nullable=True, default="")  # 该业务员的 WhatsApp 账号（逗号分隔，后台解析）
    role = Column(String(16), nullable=False, default="member")  # admin / leader / member
    region = Column(String(60), nullable=True, default="")  # 负责区域，用于可开发客户领取与筛选
    group_name = Column(String(60), nullable=True, default="")  # 区域分组名称（留空则按 region 自动推导）
    department = Column(String(40), nullable=False, default="未分配")  # 部门，仅用于归属展示
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=True)
    status = Column(String(16), nullable=False, default="active")  # active / disabled
    joined_at = Column(String(40), nullable=True, default="")  # 入职日期（业绩归属起算）
    left_at = Column(String(40), nullable=True, default="")  # 离职日期（业绩归属截止）
    updated_at = Column(String(40), nullable=False, default="")

    team = relationship("Team", back_populates="members", foreign_keys=[team_id])


class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True)
    external_id = Column(String(80), nullable=True, index=True)
    company = Column(String(200), nullable=False, default="")
    # auto = 新规则（邮件/WhatsApp 自动识别）；legacy = 存量数据（保留但隐藏）
    origin = Column(String(16), nullable=False, default="auto", index=True)
    archive_status = Column(String(20), nullable=False, default="pending", index=True)  # archived / pending
    # 客户状态：old=有历史订单（老客户）/ new=无历史订单（新客户）
    customer_kind = Column(String(16), nullable=False, default="", index=True)
    cust_addr = Column(String(300), nullable=True, default="")
    industry_source = Column(String(16), nullable=True, default="")  # fumeng / ai / manual
    last_mail_at = Column(String(40), nullable=True, default="")
    last_wa_at = Column(String(40), nullable=True, default="")
    last_ai_at = Column(String(40), nullable=True, default="")
    country = Column(String(80), nullable=True, default="")
    area = Column(String(80), nullable=True, default="")
    industry = Column(String(160), nullable=True, default="")
    industry_key = Column(String(80), nullable=True, default="")
    contact = Column(String(120), nullable=True, default="")
    email = Column(String(160), nullable=True, index=True, default="")
    external_id = Column(String(80), nullable=True, default="")  # 孚盟 customerId
    website = Column(String(200), nullable=True, default="")
    phone = Column(String(80), nullable=True, default="")
    whatsapp = Column(String(80), nullable=True, default="")
    fumeng_cust_code = Column(String(80), nullable=True, default="")   # 孚盟客户编号（下单表头必填）
    fumeng_cust_short = Column(String(120), nullable=True, default="")  # 孚盟客户简码
    linkedin = Column(String(200), nullable=True, default="")
    source = Column(String(40), nullable=True, default="")  # 孚盟 / ai获客 / 未知
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    team_id = Column(Integer, ForeignKey("teams.id"), nullable=True, index=True)
    status = Column(String(16), nullable=False, default="unassigned", index=True)
    match = Column(Integer, nullable=True, default=0)
    rating = Column(String(4), nullable=True, default="")
    open_count = Column(Integer, nullable=False, default=0)
    click_count = Column(Integer, nullable=False, default=0)
    last_interaction_at = Column(String(40), nullable=True)
    is_deleted = Column(Boolean, nullable=False, default=False)
    # 可开发客户池：available 待领取；duplicate 已重复；expired 已从全量快照消失；空为普通客户
    pool_state = Column(String(16), nullable=False, default="", index=True)
    pool_batch = Column(String(80), nullable=True, default="")
    area_locked = Column(Boolean, nullable=False, default=False)  # 管理员修正过区域，后续推送不覆盖
    content_hash = Column(String(64), nullable=True, default="")  # 增量推送时跳过未变化客户
    pushed_at = Column(String(40), nullable=True)
    claimed_at = Column(String(40), nullable=True)
    claimed_team_id = Column(Integer, ForeignKey("teams.id"), nullable=True)
    created_at = Column(String(40), nullable=False, default="")
    dispatched_at = Column(String(40), nullable=True)
    dispatch_note = Column(String(200), nullable=True, default="")
    updated_at = Column(String(40), nullable=False, default="")

    owner = relationship("User", foreign_keys=[owner_id])
    team = relationship("Team", foreign_keys=[team_id])
    opportunities = relationship("Opportunity", back_populates="customer", cascade="all, delete-orphan")


class Opportunity(Base):
    __tablename__ = "opportunities"

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=False, index=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    stage = Column(String(20), nullable=False, default="需求讨论", index=True)
    tier = Column(Integer, nullable=False, default=3)
    status = Column(String(16), nullable=False, default="opp", index=True)  # opp / won / pool
    lifecycle_start = Column(String(40), nullable=False, default="")
    stage_at = Column(String(40), nullable=False, default="")
    opp_note = Column(Text, nullable=True, default="")
    lifecycle_reason = Column(Text, nullable=True, default="")
    pool_reason = Column(Text, nullable=True, default="")
    pool_at = Column(String(40), nullable=True)
    won_at = Column(String(40), nullable=True)
    # 业绩归属人（指向 staff.id）：客户付款阶段锁定为「付款时的人员」，未付款归当前负责人
    credit_staff_id = Column(Integer, ForeignKey("staff.id"), nullable=True, index=True)
    credit_since = Column(String(10), nullable=True, default="")  # 当前业绩归属生效日期（转交当月起点）
    prev_credit_staff_id = Column(Integer, ForeignKey("staff.id"), nullable=True)  # 转交前归属人
    match = Column(Integer, nullable=True, default=0)
    rating = Column(String(4), nullable=True, default="")
    amount = Column(Float, nullable=True, default=0)  # 商机金额（USD），仅客户付款阶段可填
    amount_at = Column(String(40), nullable=True, default="")  # 填写金额时间，战力榜按此月份统计
    # 业务员手动确认的付款状态：unpaid / paid；paid 会自动推进到客户付款阶段
    payment_status = Column(String(16), nullable=False, default="unpaid")
    payment_at = Column(String(40), nullable=True, default="")
    lifecycle_modified = Column(Boolean, nullable=False, default=False)  # 是否人工修改过成交周期
    lifecycle_changes = Column(Integer, nullable=False, default=0)  # 成交周期人工修改次数（最多 4 次）
    approval_status = Column(String(16), nullable=False, default="approved", index=True)
    approval_note = Column(String(200), nullable=True, default="")
    approval_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    approval_at = Column(String(40), nullable=True)
    # 组员推进阶段需组长审批：pending_stage 存请求进入的下一阶段；审批前实际 stage 不变
    pending_stage = Column(String(20), nullable=True, default="")
    pending_reason = Column(String(300), nullable=True, default="")
    # 是否在「新建商机」流程中同时创建了客户档案（驳回时一并丢弃）
    customer_created = Column(Boolean, nullable=False, default=False)
    alert_closed = Column(Boolean, nullable=False, default=False)
    # AI 阶段推进记录（置信度 / 理由 / 证据 JSON / 时间）
    ai_stage_confidence = Column(String(10), nullable=True, default="")
    ai_stage_reason = Column(Text, nullable=True, default="")
    ai_stage_evidence = Column(Text, nullable=True, default="")
    ai_stage_at = Column(String(40), nullable=True, default="")
    # 存量商机补说明/评级的尝试次数（最多 2 次，避免无新消息时反复调用 AI）
    enrich_tries = Column(Integer, nullable=False, default=0)
    # 业务员人工修正阶段的时间；4 天内 AI 不自动改回，第 5 天有新消息才恢复
    manual_stage_at = Column(String(40), nullable=True, default="")
    # 孚盟销售订单（客户付款 → 录入订单时下单）
    fumeng_bill_code = Column(String(80), nullable=True, default="")
    fumeng_master_key = Column(String(80), nullable=True, default="")
    fumeng_order_at = Column(String(40), nullable=True, default="")
    fumeng_order_status = Column(String(20), nullable=True, default="")  # pending / success / failed
    fumeng_order_json = Column(Text, nullable=True, default="")  # 订单详情快照
    order_payload = Column(Text, nullable=True, default="")  # 提交给孚盟的请求体快照
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")

    customer = relationship("Customer", back_populates="opportunities")
    owner = relationship("User", foreign_keys=[owner_id])
    credit_staff = relationship("Staff", foreign_keys=[credit_staff_id])
    prev_credit_staff = relationship("Staff", foreign_keys=[prev_credit_staff_id])
    logs = relationship("OpportunityLog", back_populates="opportunity", cascade="all, delete-orphan",
                        order_by="OpportunityLog.id")
    evidence = relationship("OpportunityEvidence", back_populates="opportunity", cascade="all, delete-orphan",
                            order_by="OpportunityEvidence.id")


class BugReport(Base):
    """业务员提交的系统 BUG / 问题反馈，管理员在「BUG 池」处理。"""
    __tablename__ = "bug_reports"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, nullable=True)
    user_name = Column(String(64), nullable=False, default="")
    content = Column(Text, nullable=False, default="")
    images = Column(Text, nullable=False, default="[]")  # JSON 文件名列表
    status = Column(String(16), nullable=False, default="open", index=True)  # open / fixed
    reply = Column(Text, nullable=True, default="")
    created_at = Column(String(40), nullable=False, default="")
    updated_at = Column(String(40), nullable=False, default="")


class OpportunityLog(Base):
    __tablename__ = "opportunity_logs"

    id = Column(Integer, primary_key=True)
    opportunity_id = Column(Integer, ForeignKey("opportunities.id"), nullable=False, index=True)
    type = Column(String(20), nullable=False)
    stage = Column(String(20), nullable=True, default="")
    text = Column(Text, nullable=True, default="")
    operator_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    at = Column(String(40), nullable=False, default="")

    opportunity = relationship("Opportunity", back_populates="logs")
    operator = relationship("User", foreign_keys=[operator_id])


class OpportunityEvidence(Base):
    __tablename__ = "opportunity_evidence"

    id = Column(Integer, primary_key=True)
    opportunity_id = Column(Integer, ForeignKey("opportunities.id"), nullable=False, index=True)
    stage = Column(String(20), nullable=False)
    filename = Column(String(240), nullable=False)
    stored_name = Column(String(240), nullable=False)
    path = Column(String(500), nullable=False)
    mime = Column(String(80), nullable=True, default="")
    size = Column(Integer, nullable=False, default=0)
    note = Column(String(300), nullable=True, default="")
    uploader_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    at = Column(String(40), nullable=False, default="")

    opportunity = relationship("Opportunity", back_populates="evidence")
    uploader = relationship("User", foreign_keys=[uploader_id])


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True)
    operator = Column(String(64), nullable=True)
    action = Column(String(60), nullable=True)
    target = Column(String(120), nullable=True)
    before_value = Column(Text, nullable=True)
    after_value = Column(Text, nullable=True)
    at = Column(String(40), nullable=False, default="")


class OpportunityMerge(Base):
    """手动合并商机留痕：记录被并入的商机/客户与搬运的从属记录，供 30 天内撤销。"""

    __tablename__ = "opportunity_merges"

    id = Column(Integer, primary_key=True)
    target_opp_id = Column(Integer, nullable=False, index=True)
    target_customer_id = Column(Integer, nullable=False)
    operator_id = Column(Integer, nullable=True)
    payload = Column(Text, nullable=False, default="{}")
    undone = Column(Boolean, nullable=False, default=False, index=True)
    created_at = Column(String(40), nullable=False, default="")
    undone_at = Column(String(40), nullable=True, default="")


class SyncState(Base):
    __tablename__ = "sync_state"

    key = Column(String(60), primary_key=True)
    value = Column(Text, nullable=True)
    updated_at = Column(String(40), nullable=False, default="")


class PushBatch(Base):
    """KULON 营销平台推送批次，用于 batchId 幂等与留痕。"""

    __tablename__ = "push_batches"

    batch_id = Column(String(80), primary_key=True)
    pushed_at = Column(String(40), nullable=True, default="")
    push_mode = Column(String(16), nullable=True, default="")
    threshold = Column(Integer, nullable=True, default=1)
    total = Column(Integer, nullable=False, default=0)
    received = Column(Integer, nullable=False, default=0)
    created_count = Column(Integer, nullable=False, default=0)
    updated_count = Column(Integer, nullable=False, default=0)
    skipped_count = Column(Integer, nullable=False, default=0)
    expired_count = Column(Integer, nullable=False, default=0)
    unchanged_count = Column(Integer, nullable=False, default=0)
    source_ip = Column(String(60), nullable=True, default="")
    created_at = Column(String(40), nullable=False, default="")


class FumengProduct(Base):
    """孚盟商品档案本地缓存，供订单表单下拉搜索。"""

    __tablename__ = "fumeng_products"

    spu_id = Column(String(60), primary_key=True)
    spu_code = Column(String(80), nullable=True, default="", index=True)
    spu_name = Column(String(200), nullable=True, default="")
    en_name = Column(String(200), nullable=True, default="")
    spu_spec = Column(String(120), nullable=True, default="")
    unit = Column(String(20), nullable=True, default="")
    sale_price = Column(String(20), nullable=True, default="")
    category = Column(String(60), nullable=True, default="")
    raw = Column(Text, nullable=True, default="")
    synced_at = Column(String(40), nullable=False, default="")


class FumengCustomer(Base):
    """孚盟客户档案本地缓存（全量 3800+），供下单表单秒查与客户编号回填。"""

    __tablename__ = "fumeng_customers"

    cust_id = Column(String(80), primary_key=True)
    cust_name = Column(String(200), nullable=False, default="")
    cust_code = Column(String(80), nullable=True, default="", index=True)
    cust_short = Column(String(120), nullable=True, default="")
    country_id = Column(Integer, nullable=False, default=0)
    country_name = Column(String(80), nullable=True, default="")
    mail = Column(String(160), nullable=True, default="")
    owner_ct = Column(String(40), nullable=True, default="")
    cust_addr = Column(String(300), nullable=True, default="")
    whatsapp = Column(String(40), nullable=True, default="")
    mobile = Column(String(40), nullable=True, default="")
    tel = Column(String(40), nullable=True, default="")
    cont_name = Column(String(120), nullable=True, default="")
    synced_at = Column(String(40), nullable=False, default="")


class FumengDict(Base):
    """孚盟枚举字典（tradeMode / transMode / payTerms / 港口 等）码值对照。"""

    __tablename__ = "fumeng_dict"

    id = Column(Integer, primary_key=True)
    kind = Column(String(40), nullable=False, index=True)
    code = Column(String(40), nullable=False)
    label = Column(String(120), nullable=True, default="")
    synced_at = Column(String(40), nullable=False, default="")


Index("ix_fumeng_dict_kind_code", FumengDict.kind, FumengDict.code, unique=True)


class FumengOrderRef(Base):
    """孚盟销售订单索引：判断客户是否老客户、查历史订单用。"""

    __tablename__ = "fumeng_orders"

    bill_code = Column(String(80), primary_key=True)
    cust_id = Column(String(80), nullable=True, index=True)
    cust_code = Column(String(80), nullable=True, default="", index=True)
    cust_name = Column(String(200), nullable=True, default="")
    order_date = Column(String(40), nullable=True, default="")
    owner_ct = Column(String(40), nullable=True, default="")
    amount = Column(String(40), nullable=True, default="")
    goods_desc = Column(String(400), nullable=True, default="")
    is_ignored = Column(Boolean, nullable=False, default=False)  # 测试/作废订单，不参与历史订单判断
    synced_at = Column(String(40), nullable=False, default="")


class CustomerIdentity(Base):
    """客户身份映射：邮箱 / 域名 / WhatsApp 号 / 孚盟 custId → 客户。"""

    __tablename__ = "customer_identities"

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=False, index=True)
    kind = Column(String(20), nullable=False, index=True)   # custId / email / domain / wa
    value = Column(String(200), nullable=False, index=True)
    created_at = Column(String(40), nullable=False, default="")


Index("ix_customer_identities_kind_value", CustomerIdentity.customer_id,
      CustomerIdentity.kind, CustomerIdentity.value, unique=True)


class CustomerWhatsappNumber(Base):
    """客户名下的 WhatsApp 号码：同一公司多个联系人时保留全部号码，聊天可按号码筛选。"""

    __tablename__ = "customer_whatsapp_numbers"

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=False, index=True)
    wa_full = Column(String(40), nullable=False, default="")
    wa_tail = Column(String(20), nullable=False, default="", index=True)
    display_name = Column(String(120), nullable=False, default="")
    last_msg_at = Column(String(40), nullable=False, default="")
    created_at = Column(String(40), nullable=False, default="")

    __table_args__ = (UniqueConstraint("customer_id", "wa_tail", name="uq_cust_wa_tail"),)



class AiJudgement(Base):
    """AI 判定记录（商机识别 / 阶段推进），保留输入摘要与证据，供审计与重跑。"""

    __tablename__ = "ai_judgements"

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer, ForeignKey("customers.id"), nullable=True, index=True)
    opportunity_id = Column(Integer, ForeignKey("opportunities.id"), nullable=True, index=True)
    kind = Column(String(16), nullable=False, index=True)   # detect / stage
    model = Column(String(60), nullable=True, default="")
    score = Column(Integer, nullable=True, default=0)
    level = Column(String(4), nullable=True, default="")
    stage = Column(String(20), nullable=True, default="")
    confidence = Column(String(10), nullable=True, default="")
    reason = Column(Text, nullable=True, default="")
    evidence = Column(Text, nullable=True, default="")      # JSON
    input_hash = Column(String(64), nullable=True, default="", index=True)
    tokens = Column(Integer, nullable=True, default=0)
    applied = Column(Boolean, nullable=False, default=False)
    created_at = Column(String(40), nullable=False, default="")


class AiWatermark(Base):
    """每个客户已被 AI 分析到的时间水位，避免重复调用。"""

    __tablename__ = "ai_watermarks"

    customer_id = Column(Integer, primary_key=True)
    last_wa_time = Column(Integer, nullable=False, default=0)   # 毫秒
    last_mail_time = Column(Integer, nullable=False, default=0)  # 毫秒
    updated_at = Column(String(40), nullable=False, default="")


class AutoJob(Base):
    """后台「自动设置」任务状态。"""

    __tablename__ = "auto_jobs"

    key = Column(String(40), primary_key=True)
    name = Column(String(80), nullable=False, default="")
    description = Column(Text, nullable=True, default="")
    endpoint = Column(String(200), nullable=True, default="")
    interval_sec = Column(Integer, nullable=False, default=0)
    enabled = Column(Boolean, nullable=False, default=True)
    last_run_at = Column(String(40), nullable=True, default="")
    last_status = Column(String(20), nullable=True, default="")
    last_message = Column(Text, nullable=True, default="")
    next_run_at = Column(String(40), nullable=True, default="")
    updated_at = Column(String(40), nullable=False, default="")


class WaMessage(Base):
    """WhatsApp 聊天记录（孚盟开放平台同步，按消息 code 幂等去重）。"""

    __tablename__ = "wa_messages"

    code = Column(String(120), primary_key=True)          # 消息唯一ID
    session_id = Column(String(120), nullable=False, index=True)  # 客户号_业务员号
    contact_wa = Column(String(40), nullable=False, index=True)   # 业务员（公司方）号码
    cust_wa = Column(String(40), nullable=False, index=True)      # 客户号码
    receive_flag = Column(Integer, nullable=False, default=0)     # 1=客户发来
    msg_type = Column(String(40), nullable=True, default="")
    content = Column(Text, nullable=True, default="")
    msg_time = Column(Integer, nullable=False, default=0, index=True)  # 毫秒时间戳
    push_name = Column(String(120), nullable=True, default="")
    acc_name = Column(String(120), nullable=True, default="")   # 我方账号显示名（如 Eric / Eric Kulon）
    delete_flag = Column(Integer, nullable=False, default=0)
    synced_at = Column(String(40), nullable=False, default="")


class PiRecord(Base):
    """KulonTool 制作 PI 的动作记录（客观依据，用于 PI 阶段判定）。"""

    __tablename__ = "pi_records"

    record_id = Column(String(120), primary_key=True)          # PI 记录ID
    doc_no = Column(String(120), nullable=True, default="")     # PI 发票号
    employee_id = Column(String(40), nullable=True, default="")  # 业务员账号
    employee_name = Column(String(80), nullable=True, default="")
    customer_id = Column(String(80), nullable=True, index=True)  # 孚盟客户编码 bill_code
    customer_name = Column(String(200), nullable=True, default="")
    total_amount = Column(Float, nullable=True, default=0)
    currency = Column(String(16), nullable=True, default="")
    created_at = Column(String(40), nullable=True, default="")
    updated_at = Column(String(40), nullable=True, default="")
    raw = Column(Text, nullable=True, default="")
    synced_at = Column(String(40), nullable=False, default="")


class Staff(Base):
    """人员档案：一个业务员的任职时间段（账号可被多任复用）。

    账号（account）= KulonTool / 孚盟登录账号（如 eud1）；同一账号在不同时间段可对应
    不同的人（A 离职 → B 继承账号），业绩归属按「时间落在哪条记录的 [入职, 离职) 区间」判定。
    """

    __tablename__ = "staff"

    id = Column(Integer, primary_key=True)
    name = Column(String(80), nullable=False)                     # 姓名
    account = Column(String(64), nullable=False, index=True)      # 账号（可复用）
    region = Column(String(60), nullable=True, default="")        # 区域（如 欧洲 / 北美）
    joined_at = Column(String(10), nullable=False, default="")    # 入职日期 YYYY-MM-DD
    left_at = Column(String(10), nullable=True, default="")       # 离职日期，空 = 在职


class DocRecord(Base):
    """KulonTool 报价单 / PI 等单据动作（module = quotation / pi）。"""

    __tablename__ = "doc_records"

    uid = Column(String(160), primary_key=True)                 # module:record_id
    module = Column(String(20), nullable=False, index=True)      # quotation / pi
    record_id = Column(String(120), nullable=True, default="")
    doc_no = Column(String(120), nullable=True, default="")
    employee_id = Column(String(40), nullable=True, default="")
    employee_name = Column(String(80), nullable=True, default="")
    customer_id = Column(String(80), nullable=True, index=True)
    customer_name = Column(String(200), nullable=True, default="")
    bill_code = Column(String(80), nullable=True, default="")  # 孚盟客户编号（KulonTool 后续提供）
    total_amount = Column(Float, nullable=True, default=0)
    currency = Column(String(16), nullable=True, default="")
    created_at = Column(String(40), nullable=True, default="")
    updated_at = Column(String(40), nullable=True, default="")
    raw = Column(Text, nullable=True, default="")
    synced_at = Column(String(40), nullable=False, default="")


Index("ix_customers_status_deleted", Customer.status, Customer.is_deleted)
Index("ix_opportunities_status_stage", Opportunity.status, Opportunity.stage)
Index("ix_pi_records_customer", PiRecord.customer_id)
Index("ix_doc_records_customer", DocRecord.module, DocRecord.customer_id)

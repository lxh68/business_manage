from pydantic import BaseModel, Field


class DispatchIn(BaseModel):
    ownerUsername: str
    note: str = ""


class BatchDispatchIn(BaseModel):
    ids: list[int]
    ownerUsername: str
    note: str = ""


class CustomerUpdateIn(BaseModel):
    company: str | None = None
    country: str | None = None
    industry: str | None = None
    contact: str | None = None
    email: str | None = None
    website: str | None = None
    phone: str | None = None
    whatsapp: str | None = None
    linkedin: str | None = None
    source: str | None = None
    custCode: str | None = None
    custAddr: str | None = None


class CustomerCreateIn(BaseModel):
    company: str
    country: str = ""
    industry: str = ""
    area: str = ""
    contact: str = ""
    email: str  # 必填
    website: str = ""
    phone: str = ""


class TransferIn(BaseModel):
    tier: int
    lifecycleReason: str = ""
    oppNote: str
    stage: str
    match: int = 0
    rating: str = ""
    confirm: bool = False


class OpportunityCreateIn(BaseModel):
    customerId: int | None = None
    company: str = ""
    country: str = ""
    industry: str = ""
    contact: str = ""
    email: str = ""
    website: str = ""
    source: str = ""
    stage: str
    tier: int = 3
    lifecycleReason: str = ""
    oppNote: str
    match: int = 0
    rating: str = ""
    confirm: bool = False


class ApprovalIn(BaseModel):
    note: str = ""


class AdvanceIn(BaseModel):
    reason: str


class StageCorrectIn(BaseModel):
    stage: str
    reason: str = ""


class LifecycleIn(BaseModel):
    tier: int
    reason: str = ""


class AmountIn(BaseModel):
    amount: float = 0


class PaymentIn(BaseModel):
    paid: bool
    reason: str = ""


class WonAtIn(BaseModel):
    wonAt: str          # 成交时间（YYYY-MM-DD 或带时间）
    reason: str = ""


class PoolIn(BaseModel):
    reason: str


class MergeOppIn(BaseModel):
    ids: list[int] = Field(default_factory=list)   # 要并入当前商机卡的其他商机卡（商机ID）
    reason: str = ""


class MergeUndoIn(BaseModel):
    mergeId: int


class EvidenceNoteIn(BaseModel):
    note: str = ""


class OrderItemIn(BaseModel):
    spuId: str = ""
    spuCode: str = ""
    spuName: str = ""
    spuSpec: str = ""
    unit: str = ""
    brandId: str = ""   # 产品品牌：孚盟明细自定义字段 customint1（1=明纬 2=金升阳 7=西门子）
    unitGW: float = 0      # 单箱毛重
    unitVol: float = 0     # 单箱体积
    unitQty: float = 0     # 单箱数量
    grossPer: float = 0    # 单个毛重（customdecimal2）
    volumePer: float = 0   # 单个体积（customdecimal1）
    boxQty: float = 0      # 箱数（可手工改）
    saleQty: float = 0
    salePrice: float = 0
    remarks: str = ""


class OrderCreateIn(BaseModel):
    reason: str
    bill: dict = Field(default_factory=dict)
    items: list[OrderItemIn] = Field(default_factory=list)


class ReopenIn(BaseModel):
    tier: int = 3
    lifecycleReason: str = ""
    stage: str = "需求讨论"
    oppNote: str = ""


class AIAnalysisIn(BaseModel):
    customerId: int | None = None
    company: str = ""
    country: str = ""
    industry: str = ""
    industryKey: str = ""
    contact: str = ""
    email: str = ""
    website: str = ""
    phone: str = ""
    linkedin: str = ""
    source: str = ""
    openCount: int = 0
    clickCount: int = 0
    companyType: str = ""
    products: list[str] = Field(default_factory=list)
    scenarios: list[str] = Field(default_factory=list)


class UserCreateIn(BaseModel):
    username: str
    name: str
    englishName: str = ""
    email: str = ""
    role: str = "member"
    region: str = ""
    department: str = "未分配"
    teamId: int | None = None
    status: str = "active"
    joinedAt: str = ""


class UserUpdateIn(BaseModel):
    username: str | None = None
    name: str | None = None
    englishName: str | None = None
    email: str | None = None
    fumengCtId: str | None = None
    fumengDeptKey: str | None = None
    role: str | None = None
    region: str | None = None
    groupName: str | None = None
    department: str | None = None
    teamId: int | None = None
    status: str | None = None
    joinedAt: str | None = None
    leftAt: str | None = None


class TeamCreateIn(BaseModel):
    name: str
    region: str = ""
    leaderUsername: str | None = None


class TeamUpdateIn(BaseModel):
    name: str | None = None
    region: str | None = None
    leaderUsername: str | None = None


class StaffIn(BaseModel):
    name: str
    account: str
    region: str = ""
    joinedAt: str = ""
    leftAt: str = ""


class StaffUpdateIn(BaseModel):
    name: str | None = None
    account: str | None = None
    region: str | None = None
    joinedAt: str | None = None
    leftAt: str | None = None


class FulmengFetchIn(BaseModel):
    counts: dict[str, int] = Field(default_factory=dict)


class PoolCustomerUpdateIn(BaseModel):
    company: str | None = None
    contact: str | None = None
    email: str | None = None
    website: str | None = None
    country: str | None = None
    area: str | None = None

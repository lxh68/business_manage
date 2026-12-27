from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..access import can_view_customer
from ..auth import current_user
from ..database import get_db
from ..dicts import APPLICATION_SCENARIOS, COMPANY_TYPES, TARGET_INDUSTRIES, TARGET_PRODUCTS
from ..models import Customer, User
from ..schemas import AIAnalysisIn
from ..services.ai import analyze_cached

router = APIRouter(prefix="/api/ai", tags=["ai"])


@router.get("/dicts")
def dicts(_: User = Depends(current_user)):
    return {
        "industries": TARGET_INDUSTRIES,
        "companyTypes": COMPANY_TYPES,
        "products": TARGET_PRODUCTS,
        "scenarios": APPLICATION_SCENARIOS,
    }


@router.post("/customer-analysis")
def customer_analysis(body: AIAnalysisIn, user: User = Depends(current_user),
                      db: Session = Depends(get_db)):
    data = body.model_dump()
    if body.customerId:
        customer = db.get(Customer, body.customerId)
        if not customer or customer.is_deleted:
            raise HTTPException(status_code=404, detail="客户不存在")
        if not can_view_customer(user, customer):
            raise HTTPException(status_code=403, detail="无权分析该客户")
        data.update({
            "company": customer.company,
            "country": customer.country,
            "industry": body.industry or customer.industry,
            "industryKey": body.industryKey or customer.industry_key,
            "contact": body.contact or customer.contact,
            "email": body.email or customer.email,
            "website": body.website or customer.website,
            "phone": body.phone or customer.phone,
            "linkedin": body.linkedin or customer.linkedin,
            "source": body.source or customer.source,
            "openCount": body.openCount or customer.open_count,
            "clickCount": body.clickCount or customer.click_count,
        })
    return analyze_cached(data)

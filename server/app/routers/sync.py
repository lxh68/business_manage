from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..auth import require_admin
from ..database import get_db
from ..models import User
from ..services import push

router = APIRouter(prefix="/api/sync", tags=["sync"])


@router.get("/status")
def status(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    return push.status(db)

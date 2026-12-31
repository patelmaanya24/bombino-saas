from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, text
from typing import List, Optional
from pydantic import BaseModel, Field
import uuid

from database import get_db
from models import Roll

router = APIRouter()

_rolls_lot_date_ready = False


async def ensure_rolls_lot_date_column(db: AsyncSession) -> None:
    """Idempotently add the lot_date column to rolls on existing databases."""
    global _rolls_lot_date_ready
    if _rolls_lot_date_ready:
        return
    await db.execute(text("ALTER TABLE rolls ADD COLUMN IF NOT EXISTS lot_date VARCHAR(40) DEFAULT ''"))
    await db.commit()
    _rolls_lot_date_ready = True


class RollPayload(BaseModel):
    id: Optional[str] = None
    code: str
    company: str
    y: float
    x: float
    status: str = "ONGOING"
    cuts: List[dict] = Field(default_factory=list)
    productId: Optional[str] = None
    lotCode: Optional[str] = None
    lotDate: Optional[str] = ""


class RollUpdate(BaseModel):
    code: Optional[str] = None
    company: Optional[str] = None
    y: Optional[float] = None
    x: Optional[float] = None
    status: Optional[str] = None
    cuts: Optional[List[dict]] = None
    productId: Optional[str] = None
    lotCode: Optional[str] = None
    lotDate: Optional[str] = None


def _serialize_roll(r: Roll) -> dict:
    return {
        "id": r.id,
        "code": r.code,
        "company": r.company,
        "y": float(r.y),
        "x": float(r.x),
        "status": r.status,
        "cuts": r.cuts or [],
        "productId": r.product_id,
        "lotCode": r.lot_code,
        "lotDate": r.lot_date or "",
    }


@router.get("/", summary="List all rolls")
async def list_rolls(db: AsyncSession = Depends(get_db)):
    await ensure_rolls_lot_date_column(db)
    result = await db.execute(select(Roll).where(Roll.is_deleted == False).order_by(Roll.created_at.asc()))
    return [_serialize_roll(r) for r in result.scalars().all()]


@router.post("/", status_code=201, summary="Create a roll")
async def create_roll(payload: RollPayload, db: AsyncSession = Depends(get_db)):
    await ensure_rolls_lot_date_column(db)
    roll = Roll(
        id=payload.id or str(uuid.uuid4()),
        code=payload.code,
        company=payload.company,
        y=payload.y,
        x=payload.x,
        status=payload.status,
        cuts=payload.cuts,
        product_id=payload.productId,
        lot_code=payload.lotCode,
        lot_date=(payload.lotDate or "").strip(),
    )
    db.add(roll)
    await db.commit()
    await db.refresh(roll)
    return _serialize_roll(roll)


@router.post("/batch", status_code=201, summary="Create multiple rolls in a lot")
async def create_rolls_batch(items: List[RollPayload], db: AsyncSession = Depends(get_db)):
    if not items:
        return []
    await ensure_rolls_lot_date_column(db)
    incoming_ids = [p.id for p in items if p.id]
    existing_by_id = {}
    if incoming_ids:
        res = await db.execute(select(Roll).where(Roll.id.in_(incoming_ids)))
        existing_by_id = {r.id: r for r in res.scalars().all()}

    results = []
    new_rows = []
    for payload in items:
        if payload.id and payload.id in existing_by_id:
            results.append(_serialize_roll(existing_by_id[payload.id]))
            continue
        roll = Roll(
            id=payload.id or str(uuid.uuid4()),
            code=payload.code,
            company=payload.company,
            y=payload.y,
            x=payload.x,
            status=payload.status,
            cuts=payload.cuts,
            product_id=payload.productId,
            lot_code=payload.lotCode,
            lot_date=(payload.lotDate or "").strip(),
        )
        db.add(roll)
        new_rows.append(roll)
        results.append(_serialize_roll(roll))

    if new_rows:
        await db.commit()
    return results


@router.patch("/{roll_id}", summary="Update a roll")
async def update_roll(roll_id: str, payload: RollUpdate, db: AsyncSession = Depends(get_db)):
    await ensure_rolls_lot_date_column(db)
    result = await db.execute(select(Roll).where(Roll.id == roll_id, Roll.is_deleted == False))
    roll = result.scalar_one_or_none()
    if not roll:
        raise HTTPException(status_code=404, detail="Roll not found")

    if payload.code is not None:
        roll.code = payload.code
    if payload.company is not None:
        roll.company = payload.company
    if payload.y is not None:
        roll.y = payload.y
    if payload.x is not None:
        roll.x = payload.x
    if payload.status is not None:
        roll.status = payload.status
    if payload.cuts is not None:
        roll.cuts = payload.cuts
    if payload.productId is not None:
        roll.product_id = payload.productId
    if payload.lotCode is not None:
        roll.lot_code = payload.lotCode
    if payload.lotDate is not None:
        roll.lot_date = payload.lotDate.strip()

    await db.commit()
    await db.refresh(roll)
    return _serialize_roll(roll)


@router.delete("/{roll_id}", summary="Soft-delete a roll")
async def delete_roll(roll_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Roll).where(Roll.id == roll_id, Roll.is_deleted == False))
    roll = result.scalar_one_or_none()
    if not roll:
        raise HTTPException(status_code=404, detail="Roll not found")
    roll.is_deleted = True
    await db.commit()
    return {"deleted": True, "id": roll_id}

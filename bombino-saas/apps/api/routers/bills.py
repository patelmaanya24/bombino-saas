from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete
from typing import Optional
from pydantic import BaseModel
import uuid

from database import get_db
from models import Bill

router = APIRouter()


class BillPayload(BaseModel):
    id: Optional[str] = None
    type: str
    customer: str
    address: Optional[str] = None
    code: Optional[str] = None
    y: Optional[float] = None
    x: Optional[float] = None
    ratePerSqm: Optional[float] = None
    units: Optional[int] = None
    totalPrice: float = 0.0
    date: Optional[str] = None
    orderId: Optional[str] = None


def _serialize_bill(b: Bill) -> dict:
    return {
        "id": b.id,
        "type": b.type,
        "customer": b.customer,
        "address": b.address,
        "code": b.code,
        "y": b.y,
        "x": b.x,
        "ratePerSqm": b.rate_per_sqm,
        "units": b.units,
        "totalPrice": float(b.total_price or 0),
        "date": b.date,
        "orderId": b.order_id,
    }


@router.get("/", summary="List all bills")
async def list_bills(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Bill).order_by(Bill.created_at.asc()))
    return [_serialize_bill(b) for b in result.scalars().all()]


@router.post("/", status_code=201, summary="Create a bill")
async def create_bill(payload: BillPayload, db: AsyncSession = Depends(get_db)):
    bill = Bill(
        id=payload.id or str(uuid.uuid4()),
        type=payload.type,
        customer=payload.customer,
        address=payload.address,
        code=payload.code,
        y=payload.y,
        x=payload.x,
        rate_per_sqm=payload.ratePerSqm,
        units=payload.units,
        total_price=payload.totalPrice,
        date=payload.date,
        order_id=payload.orderId,
    )
    db.add(bill)
    await db.commit()
    await db.refresh(bill)
    return _serialize_bill(bill)


@router.delete("/by-order/{order_id}", summary="Delete bills for an order")
async def delete_bills_by_order(order_id: str, db: AsyncSession = Depends(get_db)):
    await db.execute(delete(Bill).where(Bill.order_id == order_id))
    await db.commit()
    return {"deleted": True, "orderId": order_id}


@router.delete("/{bill_id}", summary="Delete a bill")
async def delete_bill(bill_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Bill).where(Bill.id == bill_id))
    bill = result.scalar_one_or_none()
    if not bill:
        raise HTTPException(status_code=404, detail="Bill not found")
    await db.delete(bill)
    await db.commit()
    return {"deleted": True, "id": bill_id}

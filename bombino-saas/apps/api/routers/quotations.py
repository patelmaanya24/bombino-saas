from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
import uuid

from database import get_db
from models import Quotation

router = APIRouter()

_CORE_KEYS = {"id", "company", "customer", "address", "state", "gstin", "items", "totalPrice", "date"}


def _serialize_quotation(q: Quotation) -> dict:
    data = dict(q.extra_data or {})
    data.update({
        "id": q.id,
        "company": q.company,
        "customer": q.customer,
        "address": q.address or "",
        "state": q.state or "",
        "gstin": q.gstin or "",
        "items": q.items or [],
        "totalPrice": float(q.total_price or 0),
        "date": q.date,
    })
    return data


@router.get("/", summary="List all quotations")
async def list_quotations(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Quotation).order_by(Quotation.created_at.asc()))
    return [_serialize_quotation(q) for q in result.scalars().all()]


@router.post("/", status_code=201, summary="Create a quotation")
async def create_quotation(request: Request, db: AsyncSession = Depends(get_db)):
    payload = await request.json()
    extra = {k: v for k, v in payload.items() if k not in _CORE_KEYS}
    q = Quotation(
        id=str(payload.get("id") or uuid.uuid4()),
        company=payload.get("company", "Bombino"),
        customer=payload.get("customer", ""),
        address=payload.get("address"),
        state=payload.get("state"),
        gstin=payload.get("gstin"),
        items=payload.get("items") or [],
        total_price=float(payload.get("totalPrice") or 0),
        date=payload.get("date"),
        extra_data=extra,
    )
    db.add(q)
    await db.commit()
    await db.refresh(q)
    return _serialize_quotation(q)


@router.patch("/{quotation_id}", summary="Update a quotation")
async def update_quotation(quotation_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Quotation).where(Quotation.id == quotation_id))
    q = result.scalar_one_or_none()
    if not q:
        raise HTTPException(status_code=404, detail="Quotation not found")

    payload = await request.json()
    if "customer" in payload:
        q.customer = payload["customer"]
    if "address" in payload:
        q.address = payload["address"]
    if "state" in payload:
        q.state = payload["state"]
    if "gstin" in payload:
        q.gstin = payload["gstin"]
    if "items" in payload:
        q.items = payload["items"]
    if "totalPrice" in payload:
        q.total_price = float(payload["totalPrice"])
    if "date" in payload:
        q.date = payload["date"]

    extra = dict(q.extra_data or {})
    for k, v in payload.items():
        if k not in _CORE_KEYS:
            extra[k] = v
    q.extra_data = extra

    await db.commit()
    await db.refresh(q)
    return _serialize_quotation(q)


@router.delete("/{quotation_id}", summary="Delete a quotation")
async def delete_quotation(quotation_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Quotation).where(Quotation.id == quotation_id))
    q = result.scalar_one_or_none()
    if not q:
        raise HTTPException(status_code=404, detail="Quotation not found")
    await db.delete(q)
    await db.commit()
    return {"deleted": True, "id": quotation_id}

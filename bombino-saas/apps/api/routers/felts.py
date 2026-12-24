from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List, Optional
from pydantic import BaseModel
import uuid

from database import get_db
from models import Felt

router = APIRouter()


class FeltPayload(BaseModel):
    id: Optional[str] = None
    code: str
    company: str
    units: int = 0
    productId: Optional[str] = None
    lotCode: Optional[str] = None


class FeltUpdate(BaseModel):
    code: Optional[str] = None
    company: Optional[str] = None
    units: Optional[int] = None
    productId: Optional[str] = None
    lotCode: Optional[str] = None


def _serialize_felt(f: Felt) -> dict:
    return {
        "id": f.id,
        "code": f.code,
        "company": f.company,
        "units": int(f.units),
        "productId": f.product_id,
        "lotCode": f.lot_code,
    }


@router.get("/", summary="List all felts")
async def list_felts(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Felt).where(Felt.is_deleted == False).order_by(Felt.created_at.asc()))
    return [_serialize_felt(f) for f in result.scalars().all()]


@router.post("/", status_code=201, summary="Create a felt")
async def create_felt(payload: FeltPayload, db: AsyncSession = Depends(get_db)):
    felt = Felt(
        id=payload.id or str(uuid.uuid4()),
        code=payload.code,
        company=payload.company,
        units=payload.units,
        product_id=payload.productId,
        lot_code=payload.lotCode,
    )
    db.add(felt)
    await db.commit()
    await db.refresh(felt)
    return _serialize_felt(felt)


@router.post("/batch", status_code=201, summary="Create multiple felts in a lot")
async def create_felts_batch(items: List[FeltPayload], db: AsyncSession = Depends(get_db)):
    if not items:
        return []
    incoming_ids = [p.id for p in items if p.id]
    existing_by_id = {}
    if incoming_ids:
        res = await db.execute(select(Felt).where(Felt.id.in_(incoming_ids)))
        existing_by_id = {f.id: f for f in res.scalars().all()}

    results = []
    new_rows = []
    for payload in items:
        if payload.id and payload.id in existing_by_id:
            results.append(_serialize_felt(existing_by_id[payload.id]))
            continue
        felt = Felt(
            id=payload.id or str(uuid.uuid4()),
            code=payload.code,
            company=payload.company,
            units=payload.units,
            product_id=payload.productId,
            lot_code=payload.lotCode,
        )
        db.add(felt)
        new_rows.append(felt)
        results.append(_serialize_felt(felt))

    if new_rows:
        await db.commit()
    return results


@router.patch("/{felt_id}", summary="Update a felt")
async def update_felt(felt_id: str, payload: FeltUpdate, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Felt).where(Felt.id == felt_id, Felt.is_deleted == False))
    felt = result.scalar_one_or_none()
    if not felt:
        raise HTTPException(status_code=404, detail="Felt not found")

    if payload.code is not None:
        felt.code = payload.code
    if payload.company is not None:
        felt.company = payload.company
    if payload.units is not None:
        felt.units = payload.units
    if payload.productId is not None:
        felt.product_id = payload.productId
    if payload.lotCode is not None:
        felt.lot_code = payload.lotCode

    await db.commit()
    await db.refresh(felt)
    return _serialize_felt(felt)


@router.delete("/{felt_id}", summary="Soft-delete a felt")
async def delete_felt(felt_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Felt).where(Felt.id == felt_id, Felt.is_deleted == False))
    felt = result.scalar_one_or_none()
    if not felt:
        raise HTTPException(status_code=404, detail="Felt not found")
    felt.is_deleted = True
    await db.commit()
    return {"deleted": True, "id": felt_id}

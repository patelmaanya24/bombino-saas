from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, text
from typing import List, Optional
from pydantic import BaseModel
import uuid

from database import get_db
from models import Felt

router = APIRouter()

_felts_lot_date_ready = False
_felts_code_ready = False


async def ensure_felts_lot_date_column(db: AsyncSession) -> None:
    """Idempotently add the lot_date column to felts on existing databases."""
    global _felts_lot_date_ready
    if _felts_lot_date_ready:
        return
    await db.execute(text("ALTER TABLE felts ADD COLUMN IF NOT EXISTS lot_date VARCHAR(40) DEFAULT ''"))
    await db.commit()
    _felts_lot_date_ready = True


async def ensure_felts_code_column(db: AsyncSession) -> None:
    """Idempotently add felt_code to felts and backfill blank rows per lot starting from 1."""
    global _felts_code_ready
    if _felts_code_ready:
        return
    await db.execute(text("ALTER TABLE felts ADD COLUMN IF NOT EXISTS felt_code VARCHAR(40) DEFAULT ''"))
    await db.execute(text("""
        WITH max_codes AS (
            SELECT COALESCE(lot_code, '') AS lk,
                   COALESCE(MAX(CASE WHEN felt_code ~ '^[0-9]+$' THEN felt_code::int ELSE 0 END), 0) AS max_c
            FROM felts
            WHERE is_deleted = false
            GROUP BY COALESCE(lot_code, '')
        ),
        numbered AS (
            SELECT f.id,
                   COALESCE(mc.max_c, 0) + ROW_NUMBER() OVER (
                       PARTITION BY COALESCE(f.lot_code, '')
                       ORDER BY f.created_at ASC, f.id ASC
                   ) AS next_c
            FROM felts f
            LEFT JOIN max_codes mc ON mc.lk = COALESCE(f.lot_code, '')
            WHERE f.is_deleted = false AND (f.felt_code IS NULL OR f.felt_code = '')
        )
        UPDATE felts f
        SET felt_code = n.next_c::text,
            updated_at = NOW()
        FROM numbered n
        WHERE f.id = n.id
    """))
    await db.commit()
    _felts_code_ready = True


async def _get_max_felt_code_for_lot(db: AsyncSession, lot_code: Optional[str]) -> int:
    key = (lot_code or "").strip()
    if key:
        res = await db.execute(
            select(Felt.felt_code).where(Felt.is_deleted == False, Felt.lot_code == key)
        )
    else:
        res = await db.execute(
            select(Felt.felt_code).where(
                Felt.is_deleted == False,
                (Felt.lot_code == None) | (Felt.lot_code == ""),
            )
        )
    max_num = 0
    for val in res.scalars().all():
        s = (val or "").strip()
        if s.isdigit():
            max_num = max(max_num, int(s))
    return max_num


class FeltPayload(BaseModel):
    id: Optional[str] = None
    code: str
    feltCode: Optional[str] = ""
    company: str
    units: int = 0
    productId: Optional[str] = None
    lotCode: Optional[str] = None
    lotDate: Optional[str] = ""


class FeltUpdate(BaseModel):
    code: Optional[str] = None
    feltCode: Optional[str] = None
    company: Optional[str] = None
    units: Optional[int] = None
    productId: Optional[str] = None
    lotCode: Optional[str] = None
    lotDate: Optional[str] = None


def _serialize_felt(f: Felt) -> dict:
    return {
        "id": f.id,
        "code": f.code,
        "feltCode": f.felt_code or "",
        "company": f.company,
        "units": int(f.units),
        "productId": f.product_id,
        "lotCode": f.lot_code,
        "lotDate": f.lot_date or "",
    }


@router.get("/", summary="List all felts")
async def list_felts(db: AsyncSession = Depends(get_db)):
    await ensure_felts_lot_date_column(db)
    await ensure_felts_code_column(db)
    result = await db.execute(select(Felt).where(Felt.is_deleted == False).order_by(Felt.created_at.asc()))
    return [_serialize_felt(f) for f in result.scalars().all()]


@router.post("/", status_code=201, summary="Create a felt")
async def create_felt(payload: FeltPayload, db: AsyncSession = Depends(get_db)):
    await ensure_felts_lot_date_column(db)
    await ensure_felts_code_column(db)
    felt_code = (payload.feltCode or "").strip()
    if not felt_code:
        felt_code = str(await _get_max_felt_code_for_lot(db, payload.lotCode) + 1)
    felt = Felt(
        id=payload.id or str(uuid.uuid4()),
        code=payload.code,
        felt_code=felt_code,
        company=payload.company,
        units=payload.units,
        product_id=payload.productId,
        lot_code=payload.lotCode,
        lot_date=(payload.lotDate or "").strip(),
    )
    db.add(felt)
    await db.commit()
    await db.refresh(felt)
    return _serialize_felt(felt)


@router.post("/batch", status_code=201, summary="Create multiple felts in a lot")
async def create_felts_batch(items: List[FeltPayload], db: AsyncSession = Depends(get_db)):
    if not items:
        return []
    await ensure_felts_lot_date_column(db)
    await ensure_felts_code_column(db)
    incoming_ids = [p.id for p in items if p.id]
    existing_by_id = {}
    if incoming_ids:
        res = await db.execute(select(Felt).where(Felt.id.in_(incoming_ids)))
        existing_by_id = {f.id: f for f in res.scalars().all()}

    next_by_lot: dict[str, int] = {}
    results = []
    new_rows = []
    for payload in items:
        if payload.id and payload.id in existing_by_id:
            results.append(_serialize_felt(existing_by_id[payload.id]))
            continue
        lot_key = (payload.lotCode or "").strip()
        if lot_key not in next_by_lot:
            next_by_lot[lot_key] = await _get_max_felt_code_for_lot(db, lot_key)
        felt_code = (payload.feltCode or "").strip()
        if not felt_code:
            next_by_lot[lot_key] += 1
            felt_code = str(next_by_lot[lot_key])
        elif felt_code.isdigit():
            next_by_lot[lot_key] = max(next_by_lot[lot_key], int(felt_code))
        felt = Felt(
            id=payload.id or str(uuid.uuid4()),
            code=payload.code,
            felt_code=felt_code,
            company=payload.company,
            units=payload.units,
            product_id=payload.productId,
            lot_code=payload.lotCode,
            lot_date=(payload.lotDate or "").strip(),
        )
        db.add(felt)
        new_rows.append(felt)
        results.append(_serialize_felt(felt))

    if new_rows:
        await db.commit()
    return results


@router.patch("/{felt_id}", summary="Update a felt")
async def update_felt(felt_id: str, payload: FeltUpdate, db: AsyncSession = Depends(get_db)):
    await ensure_felts_lot_date_column(db)
    await ensure_felts_code_column(db)
    result = await db.execute(select(Felt).where(Felt.id == felt_id, Felt.is_deleted == False))
    felt = result.scalar_one_or_none()
    if not felt:
        raise HTTPException(status_code=404, detail="Felt not found")

    if payload.code is not None:
        felt.code = payload.code
    if payload.feltCode is not None:
        felt.felt_code = payload.feltCode.strip()
    if payload.company is not None:
        felt.company = payload.company
    if payload.units is not None:
        felt.units = payload.units
    if payload.productId is not None:
        felt.product_id = payload.productId
    if payload.lotCode is not None:
        felt.lot_code = payload.lotCode
    if payload.lotDate is not None:
        felt.lot_date = payload.lotDate.strip()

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

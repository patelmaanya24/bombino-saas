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
    """Idempotently add felt_code, split multi-unit felts into individual 1-unit pieces, and backfill unique codes per lot."""
    global _felts_code_ready
    if _felts_code_ready:
        return
    await db.execute(text("ALTER TABLE felts ADD COLUMN IF NOT EXISTS felt_code VARCHAR(40) DEFAULT ''"))

    # 1. Split any existing multi-unit felt rows (units > 1) into individual 1-unit rows
    #    while preserving the original row's id so existing orders/FKs remain intact.
    split_count = (await db.execute(text("SELECT COUNT(*) FROM felts WHERE is_deleted = false AND units > 1"))).scalar_one()
    if split_count and int(split_count) > 0:
        await db.execute(text("""
            INSERT INTO felts (id, code, felt_code, company, units, product_id, lot_code, lot_date, is_deleted, created_at, updated_at)
            SELECT f.id || '_p' || g.n::text,
                   f.code,
                   '',
                   f.company,
                   1,
                   f.product_id,
                   f.lot_code,
                   COALESCE(f.lot_date, ''),
                   false,
                   f.created_at,
                   NOW()
            FROM felts f
            CROSS JOIN LATERAL generate_series(2, f.units) AS g(n)
            WHERE f.is_deleted = false AND f.units > 1
            ON CONFLICT (id) DO NOTHING
        """))
        await db.execute(text("""
            UPDATE felts
            SET units = 1,
                updated_at = NOW()
            WHERE is_deleted = false AND units > 1
        """))

    # 2. Backfill blank felt_code rows per lot, continuing from max existing numeric code (starting at 1).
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

    # 3. Guarantee uniqueness per lot: if any lot still has duplicate felt_code values, re-number that lot from 1.
    await db.execute(text("""
        WITH dup_lots AS (
            SELECT COALESCE(lot_code, '') AS lk
            FROM felts
            WHERE is_deleted = false
            GROUP BY COALESCE(lot_code, ''), COALESCE(felt_code, '')
            HAVING COUNT(*) > 1
        ),
        renumbered AS (
            SELECT f.id,
                   ROW_NUMBER() OVER (
                       PARTITION BY COALESCE(f.lot_code, '')
                       ORDER BY
                           CASE WHEN f.felt_code ~ '^[0-9]+$' THEN f.felt_code::int ELSE 2147483647 END ASC,
                           f.created_at ASC,
                           f.id ASC
                   ) AS next_c
            FROM felts f
            WHERE f.is_deleted = false AND COALESCE(f.lot_code, '') IN (SELECT lk FROM dup_lots)
        )
        UPDATE felts f
        SET felt_code = r.next_c::text,
            updated_at = NOW()
        FROM renumbered r
        WHERE f.id = r.id
    """))

    await db.commit()
    _felts_code_ready = True


def _felt_sort_key(f: Felt):
    s = (f.felt_code or "").strip()
    num = int(s) if s.isdigit() else float("inf")
    return (f.lot_code or "", num, s, str(f.created_at or ""), f.id)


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
    result = await db.execute(select(Felt).where(Felt.is_deleted == False))
    rows = sorted(result.scalars().all(), key=_felt_sort_key)
    return [_serialize_felt(f) for f in rows]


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
    # Build potential IDs (including expanded piece IDs for idempotency)
    potential_ids = []
    for p in items:
        if p.id:
            potential_ids.append(p.id)
            if p.units and p.units > 1:
                for piece_idx in range(2, p.units + 1):
                    potential_ids.append(f"{p.id}_p{piece_idx}")
    existing_by_id = {}
    if potential_ids:
        res = await db.execute(select(Felt).where(Felt.id.in_(potential_ids)))
        existing_by_id = {f.id: f for f in res.scalars().all()}

    next_by_lot: dict[str, int] = {}
    results = []
    new_rows = []
    for payload in items:
        lot_key = (payload.lotCode or "").strip()
        if lot_key not in next_by_lot:
            next_by_lot[lot_key] = await _get_max_felt_code_for_lot(db, lot_key)

        piece_count = max(1, int(payload.units)) if payload.units and payload.units > 1 else 1
        base_code_str = (payload.feltCode or "").strip()
        base_num = int(base_code_str) if base_code_str.isdigit() else None
        base_id = payload.id or str(uuid.uuid4())

        for piece_idx in range(1, piece_count + 1):
            piece_id = base_id if piece_idx == 1 else f"{base_id}_p{piece_idx}"
            if piece_id in existing_by_id:
                results.append(_serialize_felt(existing_by_id[piece_id]))
                continue
            if piece_idx == 1 and base_code_str:
                felt_code = base_code_str
                if base_num is not None:
                    next_by_lot[lot_key] = max(next_by_lot[lot_key], base_num)
            elif piece_idx > 1 and base_num is not None:
                felt_code = str(base_num + piece_idx - 1)
                next_by_lot[lot_key] = max(next_by_lot[lot_key], base_num + piece_idx - 1)
            else:
                next_by_lot[lot_key] += 1
                felt_code = str(next_by_lot[lot_key])

            felt = Felt(
                id=piece_id,
                code=payload.code,
                felt_code=felt_code,
                company=payload.company,
                units=1 if piece_count > 1 else payload.units,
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

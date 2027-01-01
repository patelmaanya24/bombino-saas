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
_felts_reorder_meta_ready = False


async def ensure_felts_reorder_meta_column(db: AsyncSession) -> None:
    """Idempotently add reorder_meta JSON column to felts so reorder invoice eligibility syncs across devices."""
    global _felts_reorder_meta_ready
    if _felts_reorder_meta_ready:
        return
    await db.execute(text("ALTER TABLE felts ADD COLUMN IF NOT EXISTS reorder_meta JSON DEFAULT '{}'::json"))
    await db.commit()
    _felts_reorder_meta_ready = True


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
    reorderMeta: Optional[dict] = None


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
        "reorderMeta": f.reorder_meta or {},
    }


@router.get("/", summary="List all felts")
async def list_felts(db: AsyncSession = Depends(get_db)):
    await ensure_felts_lot_date_column(db)
    await ensure_felts_code_column(db)
    await ensure_felts_reorder_meta_column(db)
    result = await db.execute(select(Felt).where(Felt.is_deleted == False))
    rows = sorted(result.scalars().all(), key=_felt_sort_key)
    return [_serialize_felt(f) for f in rows]


@router.post("/", status_code=201, summary="Create a felt")
async def create_felt(payload: FeltPayload, db: AsyncSession = Depends(get_db)):
    await ensure_felts_lot_date_column(db)
    await ensure_felts_code_column(db)
    await ensure_felts_reorder_meta_column(db)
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
    await ensure_felts_reorder_meta_column(db)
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
    await ensure_felts_reorder_meta_column(db)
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
    if payload.reorderMeta is not None:
        felt.reorder_meta = payload.reorderMeta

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


def _parse_felt_dims_mm(text_val: str) -> Optional[tuple]:
    """Extract (length_mm, width_mm, thickness_mm) ignoring spacing, quotes, or feet/inch notes."""
    import re
    s = (text_val or "").strip()
    lm = re.match(r"^\s*(\d+)", s)
    wm = re.search(r"[xX×]\s*(\d+)", s)
    tm = re.search(r"(\d+)\s*[mM]{2}\s*$", s)
    if not (lm and wm and tm):
        return None
    return (int(lm.group(1)), int(wm.group(1)), int(tm.group(1)))


class FeltBulkRow(BaseModel):
    feltCode: str
    code: str
    units: int = 1
    clientName: Optional[str] = ""
    saleDate: Optional[str] = ""
    price: Optional[float] = 0.0
    note: Optional[str] = ""


class FeltBulkSyncPayload(BaseModel):
    lotCode: str
    lotDate: Optional[str] = ""
    company: str = "TKB Impex"
    productId: Optional[str] = None
    mode: str = "auto"  # 'auto' | 'create' | 'reorder'
    rows: List[FeltBulkRow]


@router.post("/bulk-sync", summary="Create or reorder a felt lot from a parsed table")
async def bulk_sync_felt_lot(payload: FeltBulkSyncPayload, db: AsyncSession = Depends(get_db)):
    await ensure_felts_lot_date_column(db)
    await ensure_felts_code_column(db)
    await ensure_felts_reorder_meta_column(db)

    lot_code = (payload.lotCode or "").strip()
    if not lot_code:
        raise HTTPException(status_code=400, detail="Lot code is required.")
    if not payload.rows:
        raise HTTPException(status_code=400, detail="At least one felt row is required.")
    mode = (payload.mode or "auto").strip().lower()
    if mode not in ("auto", "create", "reorder"):
        raise HTTPException(status_code=400, detail="Invalid mode. Use auto, create, or reorder.")

    res = await db.execute(
        select(Felt).where(Felt.is_deleted == False, Felt.lot_code == lot_code)
    )
    existing = list(res.scalars().all())
    effective_mode = ("reorder" if existing else "create") if mode == "auto" else mode

    if effective_mode == "create":
        new_rows = []
        for idx, r in enumerate(payload.rows, start=1):
            fc = (r.feltCode or "").strip() or str(idx)
            dims = (r.code or "").strip()
            if not dims:
                raise HTTPException(status_code=400, detail=f"Row {idx} is missing dimensions.")
            units = 0 if int(r.units) <= 0 else 1
            felt = Felt(
                id=f"lot_{lot_code}_{fc}_{uuid.uuid4().hex[:6]}",
                code=dims,
                felt_code=fc,
                company=(payload.company or "TKB Impex").strip(),
                units=units,
                product_id=payload.productId or None,
                lot_code=lot_code,
                lot_date=(payload.lotDate or "").strip(),
            )
            db.add(felt)
            new_rows.append(felt)
        await db.commit()
        new_rows.sort(key=_felt_sort_key)
        return {
            "mode": "create",
            "lotCode": lot_code,
            "created": len(new_rows),
            "updated": 0,
            "unmatched": [],
            "felts": [_serialize_felt(f) for f in new_rows],
        }

    # Reorder existing lot in place so orders/bills/FKs stay intact
    if not existing:
        raise HTTPException(status_code=404, detail=f"No existing felts found for lot '{lot_code}'.")

    from collections import defaultdict
    from models import Order as OrderModel

    # Find which felts already have an active (non-reversed) order so we never flag already-billed items
    existing_ids = {f.id for f in existing}
    ordered_felt_ids: set = set()
    try:
        o_res = await db.execute(select(OrderModel.felt_id, OrderModel.items, OrderModel.status).where(OrderModel.reversed == False))
        for o_felt_id, o_items, o_status in o_res.all():
            if o_status == "REVERSED":
                continue
            if o_felt_id and o_felt_id in existing_ids:
                ordered_felt_ids.add(o_felt_id)
            if isinstance(o_items, list):
                for it in o_items:
                    if isinstance(it, dict) and it.get("type") == "Felt" and it.get("itemId") in existing_ids:
                        ordered_felt_ids.add(it.get("itemId"))
    except Exception:
        pass

    slots_by_dims: dict = defaultdict(list)
    for idx, r in enumerate(payload.rows, start=1):
        dims_key = _parse_felt_dims_mm(r.code)
        fc = (r.feltCode or "").strip() or str(idx)
        if not dims_key:
            raise HTTPException(status_code=400, detail=f"Row {fc}: could not parse dimensions '{r.code}'.")
        slots_by_dims[dims_key].append((fc, int(r.units) <= 0, int(fc) if fc.isdigit() else idx, r))

    existing_by_dims: dict = defaultdict(list)
    unparsed_existing: list = []
    for f in existing:
        dk = _parse_felt_dims_mm(f.code)
        if dk:
            existing_by_dims[dk].append(f)
        else:
            unparsed_existing.append(f)

    updated = 0
    unmatched = []
    lot_date_val = (payload.lotDate or "").strip()

    for dk, slots in slots_by_dims.items():
        # Prefer sold slots first so sold DB rows (units == 0) land on sold codes
        slots.sort(key=lambda s: (0 if s[1] else 1, s[2]))
        matches = existing_by_dims.pop(dk, [])
        matches.sort(key=lambda f: (0 if int(f.units) == 0 else 1, f.id))
        for i, slot in enumerate(slots):
            fc, slot_is_sold, _, slot_row = slot
            if i < len(matches):
                f = matches[i]
                f.felt_code = fc
                if slot_is_sold and int(f.units) > 0:
                    f.units = 0
                if lot_date_val:
                    f.lot_date = lot_date_val
                # Persist reorder invoice eligibility in DB so it works across all devices/logins
                if (slot_is_sold or int(f.units) == 0) and f.id not in ordered_felt_ids:
                    f.reorder_meta = {
                        "eligible": True,
                        "clientName": (slot_row.clientName or slot_row.note or "").strip(),
                        "saleDate": (slot_row.saleDate or "").strip(),
                        "price": float(slot_row.price or 0.0),
                    }
                else:
                    f.reorder_meta = {}
                updated += 1
            else:
                unmatched.append({"feltCode": fc, "dims": f"{dk[0]}x{dk[1]}x{dk[2]}mm", "reason": "No matching existing piece"})
        for extra in matches[len(slots):]:
            unmatched.append({"feltCode": extra.felt_code or "", "dims": f"{dk[0]}x{dk[1]}x{dk[2]}mm", "reason": "Extra existing piece not in table"})

    for dk, leftovers in existing_by_dims.items():
        for extra in leftovers:
            unmatched.append({"feltCode": extra.felt_code or "", "dims": f"{dk[0]}x{dk[1]}x{dk[2]}mm", "reason": "Existing dimension not in table"})
    for extra in unparsed_existing:
        unmatched.append({"feltCode": extra.felt_code or "", "dims": extra.code, "reason": "Could not parse existing dimensions"})

    await db.commit()
    existing.sort(key=_felt_sort_key)
    return {
        "mode": "reorder",
        "lotCode": lot_code,
        "created": 0,
        "updated": updated,
        "unmatched": unmatched,
        "felts": [_serialize_felt(f) for f in existing],
    }

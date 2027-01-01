from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from datetime import datetime, timezone
import uuid

from database import get_db
from models import Order, Bill

router = APIRouter()

_CORE_KEYS = {
    "id", "type", "company", "customer", "address", "state", "gstin",
    "status", "items", "rollId", "feltId", "code", "y", "x", "corner",
    "units", "ratePerSqm", "totalPrice", "productId", "date", "reversed",
}

_TRANSIENT_KEYS = {"_billBase64", "_challanBase64", "_inventoryApplied"}


def _serialize_order(o: Order) -> dict:
    items = o.items or []
    first = items[0] if items else {}
    code = o.code or (", ".join(it.get("code", "") for it in items if it.get("code")) or None)
    data = {k: v for k, v in (o.extra_data or {}).items() if k not in _TRANSIENT_KEYS}
    inv_date = str(((o.extra_data or {}).get("docFields") or {}).get("i_invoiceDate") or "").strip()
    data.update({
        "id": o.id,
        "type": o.type,
        "company": o.company,
        "customer": o.customer,
        "address": o.address or "",
        "state": o.state or "",
        "gstin": o.gstin or "",
        "status": o.status,
        "items": items,
        "rollId": o.roll_id or (first.get("itemId") if first.get("type") == "Roll" else None),
        "feltId": o.felt_id or (first.get("itemId") if first.get("type") == "Felt" else None),
        "code": code,
        "y": o.y if o.y is not None else first.get("y"),
        "x": o.x if o.x is not None else first.get("x"),
        "corner": o.corner or first.get("corner"),
        "units": o.units if o.units is not None else first.get("units"),
        "ratePerSqm": o.rate_per_sqm if o.rate_per_sqm is not None else first.get("ratePerSqm"),
        "totalPrice": float(o.total_price or 0),
        "productId": o.product_id,
        "date": inv_date or o.date,
        "reversed": bool(o.reversed),
    })
    return data


@router.get("/", summary="List all orders")
async def list_orders(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Order).order_by(Order.created_at.asc()))
    return [_serialize_order(o) for o in result.scalars().all()]


@router.post("/", status_code=201, summary="Create an order")
async def create_order(request: Request, db: AsyncSession = Depends(get_db)):
    payload = await request.json()
    extra = {k: v for k, v in payload.items() if k not in _CORE_KEYS and k not in _TRANSIENT_KEYS}
    inv_date = str(((extra.get("docFields") or {}).get("i_invoiceDate") or "")).strip()
    order = Order(
        id=str(payload.get("id") or uuid.uuid4()),
        type=payload.get("type", "Roll"),
        company=payload.get("company", "Bombino"),
        customer=payload.get("customer", ""),
        address=payload.get("address"),
        state=payload.get("state"),
        gstin=payload.get("gstin"),
        status=payload.get("status", "PENDING"),
        items=payload.get("items") or [],
        roll_id=payload.get("rollId"),
        felt_id=payload.get("feltId"),
        code=payload.get("code"),
        y=payload.get("y"),
        x=payload.get("x"),
        corner=payload.get("corner"),
        units=payload.get("units"),
        rate_per_sqm=payload.get("ratePerSqm"),
        total_price=float(payload.get("totalPrice") or 0),
        product_id=payload.get("productId"),
        date=inv_date or payload.get("date"),
        reversed=bool(payload.get("reversed", False)),
        extra_data=extra,
    )
    db.add(order)
    await db.commit()
    await db.refresh(order)
    return _serialize_order(order)


@router.patch("/{order_id}", summary="Update an order")
async def update_order(order_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    payload = await request.json()
    if "type" in payload and payload["type"]:
        order.type = payload["type"]
    if "company" in payload and payload["company"]:
        order.company = payload["company"]
    if "customer" in payload:
        clean_customer = str(payload["customer"] or "").strip()
        if not clean_customer:
            raise HTTPException(status_code=400, detail="Customer name cannot be empty")
        order.customer = clean_customer
    if "address" in payload:
        order.address = payload["address"]
    if "state" in payload:
        order.state = payload["state"]
    if "gstin" in payload:
        order.gstin = payload["gstin"]
    if "status" in payload:
        order.status = payload["status"]
        if payload["status"] == "FULFILLED":
            order.fulfilled_at = datetime.now(timezone.utc)
    if "reversed" in payload:
        order.reversed = bool(payload["reversed"])
    if "items" in payload:
        order.items = payload["items"]
    if "rollId" in payload:
        order.roll_id = payload["rollId"]
    if "feltId" in payload:
        order.felt_id = payload["feltId"]
    if "code" in payload:
        order.code = payload["code"]
    if "y" in payload:
        order.y = float(payload["y"]) if payload["y"] not in (None, "") else None
    if "x" in payload:
        order.x = float(payload["x"]) if payload["x"] not in (None, "") else None
    if "corner" in payload:
        order.corner = payload["corner"]
    if "units" in payload:
        order.units = int(payload["units"]) if payload["units"] not in (None, "") else None
    if "ratePerSqm" in payload:
        order.rate_per_sqm = float(payload["ratePerSqm"]) if payload["ratePerSqm"] not in (None, "") else None
    if "totalPrice" in payload:
        tp = float(payload["totalPrice"] or 0)
        if tp < 0:
            raise HTTPException(status_code=400, detail="Total price cannot be negative")
        order.total_price = tp
    if "productId" in payload:
        order.product_id = payload["productId"]
    if "date" in payload:
        order.date = payload["date"]

    extra = {k: v for k, v in (order.extra_data or {}).items() if k not in _TRANSIENT_KEYS}
    for k, v in payload.items():
        if k not in _CORE_KEYS and k not in _TRANSIENT_KEYS:
            extra[k] = v

    # Keep order.date, docFields.i_invoiceDate, and linked Bill.date synchronized
    doc_fields = dict(extra.get("docFields") or {})
    inv_date = str(doc_fields.get("i_invoiceDate") or "").strip()
    if "docFields" in payload and inv_date:
        order.date = inv_date
    elif "date" in payload and payload["date"]:
        clean_date = str(payload["date"]).strip()
        if doc_fields or "docFields" in extra:
            doc_fields["i_invoiceDate"] = clean_date
            extra["docFields"] = doc_fields

    order.extra_data = extra

    synced_date = str(inv_date or order.date or "").strip()
    if synced_date and ("date" in payload or ("docFields" in payload and inv_date)):
        await db.execute(update(Bill).where(Bill.order_id == order_id).values(date=synced_date))

    await db.commit()
    await db.refresh(order)
    return _serialize_order(order)


@router.delete("/{order_id}", summary="Delete an order")
async def delete_order(order_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    await db.delete(order)
    await db.commit()
    return {"deleted": True, "id": order_id}

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import Optional
from pydantic import BaseModel
from decimal import Decimal
import uuid

from database import get_db
from models import Order
from services.gst_service import calculate_gst
from services.number_to_words import number_to_words

router = APIRouter()


# ── Schema ─────────────────────────────────────────────────────────────────

class BillResponse(BaseModel):
    order_id: uuid.UUID
    order_number: str
    order_type: str
    company: str

    # Customer
    customer_name: str
    customer_address: Optional[str]
    customer_state: Optional[str]
    customer_gstin: Optional[str]

    # Line item
    cut_y: Optional[float]
    cut_x: Optional[float]
    units: Optional[int]
    rate: float

    # GST breakdown
    hsn_code: str
    taxable_amount: float
    cgst: float
    sgst: float
    igst: float
    total_tax: float
    grand_total: int
    amount_in_words: str


# ── Endpoints ──────────────────────────────────────────────────────────────

@router.get("/{order_id}", response_model=BillResponse, summary="Generate bill data for an order")
async def get_bill(order_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return _build_bill(order)


@router.post("/{order_id}/regenerate", response_model=BillResponse, summary="Idempotent bill regeneration")
async def regenerate_bill(order_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """Re-computes and returns the bill for an existing order. Idempotent."""
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return _build_bill(order)


# ── Internal helper ────────────────────────────────────────────────────────

def _build_bill(order: Order) -> BillResponse:
    gst = calculate_gst(
        base_amount=Decimal(str(order.total_price)),
        client_state=order.customer_state or "",
        product_type=order.order_type,  # "Roll" or "Felt"
    )
    return BillResponse(
        order_id=order.id,
        order_number=order.order_number,
        order_type=order.order_type,
        company=order.company,
        customer_name=order.customer_name,
        customer_address=order.customer_address,
        customer_state=order.customer_state,
        customer_gstin=order.customer_gstin,
        cut_y=float(order.cut_y) if order.cut_y is not None else None,
        cut_x=float(order.cut_x) if order.cut_x is not None else None,
        units=order.units,
        rate=float(order.rate),
        hsn_code=gst["hsn_code"],
        taxable_amount=gst["taxable_amount"],
        cgst=gst["cgst"],
        sgst=gst["sgst"],
        igst=gst["igst"],
        total_tax=gst["total_tax"],
        grand_total=gst["grand_total"],
        amount_in_words=number_to_words(gst["grand_total"]),
    )

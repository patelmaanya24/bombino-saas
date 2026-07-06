from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from typing import List, Optional, Literal
from pydantic import BaseModel, Field
from decimal import Decimal
from datetime import datetime, timezone
import uuid

from database import get_db
from models import Order, Roll, Felt

router = APIRouter()


# ── Schemas ────────────────────────────────────────────────────────────────

class OrderCreate(BaseModel):
    order_type: Literal["Roll", "Felt"]
    client_id: Optional[uuid.UUID] = None
    customer_name: str = Field(..., max_length=150)
    customer_address: Optional[str] = None
    customer_state: Optional[str] = Field(None, max_length=80)
    customer_gstin: Optional[str] = Field(None, max_length=20)
    # Roll-specific
    roll_id: Optional[uuid.UUID] = None
    cut_y: Optional[float] = None
    cut_x: Optional[float] = None
    corner: Optional[Literal["TL", "TR", "BL", "BR"]] = None
    # Felt-specific
    felt_id: Optional[uuid.UUID] = None
    units: Optional[int] = None
    # Common
    rate: float = Field(..., gt=0)
    company: Literal["Bombino", "TKB Impex"]


class OrderStatusUpdate(BaseModel):
    status: Literal["PENDING", "FULFILLED", "CANCELLED"]


class OrderResponse(BaseModel):
    id: uuid.UUID
    order_number: str
    order_type: str
    status: str
    client_id: Optional[uuid.UUID]
    customer_name: str
    customer_address: Optional[str]
    customer_state: Optional[str]
    customer_gstin: Optional[str]
    roll_id: Optional[uuid.UUID]
    felt_id: Optional[uuid.UUID]
    cut_y: Optional[float]
    cut_x: Optional[float]
    units: Optional[int]
    corner: Optional[str]
    rate: float
    total_price: float
    company: str
    created_at: datetime
    fulfilled_at: Optional[datetime]

    class Config:
        from_attributes = True


# ── Helpers ────────────────────────────────────────────────────────────────

async def _next_order_number(db: AsyncSession) -> str:
    """Generate ORD-YYYY-NNNN using the current count of orders this year."""
    year = datetime.now(timezone.utc).year
    result = await db.execute(
        select(func.count(Order.id)).where(
            func.extract("year", Order.created_at) == year
        )
    )
    seq = (result.scalar_one() or 0) + 1
    return f"ORD-{year}-{seq:04d}"


def _compute_total_price(payload: OrderCreate) -> Decimal:
    """Calculate total price from rate × area (Roll) or rate × units (Felt)."""
    rate = Decimal(str(payload.rate))
    if payload.order_type == "Roll":
        if payload.cut_y is None or payload.cut_x is None:
            raise HTTPException(status_code=422, detail="cut_y and cut_x are required for Roll orders")
        area = Decimal(str(payload.cut_y)) * Decimal(str(payload.cut_x))
        return (rate * area).quantize(Decimal("0.01"))
    else:  # Felt
        if payload.units is None:
            raise HTTPException(status_code=422, detail="units is required for Felt orders")
        return (rate * Decimal(str(payload.units))).quantize(Decimal("0.01"))


# ── Endpoints ──────────────────────────────────────────────────────────────

@router.get("/", response_model=List[OrderResponse], summary="List all orders")
async def list_orders(
    status: Optional[str] = Query(None),
    company: Optional[str] = Query(None),
    order_type: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
):
    query = select(Order)
    if status:
        query = query.where(Order.status == status)
    if company:
        query = query.where(Order.company == company)
    if order_type:
        query = query.where(Order.order_type == order_type)
    query = query.order_by(Order.created_at.desc())
    result = await db.execute(query)
    return result.scalars().all()


@router.post("/", response_model=OrderResponse, status_code=201, summary="Create a new order")
async def create_order(payload: OrderCreate, db: AsyncSession = Depends(get_db)):
    # Validate referenced roll/felt exists
    if payload.order_type == "Roll" and payload.roll_id:
        res = await db.execute(select(Roll).where(Roll.id == payload.roll_id, Roll.is_deleted == False))
        if not res.scalar_one_or_none():
            raise HTTPException(status_code=404, detail="Roll not found")
    if payload.order_type == "Felt" and payload.felt_id:
        res = await db.execute(select(Felt).where(Felt.id == payload.felt_id, Felt.is_deleted == False))
        if not res.scalar_one_or_none():
            raise HTTPException(status_code=404, detail="Felt not found")

    total_price = _compute_total_price(payload)
    order_number = await _next_order_number(db)

    new_order = Order(
        order_number=order_number,
        order_type=payload.order_type,
        client_id=payload.client_id,
        customer_name=payload.customer_name,
        customer_address=payload.customer_address,
        customer_state=payload.customer_state,
        customer_gstin=payload.customer_gstin,
        roll_id=payload.roll_id,
        felt_id=payload.felt_id,
        cut_y=payload.cut_y,
        cut_x=payload.cut_x,
        units=payload.units,
        corner=payload.corner,
        rate=Decimal(str(payload.rate)),
        total_price=total_price,
        company=payload.company,
    )
    db.add(new_order)
    await db.commit()
    await db.refresh(new_order)
    return new_order


@router.get("/{order_id}", response_model=OrderResponse, summary="Get a single order")
async def get_order(order_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


@router.patch("/{order_id}/status", response_model=OrderResponse, summary="Update order status")
async def update_order_status(
    order_id: uuid.UUID,
    payload: OrderStatusUpdate,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Order).where(Order.id == order_id))
    order = result.scalar_one_or_none()
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")

    order.status = payload.status
    if payload.status == "FULFILLED":
        order.fulfilled_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(order)
    return order

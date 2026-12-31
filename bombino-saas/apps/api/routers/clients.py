from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, text
from typing import List, Optional
from pydantic import BaseModel, Field
import uuid

from database import get_db
from models import Client

router = APIRouter()

_clients_phone_ready = False
_clients_general_ready = False


async def ensure_clients_phone_column(db: AsyncSession) -> None:
    """Idempotently add the phone column to clients on existing databases."""
    global _clients_phone_ready
    if _clients_phone_ready:
        return
    await db.execute(text("ALTER TABLE clients ADD COLUMN IF NOT EXISTS phone VARCHAR(40) DEFAULT ''"))
    await db.commit()
    _clients_phone_ready = True


async def ensure_clients_general_type(db: AsyncSession) -> None:
    """Idempotently unify all existing clients to client_type = 'general'."""
    global _clients_general_ready
    if _clients_general_ready:
        return
    await db.execute(text("UPDATE clients SET client_type = 'general' WHERE client_type IS DISTINCT FROM 'general'"))
    await db.commit()
    _clients_general_ready = True


class ClientPayload(BaseModel):
    id: Optional[str] = None
    clientType: Optional[str] = "general"
    name: str
    address: Optional[str] = ""
    state: Optional[str] = ""
    gstin: Optional[str] = ""
    phone: Optional[str] = ""
    ratePerSqm: Optional[float] = None
    totalRate: Optional[float] = None
    feltCode: Optional[str] = None
    productRates: List[dict] = Field(default_factory=list)


class ClientUpdate(BaseModel):
    name: Optional[str] = None
    address: Optional[str] = None
    state: Optional[str] = None
    gstin: Optional[str] = None
    phone: Optional[str] = None
    ratePerSqm: Optional[float] = None
    totalRate: Optional[float] = None
    feltCode: Optional[str] = None
    productRates: Optional[List[dict]] = None


def _serialize_client(c: Client) -> dict:
    data = {
        "id": c.id,
        "name": c.name,
        "address": c.address or "",
        "state": c.state or "",
        "gstin": c.gstin or "",
        "phone": c.phone or "",
        "productRates": c.product_rates or [],
    }
    if c.rate_per_sqm is not None:
        data["ratePerSqm"] = float(c.rate_per_sqm)
    if c.total_rate is not None:
        data["totalRate"] = float(c.total_rate)
    if c.felt_code is not None:
        data["feltCode"] = c.felt_code
    return data


@router.get("/", summary="List all clients")
async def list_clients(db: AsyncSession = Depends(get_db)):
    await ensure_clients_phone_column(db)
    await ensure_clients_general_type(db)
    result = await db.execute(
        select(Client).where(Client.is_deleted == False).order_by(Client.created_at.asc())
    )
    return [_serialize_client(c) for c in result.scalars().all()]


@router.post("/", status_code=201, summary="Create a client")
async def create_client(payload: ClientPayload, db: AsyncSession = Depends(get_db)):
    await ensure_clients_phone_column(db)
    await ensure_clients_general_type(db)
    client = Client(
        id=payload.id or str(uuid.uuid4()),
        client_type="general",
        name=payload.name,
        address=payload.address,
        state=payload.state,
        gstin=payload.gstin,
        phone=(payload.phone or "").strip(),
        rate_per_sqm=payload.ratePerSqm,
        total_rate=payload.totalRate,
        felt_code=payload.feltCode,
        product_rates=payload.productRates,
    )
    db.add(client)
    await db.commit()
    await db.refresh(client)
    return _serialize_client(client)


@router.patch("/{client_id}", summary="Update a client")
async def update_client(client_id: str, payload: ClientUpdate, db: AsyncSession = Depends(get_db)):
    await ensure_clients_phone_column(db)
    await ensure_clients_general_type(db)
    result = await db.execute(select(Client).where(Client.id == client_id, Client.is_deleted == False))
    client = result.scalar_one_or_none()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    client.client_type = "general"

    if payload.name is not None:
        client.name = payload.name
    if payload.address is not None:
        client.address = payload.address
    if payload.state is not None:
        client.state = payload.state
    if payload.gstin is not None:
        client.gstin = payload.gstin
    if payload.phone is not None:
        client.phone = payload.phone.strip()
    if payload.ratePerSqm is not None:
        client.rate_per_sqm = payload.ratePerSqm
    if payload.totalRate is not None:
        client.total_rate = payload.totalRate
    if payload.feltCode is not None:
        client.felt_code = payload.feltCode
    if payload.productRates is not None:
        client.product_rates = payload.productRates

    await db.commit()
    await db.refresh(client)
    return _serialize_client(client)


@router.delete("/{client_id}", summary="Soft-delete a client")
async def delete_client(client_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Client).where(Client.id == client_id, Client.is_deleted == False))
    client = result.scalar_one_or_none()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    client.is_deleted = True
    await db.commit()
    return {"deleted": True, "id": client_id}

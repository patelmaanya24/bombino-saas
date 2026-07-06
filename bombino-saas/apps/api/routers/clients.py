from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List, Optional
from pydantic import BaseModel
import uuid

from database import get_db
from models import Client

router = APIRouter()

class ClientCreate(BaseModel):
    name: str
    client_type: str
    address: Optional[str] = None
    state: Optional[str] = None
    gstin: Optional[str] = None
    rate_per_sqm: Optional[float] = None
    total_rate: Optional[float] = None

class ClientResponse(BaseModel):
    id: uuid.UUID
    name: str
    client_type: str
    address: Optional[str]
    state: Optional[str]
    gstin: Optional[str]
    rate_per_sqm: Optional[float]
    total_rate: Optional[float]

    class Config:
        from_attributes = True

@router.get("/", response_model=List[ClientResponse])
async def list_clients(type: Optional[str] = None, db: AsyncSession = Depends(get_db)):
    query = select(Client).where(Client.is_deleted == False)
    if type:
        query = query.where(Client.client_type == type)
    result = await db.execute(query)
    return result.scalars().all()

@router.post("/", response_model=ClientResponse)
async def create_client(client: ClientCreate, db: AsyncSession = Depends(get_db)):
    new_client = Client(**client.model_dump())
    db.add(new_client)
    await db.commit()
    await db.refresh(new_client)
    return new_client

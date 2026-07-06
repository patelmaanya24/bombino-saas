from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from typing import List
from pydantic import BaseModel, Field
import uuid

from database import get_db
from models import Roll

router = APIRouter()

class RollCreate(BaseModel):
    code: str
    company: str
    total_y: float
    total_x: float

class RollResponse(BaseModel):
    id: uuid.UUID
    code: str
    company: str
    total_y: float
    total_x: float
    status: str

    class Config:
        from_attributes = True

@router.get("/", response_model=List[RollResponse])
async def list_rolls(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Roll).where(Roll.is_deleted == False))
    return result.scalars().all()

@router.post("/", response_model=RollResponse)
async def create_roll(roll: RollCreate, db: AsyncSession = Depends(get_db)):
    new_roll = Roll(
        code=roll.code,
        company=roll.company,
        total_y=roll.total_y,
        total_x=roll.total_x
    )
    db.add(new_roll)
    await db.commit()
    await db.refresh(new_roll)
    return new_roll

@router.get("/{roll_id}", response_model=RollResponse)
async def get_roll(roll_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Roll).where(Roll.id == roll_id, Roll.is_deleted == False))
    roll = result.scalar_one_or_none()
    if not roll:
        raise HTTPException(status_code=404, detail="Roll not found")
    return roll

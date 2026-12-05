from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from pydantic import BaseModel
from typing import Optional
import uuid

from database import get_db
from models import Notification

router = APIRouter()


class NotificationPayload(BaseModel):
    id: Optional[str] = None
    forRole: str
    title: str
    body: str
    read: bool = False
    timestamp: Optional[str] = None


class MarkReadPayload(BaseModel):
    forRole: str


def _serialize_notification(n: Notification) -> dict:
    return {
        "id": n.id,
        "forRole": n.for_role,
        "title": n.title,
        "body": n.body,
        "read": bool(n.read),
        "timestamp": n.timestamp,
    }


@router.get("/", summary="List all notifications")
async def list_notifications(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Notification).order_by(Notification.created_at.desc()))
    return [_serialize_notification(n) for n in result.scalars().all()]


@router.post("/", status_code=201, summary="Create a notification")
async def create_notification(payload: NotificationPayload, db: AsyncSession = Depends(get_db)):
    notif = Notification(
        id=payload.id or str(uuid.uuid4()),
        for_role=payload.forRole,
        title=payload.title,
        body=payload.body,
        read=payload.read,
        timestamp=payload.timestamp,
    )
    db.add(notif)
    await db.commit()
    await db.refresh(notif)
    return _serialize_notification(notif)


@router.patch("/mark-read", summary="Mark notifications read for a role")
async def mark_read(payload: MarkReadPayload, db: AsyncSession = Depends(get_db)):
    await db.execute(
        update(Notification)
        .where(Notification.for_role == payload.forRole, Notification.read == False)
        .values(read=True)
    )
    await db.commit()
    return {"ok": True, "forRole": payload.forRole}

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, text
from pydantic import BaseModel, Field
from typing import Optional
import uuid

from database import get_db
from models import Notification

router = APIRouter()

_notif_cols_ready = False


async def ensure_notifications_columns(db: AsyncSession) -> None:
    """Idempotently add status and payload columns to notifications on existing DBs."""
    global _notif_cols_ready
    if _notif_cols_ready:
        return
    await db.execute(text("ALTER TABLE notifications ADD COLUMN IF NOT EXISTS status VARCHAR(30) DEFAULT 'OPEN'"))
    await db.execute(text("ALTER TABLE notifications ADD COLUMN IF NOT EXISTS payload JSON DEFAULT '{}'::json"))
    await db.commit()
    _notif_cols_ready = True


class NotificationPayload(BaseModel):
    id: Optional[str] = None
    forRole: str
    title: str
    body: str
    read: bool = False
    timestamp: Optional[str] = None
    status: Optional[str] = "OPEN"
    payload: Optional[dict] = Field(default_factory=dict)


class NotificationUpdate(BaseModel):
    read: Optional[bool] = None
    status: Optional[str] = None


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
        "status": n.status or "OPEN",
        "payload": n.payload if isinstance(n.payload, dict) else {},
    }


@router.get("/", summary="List all notifications")
async def list_notifications(db: AsyncSession = Depends(get_db)):
    await ensure_notifications_columns(db)
    result = await db.execute(select(Notification).order_by(Notification.created_at.desc()))
    return [_serialize_notification(n) for n in result.scalars().all()]


@router.post("/", status_code=201, summary="Create a notification")
async def create_notification(payload: NotificationPayload, db: AsyncSession = Depends(get_db)):
    await ensure_notifications_columns(db)
    notif = Notification(
        id=payload.id or str(uuid.uuid4()),
        for_role=payload.forRole,
        title=payload.title,
        body=payload.body,
        read=payload.read,
        timestamp=payload.timestamp,
        status=payload.status or "OPEN",
        payload=payload.payload or {},
    )
    db.add(notif)
    await db.commit()
    await db.refresh(notif)
    return _serialize_notification(notif)


@router.patch("/mark-read", summary="Mark notifications read for a role")
async def mark_read(payload: MarkReadPayload, db: AsyncSession = Depends(get_db)):
    await ensure_notifications_columns(db)
    await db.execute(
        update(Notification)
        .where(Notification.for_role == payload.forRole, Notification.read == False)
        .values(read=True)
    )
    await db.commit()
    return {"ok": True, "forRole": payload.forRole}


@router.patch("/{notif_id}", summary="Update notification read state or status")
async def update_notification(notif_id: str, payload: NotificationUpdate, db: AsyncSession = Depends(get_db)):
    await ensure_notifications_columns(db)
    result = await db.execute(select(Notification).where(Notification.id == notif_id))
    notif = result.scalar_one_or_none()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")

    if payload.read is not None:
        notif.read = bool(payload.read)
    if payload.status is not None:
        notif.status = payload.status.strip().upper()

    await db.commit()
    await db.refresh(notif)
    return _serialize_notification(notif)

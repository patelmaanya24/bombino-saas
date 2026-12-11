import hashlib
import hmac
import re
import secrets
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models import User

router = APIRouter()

_PBKDF2_ITERS = 120_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), _PBKDF2_ITERS)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not stored_hash:
        return True
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "pbkdf2_sha256":
        return hmac.compare_digest(password, stored_hash)
    _, salt, expected_hex = parts
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), _PBKDF2_ITERS)
    return hmac.compare_digest(dk.hex(), expected_hex)


def _serialize_user(u: User) -> dict:
    return {
        "id": u.id,
        "name": u.name,
        "role": u.role,
        "hasPassword": bool(u.password_hash),
    }


def _slug_email(name: str, uid: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", ".", name.lower()).strip(".") or "user"
    return f"{slug}.{uid[:8]}@bombino.local"


async def ensure_default_users(db: AsyncSession) -> list[User]:
    result = await db.execute(select(User).where(User.is_active == True).order_by(User.created_at.asc()))
    users = list(result.scalars().all())
    changed = False

    if not users:
        owner = User(
            id=str(uuid.uuid4()),
            name="Pankil Patel",
            email="pankil@bombino.local",
            password_hash=hash_password("240507"),
            role="Owner",
            is_active=True,
        )
        office = User(
            id=str(uuid.uuid4()),
            name="Office",
            email="office@bombino.local",
            password_hash="",
            role="Office",
            is_active=True,
        )
        db.add(owner)
        db.add(office)
        await db.commit()
        await db.refresh(owner)
        await db.refresh(office)
        return [owner, office]

    has_owner = any(u.role.lower() == "owner" for u in users)
    if not has_owner:
        owner = User(
            id=str(uuid.uuid4()),
            name="Pankil Patel",
            email=f"pankil.{uuid.uuid4().hex[:6]}@bombino.local",
            password_hash=hash_password("240507"),
            role="Owner",
            is_active=True,
        )
        db.add(owner)
        changed = True
        users.insert(0, owner)

    if changed:
        await db.commit()
        for u in users:
            await db.refresh(u)

    return users


async def _require_owner(db: AsyncSession, owner_user_id: Optional[str]) -> User:
    if not owner_user_id:
        raise HTTPException(status_code=403, detail="Only Owner can perform this action")
    res = await db.execute(select(User).where(User.id == owner_user_id, User.is_active == True))
    actor = res.scalar_one_or_none()
    if not actor or actor.role.lower() != "owner":
        raise HTTPException(status_code=403, detail="Only Owner can perform this action")
    return actor


class LoginPayload(BaseModel):
    userId: Optional[str] = None
    name: Optional[str] = None
    password: str = ""


class CreateUserPayload(BaseModel):
    ownerUserId: str
    name: str
    role: str = "Office"
    password: str = ""


class RenameUserPayload(BaseModel):
    ownerUserId: str
    name: str


class ChangePasswordPayload(BaseModel):
    oldPassword: str = ""
    newPassword: str


@router.get("/", summary="List active users for login & management")
async def list_users(db: AsyncSession = Depends(get_db)):
    users = await ensure_default_users(db)
    users_sorted = sorted(users, key=lambda u: (0 if u.role.lower() == "owner" else 1, u.created_at or 0))
    return [_serialize_user(u) for u in users_sorted]


@router.post("/login", summary="Authenticate a user")
async def login_user(payload: LoginPayload, db: AsyncSession = Depends(get_db)):
    users = await ensure_default_users(db)
    target = None
    if payload.userId:
        target = next((u for u in users if u.id == payload.userId), None)
    elif payload.name:
        target_name = payload.name.strip().lower()
        target = next((u for u in users if u.name.strip().lower() == target_name), None)

    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    if target.password_hash:
        if not payload.password or not verify_password(payload.password, target.password_hash):
            raise HTTPException(status_code=401, detail="Incorrect password")

    return _serialize_user(target)


@router.post("/", status_code=201, summary="Create a new user (Owner only)")
async def create_user(payload: CreateUserPayload, db: AsyncSession = Depends(get_db)):
    await _require_owner(db, payload.ownerUserId)
    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="User name is required")

    existing = await db.execute(select(User).where(User.is_active == True))
    if any(u.name.strip().lower() == clean_name.lower() for u in existing.scalars().all()):
        raise HTTPException(status_code=409, detail="A user with this name already exists")

    uid = str(uuid.uuid4())
    role = "Owner" if payload.role.strip().lower() == "owner" else "Office"
    pw_hash = hash_password(payload.password.strip()) if payload.password and payload.password.strip() else ""

    user = User(
        id=uid,
        name=clean_name,
        email=_slug_email(clean_name, uid),
        password_hash=pw_hash,
        role=role,
        is_active=True,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return _serialize_user(user)


@router.patch("/{user_id}", summary="Rename a user (Owner only)")
async def rename_user(user_id: str, payload: RenameUserPayload, db: AsyncSession = Depends(get_db)):
    await _require_owner(db, payload.ownerUserId)
    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="User name is required")

    res = await db.execute(select(User).where(User.id == user_id, User.is_active == True))
    user = res.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    existing = await db.execute(select(User).where(User.is_active == True, User.id != user_id))
    if any(u.name.strip().lower() == clean_name.lower() for u in existing.scalars().all()):
        raise HTTPException(status_code=409, detail="Another user with this name already exists")

    user.name = clean_name
    await db.commit()
    await db.refresh(user)
    return _serialize_user(user)


@router.patch("/{user_id}/password", summary="Change user password (requires old password verification)")
async def change_password(user_id: str, payload: ChangePasswordPayload, db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(User).where(User.id == user_id, User.is_active == True))
    user = res.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.password_hash:
        if not payload.oldPassword or not verify_password(payload.oldPassword, user.password_hash):
            raise HTTPException(status_code=401, detail="Current password is incorrect")

    new_pw = payload.newPassword.strip()
    if not new_pw:
        raise HTTPException(status_code=400, detail="New password cannot be empty")

    user.password_hash = hash_password(new_pw)
    await db.commit()
    return {"updated": True, "id": user.id}


@router.delete("/{user_id}", summary="Delete a user (Owner only)")
async def delete_user(
    user_id: str,
    ownerUserId: str = Query(..., description="Owner user ID"),
    db: AsyncSession = Depends(get_db),
):
    await _require_owner(db, ownerUserId)
    res = await db.execute(select(User).where(User.id == user_id, User.is_active == True))
    user = res.scalar_one_or_none()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if user.role.lower() == "owner":
        raise HTTPException(status_code=400, detail="Cannot delete the Owner account")

    await db.delete(user)
    await db.commit()
    return {"deleted": True, "id": user_id}

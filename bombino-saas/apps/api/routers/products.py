import re
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from database import get_db
from models import Product

router = APIRouter()

DEFAULT_PRODUCTS = [
    {"id": "P01", "name": "Woven fibreglass fabric coated with PTFE 5 mill brown", "hsn": "701969", "category": "Roll"},
    {"id": "P02", "name": "Woven fibreglass fabric coated with PTFE 5 mill black", "hsn": "701969", "category": "Roll"},
    {"id": "P03", "name": "Woven fibreglass fabric coated with PTFE 5 mill adhesive", "hsn": "701969", "category": "Roll"},
    {"id": "P04", "name": "Woven fibreglass fabric coated with PTFE 3 mill adhesive", "hsn": "701969", "category": "Roll"},
    {"id": "P05", "name": "Woven fibreglass fabric coated with PTFE 10 mill brown", "hsn": "701969", "category": "Roll"},
    {"id": "P06", "name": "Woven fibreglass fabric coated with PTFE 10 mill black", "hsn": "701969", "category": "Roll"},
    {"id": "P07", "name": "Woven fibreglass fabric coated with PTFE 14 mill brown", "hsn": "701969", "category": "Roll"},
    {"id": "P08", "name": "Woven fibreglass fabric coated with PTFE 14 mill black", "hsn": "701969", "category": "Roll"},
    {"id": "P09", "name": "Woven fibreglass fabric coated with PTFE 15 mill brown", "hsn": "701969", "category": "Roll"},
    {"id": "P10", "name": "Woven fibreglass fabric coated with PTFE 15 mill black", "hsn": "701969", "category": "Roll"},
    {"id": "P11", "name": "Woven fibreglass fabric coated with PTFE 14 mill brown", "hsn": "701969", "category": "Roll"},
    {"id": "P12", "name": "Woven fibreglass fabric coated with PTFE 22 mill brown", "hsn": "701969", "category": "Roll"},
    {"id": "P13", "name": "Woven fibreglass fabric coated with PTFE 22 mill white", "hsn": "701969", "category": "Roll"},
    {"id": "P14", "name": "FEP film", "hsn": "3904", "category": "Roll"},
    {"id": "P15", "name": "Red foil", "hsn": "3920", "category": "Roll"},
    {"id": "P16", "name": "Endless synthetic non woven felt", "hsn": "5602", "category": "Felt"},
    {"id": "P17", "name": "Endless synthetic non woven felt 100% polyester", "hsn": "5602", "category": "Felt"},
    {"id": "P18", "name": "PE Monofilament fabric", "hsn": "5911", "category": "Roll"},
    {"id": "P19", "name": "Woven fibreglass fabric coated with PTFE belt edges ready", "hsn": "701969", "category": "Roll"},
    {"id": "P20", "name": "Woven fibreglass fabric coated with PTFE belt edges stitched", "hsn": "701969", "category": "Roll"},
    {"id": "P21", "name": "Woven fibreglass fabric coated with PTFE seamless belt", "hsn": "701969", "category": "Roll"},
    {"id": "P22", "name": "Stitching thread", "hsn": "", "category": "Other"},
    {"id": "P23", "name": "Closing wire", "hsn": "", "category": "Other"},
]

_CREATE_PRODUCTS_TABLE_SQL = text("""
CREATE TABLE IF NOT EXISTS products (
    id VARCHAR(64) PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    hsn VARCHAR(40) DEFAULT '',
    category VARCHAR(30) NOT NULL DEFAULT 'Roll',
    is_deleted BOOLEAN NOT NULL DEFAULT false,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
)
""")

_products_ready = False


def _serialize_product(p: Product) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "hsn": p.hsn or "",
        "category": p.category,
    }


def _product_sort_key(p: Product) -> tuple[int, int, str]:
    m = re.match(r"^P(\d+)$", p.id or "")
    if m:
        return (0, int(m.group(1)), p.id)
    return (1, 0, p.id or "")


def _next_product_id(existing_ids: list[str]) -> str:
    max_num = 0
    for pid in existing_ids:
        m = re.match(r"^P(\d+)$", pid or "")
        if m:
            max_num = max(max_num, int(m.group(1)))
    if max_num > 0:
        return f"P{max_num + 1:02d}"
    return "P-" + uuid.uuid4().hex[:6].upper()


async def ensure_products_table_and_seed(db: AsyncSession) -> None:
    """Idempotently create the products table and seed defaults if empty."""
    global _products_ready
    if _products_ready:
        return
    await db.execute(_CREATE_PRODUCTS_TABLE_SQL)
    count_res = await db.execute(text("SELECT COUNT(*) FROM products"))
    total = int(count_res.scalar_one() or 0)
    if total == 0:
        for item in DEFAULT_PRODUCTS:
            db.add(Product(
                id=item["id"],
                name=item["name"],
                hsn=item["hsn"],
                category=item["category"],
                is_deleted=False,
            ))
        await db.commit()
    else:
        await db.commit()
    _products_ready = True


class ProductPayload(BaseModel):
    id: Optional[str] = None
    name: str = Field(..., min_length=1, max_length=255)
    hsn: Optional[str] = Field(default="", max_length=40)
    category: Literal["Roll", "Felt", "Other"] = "Roll"


class ProductUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    hsn: Optional[str] = Field(default=None, max_length=40)
    category: Optional[Literal["Roll", "Felt", "Other"]] = None


@router.get("/", summary="List all active products")
async def list_products(db: AsyncSession = Depends(get_db)):
    await ensure_products_table_and_seed(db)
    result = await db.execute(select(Product).where(Product.is_deleted == False))
    items = sorted(result.scalars().all(), key=_product_sort_key)
    return [_serialize_product(p) for p in items]


@router.post("/", status_code=201, summary="Create a new product")
async def create_product(payload: ProductPayload, db: AsyncSession = Depends(get_db)):
    await ensure_products_table_and_seed(db)
    clean_name = payload.name.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Product name is required")

    pid = (payload.id or "").strip()
    if not pid:
        all_ids_res = await db.execute(select(Product.id))
        pid = _next_product_id([row[0] for row in all_ids_res.all()])

    existing = await db.execute(select(Product).where(Product.id == pid))
    if existing.scalar_one_or_none():
        pid = "P-" + uuid.uuid4().hex[:6].upper()

    product = Product(
        id=pid,
        name=clean_name,
        hsn=(payload.hsn or "").strip(),
        category=payload.category,
        is_deleted=False,
    )
    db.add(product)
    await db.commit()
    return _serialize_product(product)


@router.patch("/{product_id}", summary="Update a product and its HSN code")
async def update_product(product_id: str, payload: ProductUpdate, db: AsyncSession = Depends(get_db)):
    await ensure_products_table_and_seed(db)
    result = await db.execute(select(Product).where(Product.id == product_id, Product.is_deleted == False))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    if payload.name is not None:
        clean_name = payload.name.strip()
        if not clean_name:
            raise HTTPException(status_code=400, detail="Product name cannot be empty")
        product.name = clean_name
    if payload.hsn is not None:
        product.hsn = payload.hsn.strip()
    if payload.category is not None:
        product.category = payload.category

    await db.commit()
    return _serialize_product(product)


@router.delete("/{product_id}", summary="Soft-delete a product")
async def delete_product(product_id: str, db: AsyncSession = Depends(get_db)):
    await ensure_products_table_and_seed(db)
    result = await db.execute(select(Product).where(Product.id == product_id, Product.is_deleted == False))
    product = result.scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")

    product.is_deleted = True
    await db.commit()
    return {"deleted": True, "id": product_id}

import time
import logging
from pathlib import Path
from fastapi import FastAPI, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from config import settings
from database import get_db
from routers import rolls, felts, cuts, orders, bills, clients, quotations, notifications, users, products, gstin

logger = logging.getLogger("bombino.api")

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
)

# CORS configuration (same-origin on Vercel + local dev)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_process_time_header(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    response.headers["X-Process-Time"] = f"{elapsed_ms:.2f}ms"
    if request.url.path.startswith(settings.API_V1_STR):
        logger.info("%s %s -> %s (%.2fms)", request.method, request.url.path, response.status_code, elapsed_ms)
    return response


# Exception handler for RFC 7807 Problem Details JSON
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={
            "type": "about:blank",
            "title": "Internal Server Error",
            "status": 500,
            "detail": str(exc),
            "instance": str(request.url),
        },
    )


app.include_router(rolls.router,         prefix=f"{settings.API_V1_STR}/rolls",         tags=["rolls"])
app.include_router(felts.router,         prefix=f"{settings.API_V1_STR}/felts",         tags=["felts"])
app.include_router(cuts.router,          prefix=f"{settings.API_V1_STR}/cuts",          tags=["cuts"])
app.include_router(orders.router,        prefix=f"{settings.API_V1_STR}/orders",        tags=["orders"])
app.include_router(bills.router,         prefix=f"{settings.API_V1_STR}/bills",         tags=["bills"])
app.include_router(clients.router,       prefix=f"{settings.API_V1_STR}/clients",       tags=["clients"])
app.include_router(quotations.router,    prefix=f"{settings.API_V1_STR}/quotations",    tags=["quotations"])
app.include_router(notifications.router, prefix=f"{settings.API_V1_STR}/notifications", tags=["notifications"])
app.include_router(users.router,         prefix=f"{settings.API_V1_STR}/users",         tags=["users"])
app.include_router(products.router,      prefix=f"{settings.API_V1_STR}/products",      tags=["products"])
app.include_router(gstin.router,         prefix=f"{settings.API_V1_STR}/gstin",         tags=["gstin"])


_STATE_SQL = text("""
SELECT json_build_object(
    'rolls', COALESCE((
        SELECT json_agg(row_to_json(t)) FROM (
            SELECT id, code, company, y, x, status, cuts,
                   product_id AS "productId", lot_code AS "lotCode",
                   COALESCE(lot_date, '') AS "lotDate"
            FROM rolls WHERE is_deleted = false ORDER BY created_at ASC
        ) t
    ), '[]'::json),
    'felts', COALESCE((
        SELECT json_agg(row_to_json(t)) FROM (
            SELECT id, code, COALESCE(felt_code, '') AS "feltCode", company, units,
                   product_id AS "productId", lot_code AS "lotCode",
                   COALESCE(lot_date, '') AS "lotDate",
                   COALESCE(reorder_meta, '{}'::json) AS "reorderMeta"
            FROM felts WHERE is_deleted = false
            ORDER BY COALESCE(lot_code, '') ASC,
                     CASE WHEN felt_code ~ '^[0-9]+$' THEN felt_code::int ELSE 2147483647 END ASC,
                     COALESCE(felt_code, '') ASC,
                     created_at ASC,
                     id ASC
        ) t
    ), '[]'::json),
    'orders', COALESCE((
        SELECT json_agg(row_to_json(t)) FROM (
            SELECT id, type, company, customer, address, state, gstin, status, items,
                   roll_id AS "rollId", felt_id AS "feltId", code, y, x, corner, units,
                   rate_per_sqm AS "ratePerSqm", total_price AS "totalPrice",
                   product_id AS "productId", date, reversed, extra_data
            FROM orders ORDER BY created_at ASC
        ) t
    ), '[]'::json),
    'bills', COALESCE((
        SELECT json_agg(row_to_json(t)) FROM (
            SELECT id, type, customer, address, code, y, x,
                   rate_per_sqm AS "ratePerSqm", units, total_price AS "totalPrice",
                   date, order_id AS "orderId"
            FROM bills ORDER BY created_at ASC
        ) t
    ), '[]'::json),
    'quotations', COALESCE((
        SELECT json_agg(row_to_json(t)) FROM (
            SELECT id, company, customer, address, state, gstin, items,
                   total_price AS "totalPrice", date, extra_data
            FROM quotations ORDER BY created_at ASC
        ) t
    ), '[]'::json),
    'clients', COALESCE((
        SELECT json_agg(row_to_json(t)) FROM (
            SELECT id, client_type, name, address, state, gstin, phone,
                   rate_per_sqm AS "ratePerSqm", total_rate AS "totalRate",
                   felt_code AS "feltCode", product_rates AS "productRates"
            FROM clients WHERE is_deleted = false ORDER BY created_at ASC
        ) t
    ), '[]'::json),
    'notifications', COALESCE((
        SELECT json_agg(row_to_json(t)) FROM (
            SELECT id, for_role AS "forRole", title, body, read, timestamp,
                   COALESCE(status, 'OPEN') AS status,
                   COALESCE(payload, '{}'::json) AS payload
            FROM notifications ORDER BY created_at DESC
        ) t
    ), '[]'::json),
    'products', COALESCE((
        SELECT json_agg(row_to_json(t)) FROM (
            SELECT id, name, hsn, category
            FROM products WHERE is_deleted = false ORDER BY created_at ASC, id ASC
        ) t
    ), '[]'::json)
)
""")


def _normalize_order_row(o: dict) -> dict:
    extra = o.pop("extra_data", None) or {}
    extra.pop("_billBase64", None)
    extra.pop("_challanBase64", None)
    extra.pop("_inventoryApplied", None)
    items = o.get("items") or []
    first = items[0] if items else {}
    code = o.get("code") or (", ".join(it.get("code", "") for it in items if it.get("code")) or None)
    merged = dict(extra)
    inv_date = str(((extra.get("docFields") or {}).get("i_invoiceDate") or "")).strip()
    merged.update({
        "id": o["id"],
        "type": o["type"],
        "company": o["company"],
        "customer": o["customer"],
        "address": o.get("address") or "",
        "state": o.get("state") or "",
        "gstin": o.get("gstin") or "",
        "status": o["status"],
        "items": items,
        "rollId": o.get("rollId") or (first.get("itemId") if first.get("type") == "Roll" else None),
        "feltId": o.get("feltId") or (first.get("itemId") if first.get("type") == "Felt" else None),
        "code": code,
        "y": o["y"] if o.get("y") is not None else first.get("y"),
        "x": o["x"] if o.get("x") is not None else first.get("x"),
        "corner": o.get("corner") or first.get("corner"),
        "units": o["units"] if o.get("units") is not None else first.get("units"),
        "ratePerSqm": o["ratePerSqm"] if o.get("ratePerSqm") is not None else first.get("ratePerSqm"),
        "totalPrice": float(o.get("totalPrice") or 0),
        "productId": o.get("productId"),
        "date": inv_date or o.get("date"),
        "reversed": bool(o.get("reversed")),
    })
    return merged


def _normalize_quotation_row(q: dict) -> dict:
    extra = q.pop("extra_data", None) or {}
    merged = dict(extra)
    merged.update({
        "id": q["id"],
        "company": q["company"],
        "customer": q["customer"],
        "address": q.get("address") or "",
        "state": q.get("state") or "",
        "gstin": q.get("gstin") or "",
        "items": q.get("items") or [],
        "totalPrice": float(q.get("totalPrice") or 0),
        "date": q.get("date"),
    })
    return merged


def _normalize_client_row(c: dict) -> dict:
    out = {
        "id": c["id"],
        "name": c["name"],
        "address": c.get("address") or "",
        "state": c.get("state") or "",
        "gstin": c.get("gstin") or "",
        "phone": c.get("phone") or "",
        "productRates": c.get("productRates") or [],
    }
    if c.get("ratePerSqm") is not None:
        out["ratePerSqm"] = float(c["ratePerSqm"])
    if c.get("totalRate") is not None:
        out["totalRate"] = float(c["totalRate"])
    if c.get("feltCode") is not None:
        out["feltCode"] = c["feltCode"]
    return out


_SYNC_TOKEN_SQL = text("""
SELECT md5(
    COALESCE((SELECT MAX(updated_at)::text || ':' || COUNT(*) FILTER (WHERE is_deleted = false) FROM rolls), '') || '|' ||
    COALESCE((SELECT MAX(updated_at)::text || ':' || COUNT(*) FILTER (WHERE is_deleted = false) FROM felts), '') || '|' ||
    COALESCE((SELECT COUNT(*)::text || ':' || COALESCE(SUM(hashtext(id || status || reversed::text || total_price::text || customer || COALESCE(gstin, '') || COALESCE(extra_data::text, ''))), 0)::text FROM orders), '') || '|' ||
    COALESCE((SELECT COUNT(*)::text || ':' || COALESCE(SUM(hashtext(id || customer || total_price::text || COALESCE(code, '') || COALESCE(date, ''))), 0)::text FROM bills), '') || '|' ||
    COALESCE((SELECT COUNT(*)::text || ':' || COALESCE(SUM(hashtext(id || total_price::text || COALESCE(extra_data::text, ''))), 0)::text FROM quotations), '') || '|' ||
    COALESCE((SELECT COUNT(*) FILTER (WHERE is_deleted = false)::text || ':' || COALESCE(SUM(hashtext(id || name || COALESCE(phone, '') || COALESCE(product_rates::text, ''))), 0)::text FROM clients), '') || '|' ||
    COALESCE((SELECT COUNT(*)::text || ':' || COUNT(*) FILTER (WHERE read = true)::text || ':' || COALESCE(SUM(hashtext(id || COALESCE(status, 'OPEN'))), 0)::text FROM notifications), '') || '|' ||
    COALESCE((SELECT COUNT(*) FILTER (WHERE is_active = true)::text || ':' || COALESCE(SUM(hashtext(id || name || role)), 0)::text FROM users), '') || '|' ||
    COALESCE((SELECT COUNT(*) FILTER (WHERE is_deleted = false)::text || ':' || COALESCE(SUM(hashtext(id || name || COALESCE(hsn, '') || category)), 0)::text FROM products), '')
)
""")


@app.get(f"{settings.API_V1_STR}/sync-token", summary="Lightweight change token for smart polling")
async def get_sync_token(db: AsyncSession = Depends(get_db)):
    await products.ensure_products_table_and_seed(db)
    await clients.ensure_clients_phone_column(db)
    await clients.ensure_clients_general_type(db)
    await notifications.ensure_notifications_columns(db)
    await rolls.ensure_rolls_lot_date_column(db)
    await felts.ensure_felts_lot_date_column(db)
    await felts.ensure_felts_code_column(db)
    await felts.ensure_felts_reorder_meta_column(db)
    token = (await db.execute(_SYNC_TOKEN_SQL)).scalar_one()
    return {"token": token}


@app.get(f"{settings.API_V1_STR}/state", summary="Bootstrap full inventory state")
async def get_full_state(db: AsyncSession = Depends(get_db)):
    await products.ensure_products_table_and_seed(db)
    await clients.ensure_clients_phone_column(db)
    await clients.ensure_clients_general_type(db)
    await notifications.ensure_notifications_columns(db)
    await rolls.ensure_rolls_lot_date_column(db)
    await felts.ensure_felts_lot_date_column(db)
    await felts.ensure_felts_code_column(db)
    await felts.ensure_felts_reorder_meta_column(db)
    payload = (await db.execute(_STATE_SQL)).scalar_one()
    raw_clients = payload.get("clients") or []
    return {
        "rolls": payload.get("rolls") or [],
        "felts": payload.get("felts") or [],
        "orders": [_normalize_order_row(o) for o in (payload.get("orders") or [])],
        "bills": payload.get("bills") or [],
        "quotations": [_normalize_quotation_row(q) for q in (payload.get("quotations") or [])],
        "clients": [_normalize_client_row(c) for c in raw_clients],
        "notifications": payload.get("notifications") or [],
        "products": payload.get("products") or [],
    }


@app.get("/health")
@app.get(f"{settings.API_V1_STR}/health")
async def health_check(db: AsyncSession = Depends(get_db)):
    try:
        await db.execute(text("SELECT 1"))
        return {"status": "ok", "db": "ok", "version": settings.VERSION}
    except Exception as exc:
        logger.error("Health check failed: %s", exc)
        return JSONResponse(
            status_code=503,
            content={"status": "error", "db": "unreachable", "version": settings.VERSION},
        )


_BOMBINO_DIR = Path(__file__).resolve().parents[2]


@app.get("/", include_in_schema=False)
def serve_preview():
    preview_file = _BOMBINO_DIR / "preview.html"
    if preview_file.exists():
        return FileResponse(preview_file)
    return {"status": "ok"}


@app.get("/{asset_name}.jpeg", include_in_schema=False)
def serve_jpeg(asset_name: str):
    asset_file = _BOMBINO_DIR / f"{asset_name}.jpeg"
    if asset_file.exists():
        return FileResponse(asset_file)
    return JSONResponse(status_code=404, content={"detail": "Not found"})

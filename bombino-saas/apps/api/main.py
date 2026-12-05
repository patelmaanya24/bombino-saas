from pathlib import Path
from fastapi import FastAPI, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from config import settings
from database import get_db
from models import Roll, Felt, Order, Bill, Quotation, Client, Notification
from routers import rolls, felts, cuts, orders, bills, clients, quotations, notifications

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


@app.get(f"{settings.API_V1_STR}/state", summary="Bootstrap full inventory state")
async def get_full_state(db: AsyncSession = Depends(get_db)):
    rolls_res = await db.execute(select(Roll).where(Roll.is_deleted == False).order_by(Roll.created_at.asc()))
    felts_res = await db.execute(select(Felt).where(Felt.is_deleted == False).order_by(Felt.created_at.asc()))
    orders_res = await db.execute(select(Order).order_by(Order.created_at.asc()))
    bills_res = await db.execute(select(Bill).order_by(Bill.created_at.asc()))
    quots_res = await db.execute(select(Quotation).order_by(Quotation.created_at.asc()))
    clients_res = await db.execute(select(Client).where(Client.is_deleted == False).order_by(Client.created_at.asc()))
    notifs_res = await db.execute(select(Notification).order_by(Notification.created_at.desc()))

    all_clients = clients_res.scalars().all()
    return {
        "rolls": [rolls._serialize_roll(r) for r in rolls_res.scalars().all()],
        "felts": [felts._serialize_felt(f) for f in felts_res.scalars().all()],
        "orders": [orders._serialize_order(o) for o in orders_res.scalars().all()],
        "bills": [bills._serialize_bill(b) for b in bills_res.scalars().all()],
        "quotations": [quotations._serialize_quotation(q) for q in quots_res.scalars().all()],
        "clients": {
            "rolls": [clients._serialize_client(c) for c in all_clients if c.client_type == "roll"],
            "felts": [clients._serialize_client(c) for c in all_clients if c.client_type == "felt"],
        },
        "notifications": [notifications._serialize_notification(n) for n in notifs_res.scalars().all()],
    }


@app.get("/health")
@app.get(f"{settings.API_V1_STR}/health")
def health_check():
    return {"status": "ok", "version": settings.VERSION}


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

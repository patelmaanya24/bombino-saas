from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from config import settings

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    openapi_url=f"{settings.API_V1_STR}/openapi.json"
)

# CORS configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"], # Frontend origin
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Exception handler for RFC 7807 Problem Details JSON as required in spec
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={
            "type": "about:blank",
            "title": "Internal Server Error",
            "status": 500,
            "detail": str(exc),
            "instance": str(request.url)
        }
    )

from routers import rolls, cuts, orders, bills, clients

app.include_router(rolls.router,   prefix=f"{settings.API_V1_STR}/rolls",   tags=["rolls"])
app.include_router(cuts.router,    prefix=f"{settings.API_V1_STR}/cuts",     tags=["cuts"])
app.include_router(orders.router,  prefix=f"{settings.API_V1_STR}/orders",   tags=["orders"])
app.include_router(bills.router,   prefix=f"{settings.API_V1_STR}/bills",    tags=["bills"])
app.include_router(clients.router, prefix=f"{settings.API_V1_STR}/clients",  tags=["clients"])


@app.get("/health")
def health_check():
    return {"status": "ok", "version": settings.VERSION}

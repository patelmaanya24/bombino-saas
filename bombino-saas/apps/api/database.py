from urllib.parse import parse_qs, urlencode, urlparse, urlunparse
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from typing import AsyncGenerator
from config import settings
from models import Base


def _build_async_db_config(raw_url: str) -> tuple[str, dict]:
    """Normalize a Postgres URL for SQLAlchemy + asyncpg (including Neon pooled URLs)."""
    parsed = urlparse(raw_url)
    scheme = parsed.scheme
    if scheme in ("postgres", "postgresql"):
        scheme = "postgresql+asyncpg"

    query = parse_qs(parsed.query, keep_blank_values=True)
    sslmode = query.pop("sslmode", [None])[0]
    query.pop("channel_binding", None)

    normalized_url = urlunparse(
        parsed._replace(scheme=scheme, query=urlencode(query, doseq=True))
    )

    connect_args: dict = {"statement_cache_size": 0}
    if sslmode and sslmode != "disable":
        connect_args["ssl"] = "require"

    return normalized_url, connect_args


_db_url, _connect_args = _build_async_db_config(settings.DATABASE_URL)

# Async engine for PostgreSQL — reuse pooled connections across warm requests
engine = create_async_engine(
    _db_url,
    echo=False,
    pool_size=5,
    max_overflow=10,
    pool_recycle=300,
    pool_pre_ping=True,
    connect_args=_connect_args,
)

# Async session factory
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False
)

# Dependency for FastAPI
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()

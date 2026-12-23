from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from app.config import settings


def _prepare_db_url(raw_url: str) -> tuple[str, dict]:
    if raw_url.startswith("sqlite"):
        return raw_url, {}

    # Normalize postgres:// or postgresql:// -> postgresql+asyncpg://
    url = raw_url.replace("postgres://", "postgresql+asyncpg://", 1)
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)

    parsed = urlparse(url)
    query = dict(parse_qsl(parsed.query))
    ssl_needed = query.pop("sslmode", None) in ("require", "verify-ca", "verify-full")
    query.pop("channel_binding", None)

    clean_url = urlunparse(parsed._replace(query=urlencode(query)))
    connect_args = {"ssl": True} if ssl_needed else {}
    return clean_url, connect_args


db_url, connect_args = _prepare_db_url(settings.database_url)
engine = create_async_engine(
    db_url,
    echo=False,
    future=True,
    pool_pre_ping=True,
    connect_args=connect_args,
)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


class Base(DeclarativeBase):
    pass


async def init_db() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_db():
    async with AsyncSessionLocal() as session:
        yield session
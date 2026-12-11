from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from .config import settings

_url = settings.database_url
_kwargs: dict = {}
if _url.startswith("sqlite"):
    _kwargs["connect_args"] = {"check_same_thread": False}
    if _url in ("sqlite://", "sqlite:///:memory:"):
        _kwargs["poolclass"] = StaticPool  # одна спільна in-memory БД (для тестів)

engine = create_engine(_url, **_kwargs)

if _url.startswith("sqlite"):

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):  # у SQLite зовнішні ключі за замовчуванням вимкнені
        dbapi_conn.execute("PRAGMA foreign_keys=ON")


SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def migrate(engine_) -> None:
    """Легка міграція для SQLite/PostgreSQL: додає колонки, яких немає у старих базах (без Alembic)."""
    from sqlalchemy import inspect, text
    insp = inspect(engine_)
    if "titles" in insp.get_table_names():
        cols = {c["name"] for c in insp.get_columns("titles")}
        if "directors" not in cols:
            with engine_.begin() as conn:
                conn.execute(text("ALTER TABLE titles ADD COLUMN directors JSON"))
                # старі тайтли: пошуковий рядок оновиться при наступному оновленні деталей

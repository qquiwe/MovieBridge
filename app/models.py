"""Моделі бази даних (ORM). Саме з них будується ER-діаграма для підрозділу 3.3.2."""
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, Column, DateTime, Float, ForeignKey,
                        Integer, String, Table, Text, UniqueConstraint)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


# Зв'язки "багато-до-багатьох"
user_platforms = Table(
    "user_platforms", Base.metadata,
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("platform_id", ForeignKey("platforms.id", ondelete="CASCADE"), primary_key=True),
)
watchlist_table = Table(
    "watchlist", Base.metadata,
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("title_id", ForeignKey("titles.id", ondelete="CASCADE"), primary_key=True),
)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    subscriptions: Mapped[list["Platform"]] = relationship(secondary=user_platforms)
    watchlist: Mapped[list["Title"]] = relationship(secondary=watchlist_table)
    reviews: Mapped[list["Review"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Platform(Base):
    """Стримінговий сервіс (Netflix, Megogo, ...)."""
    __tablename__ = "platforms"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    home_url: Mapped[str | None] = mapped_column(String(300))
    tmdb_provider_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    sa_service_id: Mapped[str | None] = mapped_column(String(50), unique=True)
    # Шаблон посилання на пошук на сайті платформи, напр. https://site/search?q={query}
    search_url_template: Mapped[str | None] = mapped_column(String(400))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Title(Base):
    """Фільм або серіал (метадані з TMDb)."""
    __tablename__ = "titles"
    __table_args__ = (UniqueConstraint("tmdb_id", "media_type"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    tmdb_id: Mapped[int] = mapped_column(Integer, index=True)
    media_type: Mapped[str] = mapped_column(String(10))  # movie | tv
    title: Mapped[str] = mapped_column(String(300))
    original_title: Mapped[str | None] = mapped_column(String(300))
    overview: Mapped[str | None] = mapped_column(Text)
    poster_path: Mapped[str | None] = mapped_column(String(200))
    release_year: Mapped[int | None] = mapped_column(Integer, index=True)
    vote_average: Mapped[float] = mapped_column(Float, default=0.0)
    popularity: Mapped[float] = mapped_column(Float, default=0.0)
    imdb_id: Mapped[str | None] = mapped_column(String(20))
    genres: Mapped[list] = mapped_column(JSON, default=list)
    genres_text: Mapped[str] = mapped_column(Text, default="")  # "|Драма|Комедія|" для фільтрації
    cast_names: Mapped[list] = mapped_column(JSON, default=list)
    directors: Mapped[list] = mapped_column(JSON, default=list)  # режисери (для серіалів - автори/творці)
    search_text: Mapped[str] = mapped_column(Text, default="", index=True)
    details_updated_at: Mapped[datetime | None] = mapped_column(DateTime)  # None = "заготовка" без деталей
    availability_checked_at: Mapped[datetime | None] = mapped_column(DateTime)

    availability: Mapped[list["Availability"]] = relationship(
        back_populates="title", cascade="all, delete-orphan", order_by="Availability.id")
    reviews: Mapped[list["Review"]] = relationship(back_populates="title", cascade="all, delete-orphan")

    @property
    def poster_url(self) -> str | None:
        return f"https://image.tmdb.org/t/p/w342{self.poster_path}" if self.poster_path else None


class Availability(Base):
    """Доступність тайтлу на платформі в регіоні (кеш відповідей API)."""
    __tablename__ = "availability"
    __table_args__ = (UniqueConstraint("title_id", "platform_id", "offer_type"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    title_id: Mapped[int] = mapped_column(ForeignKey("titles.id", ondelete="CASCADE"), index=True)
    platform_id: Mapped[int] = mapped_column(ForeignKey("platforms.id", ondelete="CASCADE"), index=True)
    offer_type: Mapped[str] = mapped_column(String(20))  # subscription | rent | buy | free
    link: Mapped[str] = mapped_column(String(1000))
    link_kind: Mapped[str] = mapped_column(String(20))  # direct | search | justwatch
    price: Mapped[str | None] = mapped_column(String(50))
    audio_uk: Mapped[bool] = mapped_column(Boolean, default=False)
    subs_uk: Mapped[bool] = mapped_column(Boolean, default=False)
    last_checked: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    title: Mapped[Title] = relationship(back_populates="availability")
    platform: Mapped[Platform] = relationship()


class Review(Base):
    """Оцінка (1-10) та необов'язкова рецензія. Текст проходить модерацію."""
    __tablename__ = "reviews"
    __table_args__ = (UniqueConstraint("user_id", "title_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title_id: Mapped[int] = mapped_column(ForeignKey("titles.id", ondelete="CASCADE"))
    score: Mapped[int] = mapped_column(Integer)
    text: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="approved")  # pending | approved | rejected
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    user: Mapped[User] = relationship(back_populates="reviews")
    title: Mapped[Title] = relationship(back_populates="reviews")


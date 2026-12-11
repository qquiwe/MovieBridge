"""Пошук і фільтрація каталогу.

Пошук виконується по локальній БД (поле search_text: назва, актори, режисери; нижній регістр, тож працює для кирилиці).
Якщо підключено TMDb і локальних результатів мало - додатково питаємо TMDb і зберігаємо знайдене.
"""
import logging
from dataclasses import dataclass

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Availability, Title, User
from .catalog import get_source, upsert_title

log = logging.getLogger("cinema.search")
PER_PAGE = 18
SUBSCRIBED_TYPES = ("subscription", "free")


@dataclass
class Filters:
    q: str = ""
    genre: str = ""
    year_from: int | None = None
    year_to: int | None = None
    min_rating: float | None = None
    platform_id: int | None = None
    media_type: str = ""
    only_mine: bool = False
    page: int = 1


def all_genres(db: Session) -> list[str]:
    found: set[str] = set()
    for (genres,) in db.execute(select(Title.genres)):
        found.update(genres or [])
    return sorted(found)


def _build_query(f: Filters, user: User | None, extra_ids: frozenset[int] = frozenset()):
    stmt = select(Title)
    if f.q:
        cond = Title.search_text.contains(f.q.strip().lower())
        if extra_ids:  # тайтли, знайдені в TMDb за іменем актора/режисера
            cond = cond | Title.id.in_(extra_ids)
        stmt = stmt.where(cond)
    if f.genre:
        stmt = stmt.where(Title.genres_text.contains(f"|{f.genre}|"))
    if f.year_from:
        stmt = stmt.where(Title.release_year >= f.year_from)
    if f.year_to:
        stmt = stmt.where(Title.release_year <= f.year_to)
    if f.min_rating:
        stmt = stmt.where(Title.vote_average >= f.min_rating)
    if f.media_type in ("movie", "tv"):
        stmt = stmt.where(Title.media_type == f.media_type)
    if f.platform_id:
        stmt = stmt.where(Title.id.in_(select(Availability.title_id).where(Availability.platform_id == f.platform_id)))
    if f.only_mine and user is not None:
        mine = [p.id for p in user.subscriptions]
        stmt = stmt.where(Title.id.in_(
            select(Availability.title_id).where(Availability.platform_id.in_(mine),
                                                Availability.offer_type.in_(SUBSCRIBED_TYPES))))
    return stmt


def search_titles(db: Session, f: Filters, user: User | None = None) -> tuple[list[Title], int]:
    stmt = _build_query(f, user)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    extra: frozenset[int] = frozenset()

    # Мало локальних результатів - шукаємо у TMDb (лише за текстом і без фільтрів на платформу)
    if f.q and total < 5 and f.page == 1 and not f.platform_id and not f.only_mine:
        try:
            ids = set()
            for item in get_source().search(f.q.strip()):
                ids.add(upsert_title(db, item, full=False).id)
            db.commit()
            extra = frozenset(ids)
            total = db.scalar(select(func.count()).select_from(_build_query(f, user, extra).subquery())) or 0
        except (httpx.HTTPError, ValueError) as e:
            log.warning("Пошук у TMDb не вдався: %s", e)

    rows = db.scalars(
        _build_query(f, user, extra).order_by(Title.popularity.desc(), Title.id)
        .offset((max(f.page, 1) - 1) * PER_PAGE).limit(PER_PAGE)
    ).all()
    return list(rows), total

"""Наповнення каталогу: завантаження метаданих, зіставлення платформ, кеш доступності.

Рівні посилань на перегляд (від кращого до запасного), поле Availability.link_kind:
  direct   - пряме посилання на тайтл у сервісі (Streaming Availability API)
  search   - посилання на пошук за назвою на сайті платформи (шаблон Platform.search_url_template)
  justwatch- сторінка тайтлу "Де дивитися" (TMDb / JustWatch)
"""
import logging
import re
from datetime import timedelta
from functools import lru_cache
from urllib.parse import quote

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Availability, Platform, Title, utcnow
from .availability import StreamingAvailabilityClient
from .demo_data import DemoSource
from .tmdb import TMDbClient

log = logging.getLogger("cinema.catalog")

# Платформи за замовчуванням. tmdb_provider_id / sa_service_id заповнено лише там, де ідентифікатор відомий;
# решту зіставлено за назвою. Шаблони пошуку для українських сервісів залишено порожніми:
# перевірте реальні URL на сайтах і заповніть їх в адмін-панелі.
DEFAULT_PLATFORMS = [
    dict(slug="netflix", name="Netflix", home_url="https://www.netflix.com", tmdb_provider_id=8,
         sa_service_id="netflix", search_url_template="https://www.netflix.com/search?q={query}"),
    dict(slug="megogo", name="Megogo", home_url="https://megogo.net"),
    dict(slug="sweet-tv", name="Sweet.tv", home_url="https://sweet.tv"),
    dict(slug="takflix", name="Takflix"),
    dict(slug="kyivstar-tv", name="Kyivstar TV"),
    dict(slug="apple-tv", name="Apple TV Plus", home_url="https://tv.apple.com", tmdb_provider_id=350,
         sa_service_id="apple"),
    dict(slug="prime-video", name="Amazon Prime Video", home_url="https://www.primevideo.com",
         tmdb_provider_id=119, sa_service_id="prime"),
    dict(slug="disney-plus", name="Disney Plus", home_url="https://www.disneyplus.com",
         tmdb_provider_id=337, sa_service_id="disney"),
]

OFFER_ORDER = {"subscription": 0, "free": 1, "rent": 2, "buy": 3}


# ---------- джерела ----------
@lru_cache
def get_source():
    if settings.demo_mode:
        return DemoSource()
    return TMDbClient(settings.tmdb_api_key, settings.tmdb_language, settings.region)


@lru_cache
def get_sa_client() -> StreamingAvailabilityClient | None:
    if not settings.sa_api_key:
        return None
    return StreamingAvailabilityClient(settings.sa_api_key, settings.sa_base_url,
                                       settings.sa_auth_header, settings.region)


# ---------- платформи ----------
def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9а-яіїєґ]", "", s.lower())


def _slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "platform"


def seed_platforms(db: Session) -> None:
    if db.scalar(select(Platform.id).limit(1)) is None:
        for p in DEFAULT_PLATFORMS:
            db.add(Platform(**p))
        db.commit()


def find_or_create_platform(db: Session, name: str, tmdb_provider_id: int | None = None,
                            sa_service_id: str | None = None, home_url: str | None = None) -> Platform:
    """Знаходить платформу за ID провайдера або за назвою; якщо не знайдено - створює нову."""
    platforms = db.scalars(select(Platform)).all()
    for p in platforms:
        if (tmdb_provider_id and p.tmdb_provider_id == tmdb_provider_id) or \
           (sa_service_id and p.sa_service_id == sa_service_id):
            return p
    target = _norm(name)
    for p in platforms:
        if _norm(p.name) == target or (len(target) > 3 and (target in _norm(p.name) or _norm(p.name) in target)):
            if tmdb_provider_id and p.tmdb_provider_id is None:
                p.tmdb_provider_id = tmdb_provider_id
            if sa_service_id and p.sa_service_id is None:
                p.sa_service_id = sa_service_id
            return p
    slug, n = _slugify(name), 1
    existing = {p.slug for p in platforms}
    while slug in existing:
        n += 1
        slug = f"{_slugify(name)}-{n}"
    p = Platform(slug=slug, name=name, home_url=home_url, tmdb_provider_id=tmdb_provider_id,
                 sa_service_id=sa_service_id)
    db.add(p)
    db.flush()
    return p


# ---------- тайтли ----------
def upsert_title(db: Session, data: dict, full: bool) -> Title:
    t = db.scalar(select(Title).where(Title.tmdb_id == data["tmdb_id"], Title.media_type == data["media_type"]))
    if t is None:
        t = Title(tmdb_id=data["tmdb_id"], media_type=data["media_type"], title=data["title"])
        db.add(t)
    t.title = data["title"] or t.title
    t.original_title = data.get("original_title") or t.original_title
    t.overview = data.get("overview") or t.overview
    t.poster_path = data.get("poster_path") or t.poster_path
    t.release_year = data.get("year") or t.release_year
    t.vote_average = data.get("vote_average", t.vote_average or 0.0)
    t.popularity = data.get("popularity", t.popularity or 0.0)
    if full:
        t.genres = data.get("genres", [])
        t.genres_text = "|" + "|".join(t.genres) + "|" if t.genres else ""
        t.cast_names = data.get("cast", [])
        t.directors = data.get("directors", [])
        t.imdb_id = data.get("imdb_id")
        t.details_updated_at = utcnow()
    t.search_text = _search_text(t)
    db.flush()
    return t


def _search_text(t: Title) -> str:
    """Рядок для пошуку: назви, актори та режисери (у нижньому регістрі)."""
    parts = [t.title, t.original_title or "", *(t.cast_names or []), *(t.directors or [])]
    return " ".join(parts).lower()


def rebuild_search_text(db: Session) -> None:
    """Оновлює пошуковий рядок усіх тайтлів (після міграції додаються актори та режисери)."""
    changed = False
    for t in db.scalars(select(Title)):
        new = _search_text(t)
        if t.search_text != new:
            t.search_text = new
            changed = True
    if changed:
        db.commit()


def is_details_stale(t: Title) -> bool:
    return t.details_updated_at is None or t.directors is None or \
        utcnow() - t.details_updated_at > timedelta(days=settings.details_ttl_days)


def is_availability_stale(t: Title) -> bool:
    return t.availability_checked_at is None or \
        utcnow() - t.availability_checked_at > timedelta(hours=settings.availability_ttl_hours)


# ---------- доступність ----------
def build_offers(db: Session, title: Title, providers: dict | None, sa_options: list[dict] | None) -> list[dict]:
    """Об'єднує дані двох джерел. Ключ пропозиції - (платформа, тип). Пряме посилання з SA має пріоритет."""
    offers: dict[tuple[int, str], dict] = {}
    now = utcnow()

    # 1) TMDb/JustWatch: знаємо, ЧИ є тайтл на платформі, але посилання загальне
    if providers:
        for offer_type in ("subscription", "free", "rent", "buy"):
            for prov in providers.get(offer_type, []):
                platform = find_or_create_platform(db, prov["name"], tmdb_provider_id=prov["id"])
                if platform.search_url_template:
                    link = platform.search_url_template.format(query=quote(title.title))
                    kind = "search"
                else:
                    link, kind = providers.get("link") or f"https://www.themoviedb.org/{title.media_type}/{title.tmdb_id}/watch", "justwatch"
                offers[(platform.id, offer_type)] = dict(
                    platform_id=platform.id, offer_type=offer_type, link=link, link_kind=kind,
                    price=None, audio_uk=False, subs_uk=False, last_checked=now)

    # 2) Streaming Availability: пряме посилання, ціна, мови
    for opt in sa_options or []:
        platform = find_or_create_platform(db, opt["service_name"], sa_service_id=opt["service_id"],
                                           home_url=opt.get("home_page"))
        offers[(platform.id, opt["type"])] = dict(
            platform_id=platform.id, offer_type=opt["type"], link=opt["link"], link_kind="direct",
            price=opt.get("price"), audio_uk=opt["audio_uk"], subs_uk=opt["subs_uk"], last_checked=now)

    # 3) SA недоступний (None) - не втрачаємо раніше отримані прямі посилання
    if sa_options is None:
        for old in title.availability:
            key = (old.platform_id, old.offer_type)
            if old.link_kind == "direct" and key in offers and offers[key]["link_kind"] != "direct":
                offers[key].update(link=old.link, link_kind="direct", price=old.price,
                                   audio_uk=old.audio_uk, subs_uk=old.subs_uk)
    return list(offers.values())


def apply_availability(db: Session, title: Title, providers: dict | None, sa_options: list[dict] | None) -> bool:
    """Замінює кеш доступності тайтла. Якщо TMDb не відповів (providers=None) - залишає старі дані."""
    if providers is None:
        return False
    offers = build_offers(db, title, providers, sa_options)
    title.availability.clear()
    db.flush()
    for o in offers:
        title.availability.append(Availability(**o))
    title.availability_checked_at = utcnow()
    db.flush()
    return True


def _fetch_sa(title: Title) -> list[dict] | None:
    """None = помилка/недоступно (не плутати з [] = "ніде немає")."""
    client = get_sa_client()
    if client is None:
        return None
    try:
        return client.get_options(title.media_type, title.tmdb_id)
    except (httpx.HTTPError, ValueError) as e:
        log.warning("Streaming Availability недоступний для %s/%s: %s", title.media_type, title.tmdb_id, e)
        return None


def refresh_availability(db: Session, title: Title, source=None) -> bool:
    source = source or get_source()
    try:
        providers = source.fetch_providers(title.media_type, title.tmdb_id)
    except (httpx.HTTPError, ValueError) as e:
        log.warning("TMDb providers недоступний для %s/%s: %s", title.media_type, title.tmdb_id, e)
        return False
    ok = apply_availability(db, title, providers, _fetch_sa(title))
    db.commit()
    return ok


def refresh_title(db: Session, title: Title, source=None) -> bool:
    """Повне оновлення: метадані + доступність. Повертає False, якщо джерело недоступне."""
    source = source or get_source()
    try:
        data = source.fetch_title(title.media_type, title.tmdb_id)
    except (httpx.HTTPError, ValueError) as e:
        log.warning("TMDb недоступний для %s/%s: %s", title.media_type, title.tmdb_id, e)
        return False
    if data is None:
        return False
    t = upsert_title(db, data, full=True)
    apply_availability(db, t, data.get("providers"), _fetch_sa(t))
    db.commit()
    return True


def ensure_title(db: Session, media_type: str, tmdb_id: int, background=None) -> Title | None:
    """Повертає тайтл для картки. Немає в БД або є лише "заготовка" - завантажує синхронно;
    застарілі дані віддає одразу, а оновлення виконує у фоні."""
    t = db.scalar(select(Title).where(Title.tmdb_id == tmdb_id, Title.media_type == media_type))
    if t is None or t.details_updated_at is None:
        try:
            data = get_source().fetch_title(media_type, tmdb_id)
        except (httpx.HTTPError, ValueError) as e:
            log.warning("TMDb недоступний для %s/%s: %s", media_type, tmdb_id, e)
            return t  # заготовка (якщо була) або None
        if data is None:
            return None
        t = upsert_title(db, data, full=True)
        apply_availability(db, t, data.get("providers"), _fetch_sa(t))
        db.commit()
        return t
    if (is_details_stale(t) or is_availability_stale(t)) and background is not None:
        background.add_task(refresh_in_background, t.id)
    return t


def refresh_in_background(title_id: int) -> None:
    """Фонова задача: власна сесія БД (сесія запиту вже закрита)."""
    from ..db import SessionLocal
    with SessionLocal() as db:
        t = db.get(Title, title_id)
        if t is None:
            return
        if is_details_stale(t):
            refresh_title(db, t)
        elif is_availability_stale(t):
            refresh_availability(db, t)


def refresh_all_in_background(force: bool = True) -> None:
    """Адмін: оновити доступність усіх тайтлів. Враховуйте ліміти безкоштовних API!"""
    from ..db import SessionLocal
    with SessionLocal() as db:
        for t in db.scalars(select(Title).where(Title.details_updated_at.is_not(None))).all():
            if force or is_availability_stale(t):
                refresh_availability(db, t)


def seed_demo(db: Session) -> None:
    """У демо-режимі наповнює БД прикладами, якщо вона порожня."""
    source = get_source()
    empty = db.scalar(select(Title.id).limit(1)) is None
    for data in source.trending():
        if empty:
            t = upsert_title(db, data, full=True)
            apply_availability(db, t, data.get("providers"), None)
        else:  # стара демо-база без режисерів: донаповнюємо
            t = db.scalar(select(Title).where(Title.tmdb_id == data["tmdb_id"], Title.media_type == data["media_type"]))
            if t is not None and t.directors is None:
                upsert_title(db, data, full=True)
    db.commit()


_last_trending: dict[str, object] = {}


def sync_trending(db: Session) -> None:
    """Раз на 12 годин підтягує популярне з TMDb (створює "заготовки" без деталей)."""
    if settings.demo_mode:
        return
    last = _last_trending.get("at")
    if last and utcnow() - last < timedelta(hours=12):  # type: ignore[operator]
        return
    try:
        for data in get_source().trending():
            upsert_title(db, data, full=False)
        db.commit()
        _last_trending["at"] = utcnow()
    except (httpx.HTTPError, ValueError) as e:
        log.warning("Не вдалося оновити популярне: %s", e)

"""Адміністративна панель: платформи, оновлення даних, модерація."""
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import render, require_admin
from ..models import Availability, Platform, Review, Title, User
from ..services import catalog

router = APIRouter(prefix="/admin")


def _back(url: str, msg: str) -> RedirectResponse:
    return RedirectResponse(f"{url}?msg={quote(msg)}", status_code=303)


@router.get("")
def dashboard(request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    stats = {
        "users": db.scalar(select(func.count(User.id))),
        "titles": db.scalar(select(func.count(Title.id))),
        "offers": db.scalar(select(func.count(Availability.id))),
        "pending": db.scalar(select(func.count(Review.id)).where(Review.status == "pending")),
    }
    platforms = db.scalars(select(Platform).order_by(Platform.name)).all()
    return render(request, "admin_home.html", admin, stats=stats, platforms=platforms)


@router.post("/refresh")
def refresh(background: BackgroundTasks, admin: User = Depends(require_admin)):
    background.add_task(catalog.refresh_all_in_background, True)
    return _back("/admin", "Оновлення доступності запущено у фоновому режимі.")


@router.post("/platforms")
def platform_create(name: str = Form(...), home_url: str = Form(""), search_url_template: str = Form(""),
                    db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    name = name.strip()
    if not name:
        return _back("/admin", "Назва платформи обов'язкова.")
    p = catalog.find_or_create_platform(db, name, home_url=home_url.strip() or None)
    p.search_url_template = _template(search_url_template)
    db.commit()
    return _back("/admin", "Платформу збережено.")


def _template(value: str) -> str | None:
    value = value.strip()
    return value if value and "{query}" in value else None


@router.post("/platforms/{platform_id}")
def platform_update(platform_id: int, name: str = Form(...), home_url: str = Form(""),
                    search_url_template: str = Form(""), is_active: str = Form(""),
                    db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    p = db.get(Platform, platform_id)
    if p is None:
        return _back("/admin", "Платформу не знайдено.")
    p.name = name.strip() or p.name
    p.home_url = home_url.strip() or None
    p.search_url_template = _template(search_url_template)  # має містити {query}
    p.is_active = bool(is_active)
    db.commit()
    return _back("/admin", "Платформу оновлено.")


@router.post("/platforms/{platform_id}/delete")
def platform_delete(platform_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    p = db.get(Platform, platform_id)
    if p is not None:
        db.delete(p)
        db.commit()
    return _back("/admin", "Платформу видалено.")


@router.get("/reviews")
def reviews_page(request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    pending = db.scalars(select(Review).where(Review.status == "pending").order_by(Review.created_at)).all()
    return render(request, "admin_reviews.html", admin, reviews=pending)


@router.post("/reviews/{review_id}/{action}")
def review_moderate(review_id: int, action: str, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    r = db.get(Review, review_id)
    if r is not None and action in ("approve", "reject"):
        r.status = "approved" if action == "approve" else "rejected"
        db.commit()
    return _back("/admin/reviews", "Готово.")


@router.get("/titles")
def titles_page(request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    titles = db.scalars(select(Title).order_by(Title.title)).all()
    return render(request, "admin_titles.html", admin, titles=titles)


@router.post("/titles/{title_id}/delete")
def title_delete(title_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    t = db.get(Title, title_id)
    if t is not None:
        db.delete(t)
        db.commit()
    return _back("/admin/titles", "Тайтл видалено.")


@router.post("/titles/{title_id}/refresh")
def title_refresh(title_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    t = db.get(Title, title_id)
    ok = t is not None and catalog.refresh_title(db, t)
    return _back("/admin/titles", "Дані оновлено." if ok else "Не вдалося оновити дані (джерело недоступне).")

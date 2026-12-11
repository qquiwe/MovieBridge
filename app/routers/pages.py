"""Публічні сторінки: головна, пошук, картка тайтлу, обране, рецензії."""
from urllib.parse import quote, urlencode

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import optional_user, render, require_user
from ..models import Platform, Review, Title, User, watchlist_table
from ..services import catalog
from ..services.search import Filters, all_genres, search_titles

router = APIRouter()


def _int(v: str | None) -> int | None:
    try:
        return int(v) if v not in (None, "") else None
    except ValueError:
        return None


def _float(v: str | None) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


@router.get("/")
def index(request: Request, db: Session = Depends(get_db), user: User | None = Depends(optional_user)):
    catalog.sync_trending(db)
    popular = db.scalars(select(Title).order_by(Title.popularity.desc()).limit(12)).all()
    newest = db.scalars(select(Title).where(Title.release_year.is_not(None))
                        .order_by(Title.release_year.desc(), Title.popularity.desc()).limit(12)).all()
    return render(request, "index.html", user, popular=popular, newest=newest,
                  genres=all_genres(db), platforms=db.scalars(select(Platform).where(Platform.is_active)).all())


@router.get("/search")
def search(request: Request, q: str = "", genre: str = "", year_from: str = "", year_to: str = "",
           min_rating: str = "", platform: str = "", type: str = "", only_mine: str = "", page: int = 1,
           db: Session = Depends(get_db), user: User | None = Depends(optional_user)):
    f = Filters(q=q[:100], genre=genre, year_from=_int(year_from), year_to=_int(year_to),
                min_rating=_float(min_rating), platform_id=_int(platform), media_type=type,
                only_mine=bool(only_mine) and user is not None, page=max(page, 1))
    results, total = search_titles(db, f, user)
    return render(request, "search.html", user, f=f, results=results, total=total,
                  genres=all_genres(db), platforms=db.scalars(select(Platform).where(Platform.is_active)).all(),
                  pages=(total + 17) // 18,
                  base_qs=urlencode([(k, v) for k, v in request.query_params.multi_items() if k not in ('page', 'msg')]))


@router.get("/title/{media_type}/{tmdb_id}")
def title_page(media_type: str, tmdb_id: int, request: Request, background: BackgroundTasks,
               db: Session = Depends(get_db), user: User | None = Depends(optional_user)):
    if media_type not in ("movie", "tv"):
        return render(request, "error.html", user, status_code=404, text="Тайтл не знайдено.")
    t = catalog.ensure_title(db, media_type, tmdb_id, background)
    if t is None or t.details_updated_at is None:
        return render(request, "error.html", user, status_code=404,
                      text="Не вдалося отримати інформацію про тайтл. Спробуйте пізніше.")
    avg = db.scalar(select(func.avg(Review.score)).where(Review.title_id == t.id))
    reviews = db.scalars(select(Review).where(Review.title_id == t.id, Review.status == "approved",
                                              Review.text.is_not(None)).order_by(Review.created_at.desc())).all()
    my_review = next((r for r in user.reviews if r.title_id == t.id), None) if user else None
    in_watchlist = bool(user and t in user.watchlist)
    my_ids = {p.id for p in user.subscriptions} if user else set()
    offers = sorted(t.availability, key=lambda a: (a.offer_type != "subscription", a.platform.name))
    return render(request, "title.html", user, t=t, offers=offers, avg=avg, reviews=reviews,
                  my_review=my_review, in_watchlist=in_watchlist, my_ids=my_ids)


@router.post("/title/{media_type}/{tmdb_id}/watchlist")
def toggle_watchlist(media_type: str, tmdb_id: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    t = db.scalar(select(Title).where(Title.media_type == media_type, Title.tmdb_id == tmdb_id))
    if t is not None:
        if t in user.watchlist:
            user.watchlist.remove(t)
        else:
            user.watchlist.append(t)
        db.commit()
    return RedirectResponse(f"/title/{media_type}/{tmdb_id}", status_code=303)


@router.post("/title/{media_type}/{tmdb_id}/review")
def post_review(media_type: str, tmdb_id: int, score: int = Form(...), text: str = Form(""),
                db: Session = Depends(get_db), user: User = Depends(require_user)):
    t = db.scalar(select(Title).where(Title.media_type == media_type, Title.tmdb_id == tmdb_id))
    back = f"/title/{media_type}/{tmdb_id}"
    if t is None:
        return RedirectResponse("/", status_code=303)
    if not 1 <= score <= 10:
        return RedirectResponse(f"{back}?msg={quote('Оцінка має бути від 1 до 10.')}", status_code=303)
    text = text.strip()[:2000]
    review = db.scalar(select(Review).where(Review.user_id == user.id, Review.title_id == t.id))
    if review is None:
        review = Review(user_id=user.id, title_id=t.id)
        db.add(review)
    review.score = score
    review.text = text or None
    review.status = "pending" if text else "approved"  # текст публікується лише після модерації
    db.commit()
    msg = "Рецензію надіслано на модерацію." if text else "Оцінку збережено."
    return RedirectResponse(f"{back}?msg={quote(msg)}", status_code=303)


@router.post("/review/{review_id}/delete")
def delete_review(review_id: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    r = db.get(Review, review_id)
    back = "/"
    if r is not None and (r.user_id == user.id or user.is_admin):
        back = f"/title/{r.title.media_type}/{r.title.tmdb_id}"
        db.delete(r)
        db.commit()
    return RedirectResponse(back, status_code=303)


@router.get("/watchlist")
def watchlist_page(request: Request, user: User = Depends(require_user)):
    return render(request, "watchlist.html", user, items=user.watchlist)

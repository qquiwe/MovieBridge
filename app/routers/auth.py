"""Реєстрація, вхід, вихід, профіль, підписки, рекомендації."""
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..deps import COOKIE_NAME, optional_user, render, require_user
from ..models import Platform, User
from ..security import (create_access_token, hash_password, validate_email,
                        validate_password, verify_password)
from ..services.recommender import recommend

router = APIRouter()


def _login_response(user: User, to: str = "/") -> RedirectResponse:
    resp = RedirectResponse(to, status_code=303)
    resp.set_cookie(COOKIE_NAME, create_access_token(user.id), httponly=True, samesite="strict",
                    secure=settings.cookie_secure, max_age=settings.access_token_minutes * 60)
    return resp


def _safe_next(next_url: str) -> str:
    # дозволяємо лише внутрішні шляхи, щоб уникнути open redirect
    return next_url if next_url.startswith("/") and not next_url.startswith("//") else "/"


@router.get("/register")
def register_form(request: Request, user: User | None = Depends(optional_user)):
    return render(request, "register.html", user, error=None, form={})


@router.post("/register")
def register(request: Request, name: str = Form(""), email: str = Form(""), password: str = Form(""),
             password2: str = Form(""), accept: str = Form(""), db: Session = Depends(get_db)):
    email = email.strip().lower()
    name = name.strip()
    form = {"name": name, "email": email}
    error = None
    if not 1 <= len(name) <= 100:
        error = "Вкажіть ім'я (до 100 символів)."
    elif not validate_email(email):
        error = "Некоректна адреса електронної пошти."
    elif validate_password(password):
        error = validate_password(password)
    elif password != password2:
        error = "Паролі не збігаються."
    elif not accept:
        error = "Потрібно прийняти умови користування сервісом."
    elif db.scalar(select(User).where(User.email == email)):
        error = "Користувач із такою поштою вже зареєстрований."
    if error:
        return render(request, "register.html", None, status_code=400, error=error, form=form)
    user = User(name=name, email=email, password_hash=hash_password(password),
                is_admin=bool(settings.admin_email) and email == settings.admin_email.strip().lower())
    db.add(user)
    db.commit()
    return RedirectResponse(f"/login?msg={quote('Реєстрація успішна. Увійдіть до облікового запису.')}", status_code=303)


@router.get("/login")
def login_form(request: Request, next: str = "/", user: User | None = Depends(optional_user)):
    return render(request, "login.html", user, error=None, next=_safe_next(next), email="")


@router.post("/login")
def login(request: Request, email: str = Form(""), password: str = Form(""), next: str = Form("/"),
          db: Session = Depends(get_db)):
    email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(password, user.password_hash):
        # однакове повідомлення, щоб не розкривати, чи існує така пошта
        return render(request, "login.html", None, status_code=400, error="Невірна пошта або пароль.",
                      next=_safe_next(next), email=email)
    return _login_response(user, _safe_next(next))


@router.post("/logout")
def logout():
    resp = RedirectResponse("/", status_code=303)
    resp.delete_cookie(COOKIE_NAME)
    return resp


@router.get("/profile")
def profile_form(request: Request, user: User = Depends(require_user)):
    return render(request, "profile.html", user, error=None)


@router.post("/profile")
def profile_update(request: Request, name: str = Form(""), old_password: str = Form(""),
                   new_password: str = Form(""), db: Session = Depends(get_db), user: User = Depends(require_user)):
    name = name.strip()
    if not 1 <= len(name) <= 100:
        return render(request, "profile.html", user, status_code=400, error="Вкажіть ім'я (до 100 символів).")
    if new_password:
        if not verify_password(old_password, user.password_hash):
            return render(request, "profile.html", user, status_code=400, error="Поточний пароль невірний.")
        err = validate_password(new_password)
        if err:
            return render(request, "profile.html", user, status_code=400, error=err)
        user.password_hash = hash_password(new_password)
    user.name = name
    db.commit()
    return RedirectResponse(f"/profile?msg={quote('Профіль оновлено.')}", status_code=303)


@router.get("/subscriptions")
def subscriptions_form(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    platforms = db.scalars(select(Platform).where(Platform.is_active).order_by(Platform.name)).all()
    return render(request, "subscriptions.html", user, platforms=platforms, mine={p.id for p in user.subscriptions})


@router.post("/subscriptions")
async def subscriptions_save(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    form = await request.form()
    ids = {int(v) for v in form.getlist("platform") if str(v).isdigit()}
    user.subscriptions = list(db.scalars(select(Platform).where(Platform.id.in_(ids), Platform.is_active)).all())
    db.commit()
    return RedirectResponse(f"/subscriptions?msg={quote('Підписки збережено.')}", status_code=303)


@router.get("/recommendations")
def recommendations(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    return render(request, "recommendations.html", user, recs=recommend(db, user), has_subs=bool(user.subscriptions))


"""Залежності FastAPI: поточний користувач, перевірка ролей, шаблони."""
from pathlib import Path

from fastapi import Depends, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import User
from .security import decode_access_token

COOKIE_NAME = "access_token"
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


class NotAuthenticated(Exception):
    def __init__(self, next_url: str = "/"):
        self.next_url = next_url


class Forbidden(Exception):
    pass


def optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    user_id = decode_access_token(token)
    return db.get(User, user_id) if user_id else None


def require_user(request: Request, user: User | None = Depends(optional_user)) -> User:
    if user is None:
        raise NotAuthenticated(request.url.path)
    return user


def require_admin(user: User = Depends(require_user)) -> User:
    if not user.is_admin:
        raise Forbidden()
    return user


def render(request: Request, name: str, user: User | None, status_code: int = 200, **ctx):
    ctx.update(user=user, demo=settings.demo_mode, msg=request.query_params.get("msg"))
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)

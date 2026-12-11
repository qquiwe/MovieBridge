from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import settings
from .db import SessionLocal, engine, migrate
from .deps import Forbidden, NotAuthenticated, optional_user, render
from .models import Base
from .routers import admin, auth, pages
from .services import catalog


@asynccontextmanager
async def lifespan(app: FastAPI):
    migrate(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        catalog.seed_platforms(db)
        catalog.rebuild_search_text(db)
        if settings.demo_mode:
            catalog.seed_demo(db)
    yield


app = FastAPI(title="MovieBridge", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
app.include_router(pages.router)
app.include_router(auth.router)
app.include_router(admin.router)


@app.exception_handler(NotAuthenticated)
async def _not_auth(request: Request, exc: NotAuthenticated):
    return RedirectResponse(f"/login?next={exc.next_url}", status_code=303)


def _user_or_none(request: Request):
    with SessionLocal() as db:
        return optional_user(request, db)


@app.exception_handler(Forbidden)
async def _forbidden(request: Request, exc: Forbidden):
    return render(request, "error.html", _user_or_none(request), status_code=403, text="Недостатньо прав доступу.")


@app.exception_handler(StarletteHTTPException)
async def _http_error(request: Request, exc: StarletteHTTPException):
    text = "Сторінку не знайдено." if exc.status_code == 404 else "Сталася помилка."
    return render(request, "error.html", _user_or_none(request), status_code=exc.status_code, text=text)

"""Автотести. Покривають сценарії розділу 4: автентифікація, пошук, картка, підписки, рекомендації, адмінка."""
from sqlalchemy import select

from app.models import Availability, Platform, Review, Title
from app.security import hash_password, validate_password, verify_password
from app.services import catalog
from app.services.availability import normalize_options
from app.services.recommender import cosine, features, recommend
from app.services.tmdb import normalize_providers
from .conftest import register_and_login


# ---------- безпека ----------
def test_password_hash_and_validation():
    h = hash_password("Passw0rdX")
    assert h != "Passw0rdX" and verify_password("Passw0rdX", h) and not verify_password("wrong", h)
    assert validate_password("short1")            # занадто короткий
    assert validate_password("onlyletters")       # без цифр
    assert validate_password("Passw0rdX") is None


def test_register_validation(client):
    r = client.post("/register", data={"name": "A", "email": "bad", "password": "Passw0rdX",
                                       "password2": "Passw0rdX", "accept": "1"})
    assert r.status_code == 400 and "пошти" in r.text
    r = client.post("/register", data={"name": "A", "email": "a@b.com", "password": "Passw0rdX",
                                       "password2": "Different1", "accept": "1"})
    assert "не збігаються" in r.text


def test_login_wrong_password_generic_error(client):
    register_and_login(client, "u1@example.com")
    client.cookies.clear()
    r = client.post("/login", data={"email": "u1@example.com", "password": "Wrong1234"})
    assert r.status_code == 400 and "Невірна пошта або пароль" in r.text
    r = client.post("/login", data={"email": "nobody@example.com", "password": "Wrong1234"})
    assert "Невірна пошта або пароль" in r.text


def test_login_sets_httponly_cookie_and_open_redirect_blocked(client):
    client.cookies.clear()
    register_and_login(client, "u2@example.com")
    client.cookies.clear()
    r = client.post("/login", data={"email": "u2@example.com", "password": "Passw0rdX", "next": "//evil.com"},
                    follow_redirects=False)
    assert r.headers["location"] == "/"
    assert "httponly" in r.headers["set-cookie"].lower() and "samesite=strict" in r.headers["set-cookie"].lower()


def test_protected_pages_redirect_to_login(client):
    client.cookies.clear()
    r = client.get("/recommendations", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


# ---------- пошук ----------
def test_search_cyrillic_case_insensitive(client):
    r = client.get("/search", params={"q": "МАТРИЦЯ"})
    assert r.status_code == 200 and "Матриця" in r.text


def test_search_filters(client):
    r = client.get("/search", params={"genre": "Анімація"})
    assert "Віднесені привидами" in r.text and "Матриця" not in r.text
    r = client.get("/search", params={"type": "tv"})
    assert "Дивні дива" in r.text and "Початок" not in r.text
    r = client.get("/search", params={"min_rating": "8.8"})
    assert "Пуститися берега" in r.text and "Матриця" not in r.text
    r = client.get("/search", params={"year_from": "2015"})
    assert "Дивні дива" in r.text and "Хрещений батько" not in r.text


def test_search_by_platform(client, db):
    megogo = db.scalar(select(Platform).where(Platform.slug == "megogo"))
    r = client.get("/search", params={"platform": megogo.id})
    assert "Форрест Ґамп" in r.text and "Дивні дива" not in r.text


def test_search_nothing_found(client):
    r = client.get("/search", params={"q": "zzzzzzzz"})
    assert "Нічого не знайдено" in r.text


# ---------- картка тайтлу ----------
def test_title_page_shows_offers_and_fallback_links(client):
    r = client.get("/title/movie/603")
    assert r.status_code == 200
    assert "Netflix" in r.text and "Megogo" in r.text
    assert "https://www.netflix.com/search?q=" in r.text      # рівень "search"
    assert "themoviedb.org/movie/603/watch" in r.text         # рівень "justwatch"


def test_title_not_found(client):
    assert client.get("/title/movie/99999999").status_code == 404
    assert client.get("/title/book/1").status_code == 404


# ---------- підписки, обране, рекомендації ----------
def test_subscriptions_and_highlight(client, db):
    client.cookies.clear()
    register_and_login(client, "sub@example.com")
    netflix = db.scalar(select(Platform).where(Platform.slug == "netflix"))
    r = client.post("/subscriptions", data={"platform": [str(netflix.id)]}, follow_redirects=False)
    assert r.status_code == 303
    assert "ваша підписка" in client.get("/title/movie/603").text


def test_watchlist_toggle(client):
    client.cookies.clear()
    register_and_login(client, "wl@example.com")
    client.post("/title/movie/603/watchlist")
    assert "Матриця" in client.get("/watchlist").text
    client.post("/title/movie/603/watchlist")
    assert "Матриця" not in client.get("/watchlist").text


def test_recommendation_content_and_boost(client, db):
    client.cookies.clear()
    register_and_login(client, "rec@example.com")
    client.post("/title/movie/603/watchlist")             # Матриця: фантастика + бойовик
    from app.models import User
    user = db.scalar(select(User).where(User.email == "rec@example.com"))
    recs = recommend(db, user, limit=20)
    ids = [r.title.tmdb_id for r in recs]
    assert 603 not in ids                                  # вже в обраному
    assert ids.index(27205) < ids.index(129)               # "Початок" ближчий за аніме
    # підписка на Netflix піднімає тайтли з Netflix
    netflix = db.scalar(select(Platform).where(Platform.slug == "netflix"))
    user.subscriptions = [netflix]
    db.commit()
    boosted = {r.title.tmdb_id: r for r in recommend(db, user, limit=20)}
    base = {r.title.tmdb_id: r for r in recs}
    assert boosted[27205].score > base[27205].score and "Netflix" in boosted[27205].platforms


def test_recommendations_cold_start_page(client):
    client.cookies.clear()
    register_and_login(client, "cold@example.com")
    r = client.get("/recommendations")
    assert r.status_code == 200 and "Популярне" in r.text


def test_cosine_basic():
    assert cosine({"a": 1}, {"a": 2}) == 1.0
    assert cosine({"a": 1}, {"b": 1}) == 0.0
    assert cosine({}, {"b": 1}) == 0.0


# ---------- рецензії та модерація ----------
def test_review_moderation_flow(client, db):
    client.cookies.clear()
    register_and_login(client, "rev@example.com", name="Рецензент")
    client.post("/title/movie/603/review", data={"score": "9", "text": "Чудовий фільм про вибір."})
    assert "очікує модерації" in client.get("/title/movie/603").text        # автор бачить статус
    client.cookies.clear()
    assert "Чудовий фільм про вибір." not in client.get("/title/movie/603").text   # решта - ще ні

    client.cookies.clear()
    register_and_login(client, "admin@example.com", name="Адмін")
    assert "Чудовий фільм про вибір." in client.get("/admin/reviews").text
    rid = db.scalar(select(Review.id).where(Review.text.like("Чудовий%")))
    client.post(f"/admin/reviews/{rid}/approve")
    client.cookies.clear()
    assert "Чудовий фільм про вибір." in client.get("/title/movie/603").text


def test_review_score_validation(client):
    client.cookies.clear()
    register_and_login(client, "bad@example.com")
    r = client.post("/title/movie/603/review", data={"score": "11"}, follow_redirects=False)
    assert "msg=" in r.headers["location"]


def test_admin_forbidden_for_regular_user(client):
    client.cookies.clear()
    register_and_login(client, "plain@example.com")
    assert client.get("/admin").status_code == 403
    client.cookies.clear()
    assert client.get("/admin", follow_redirects=False).status_code == 303


def test_admin_platform_crud(client, db):
    client.cookies.clear()
    register_and_login(client, "admin@example.com")
    client.post("/admin/platforms", data={"name": "Тест-ТВ", "home_url": "https://t.tv",
                                          "search_url_template": "https://t.tv/s?q={query}"})
    p = db.scalar(select(Platform).where(Platform.name == "Тест-ТВ"))
    assert p and p.search_url_template.endswith("{query}")
    client.post(f"/admin/platforms/{p.id}", data={"name": "Тест-ТВ", "search_url_template": "без-шаблону"})
    db.refresh(p)
    assert p.search_url_template is None                   # без {query} шаблон відхиляється
    client.post(f"/admin/platforms/{p.id}/delete")
    db.expire_all()
    assert db.scalar(select(Platform).where(Platform.name == "Тест-ТВ")) is None


# ---------- інтеграції (без мережі) ----------
SA_SAMPLE = {"streamingOptions": {"ua": [
    {"service": {"id": "netflix", "name": "Netflix", "homePage": "https://netflix.com"}, "type": "subscription",
     "link": "https://www.netflix.com/title/1", "videoLink": "https://www.netflix.com/watch/1",
     "audios": [{"language": "ukr"}], "subtitles": [{"locale": {"language": "ukr"}}]},
    {"service": {"id": "apple", "name": "Apple TV"}, "type": "rent", "link": "https://tv.apple.com/x",
     "price": {"formatted": "99 UAH"}},
    {"service": {"id": "x"}, "type": "weird", "link": "https://x"},
]}}


def test_normalize_streaming_availability():
    opts = normalize_options(SA_SAMPLE, "ua")
    assert len(opts) == 2
    n = next(o for o in opts if o["service_id"] == "netflix")
    assert n["link"].endswith("/watch/1") and n["audio_uk"] and n["subs_uk"]
    assert next(o for o in opts if o["service_id"] == "apple")["price"] == "99 UAH"


def test_normalize_tmdb_providers():
    raw = {"results": {"UA": {"link": "L", "flatrate": [{"provider_id": 8, "provider_name": "Netflix"}],
                              "ads": [{"provider_id": 5, "provider_name": "X"}]}}}
    p = normalize_providers(raw, "UA")
    assert p["subscription"][0]["name"] == "Netflix" and p["free"][0]["id"] == 5 and p["link"] == "L"
    assert normalize_providers({"results": {}}, "UA")["subscription"] == []
    assert normalize_providers(None, "UA") is None


def test_direct_link_overrides_search_and_survives_sa_outage(client, db):
    t = db.scalar(select(Title).where(Title.tmdb_id == 603))
    providers = {"link": "L", "subscription": [{"id": 8, "name": "Netflix"}], "rent": [], "buy": [], "free": []}
    catalog.apply_availability(db, t, providers, normalize_options(SA_SAMPLE, "ua"))
    db.commit()
    nf = next(a for a in t.availability if a.platform.slug == "netflix")
    assert nf.link_kind == "direct" and nf.audio_uk
    # SA лягло (None) - пряме посилання не втрачається
    catalog.apply_availability(db, t, providers, None)
    db.commit()
    nf = next(a for a in t.availability if a.platform.slug == "netflix")
    assert nf.link_kind == "direct"
    # TMDb лягло (None) - кеш не чіпаємо
    before = len(t.availability)
    assert catalog.apply_availability(db, t, None, None) is False and len(t.availability) == before


def test_unknown_provider_creates_platform(db):
    p = catalog.find_or_create_platform(db, "Нова Платформа ТВ", tmdb_provider_id=424242)
    db.commit()
    assert p.id and catalog.find_or_create_platform(db, "Нова Платформа ТВ", tmdb_provider_id=424242).id == p.id


# ---------- пошук за акторами і режисерами ----------
def test_search_by_actor_and_director(client):
    r = client.get("/search", params={"q": "нолан"})
    assert r.status_code == 200 and "Інтерстеллар" in r.text and "Темний лицар" in r.text
    r = client.get("/search", params={"q": "кіану"})
    assert "Матриця" in r.text and "Форрест" not in r.text


def test_title_page_shows_director(client):
    r = client.get("/title/movie/27205")
    assert "Режисер" in r.text and "Крістофер Нолан" in r.text


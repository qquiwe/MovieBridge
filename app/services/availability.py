"""Клієнт Streaming Availability API (Movie of the Night): прямі посилання на тайтл у сервісі.

Безкоштовний план: 100 запитів на добу, тому результати кешуються в БД (див. catalog.py).
Формат відповіді звірено з openapi.yaml проєкту; точний шлях запиту /shows/{movie|tv}/{tmdb_id}
варто перевірити на docs.movieofthenight.com при першому запуску з реальним ключем.
"""
import httpx

SA_TYPES = {"subscription": "subscription", "addon": "subscription", "free": "free", "rent": "rent", "buy": "buy"}


def _has_uk(locales: list[dict]) -> bool:
    return any((loc.get("language") or "").lower() in ("ukr", "uk") for loc in locales)


def normalize_options(show: dict, country: str) -> list[dict]:
    """Відповідь /shows/... -> список пропозицій для країни."""
    out = []
    for opt in (show.get("streamingOptions") or {}).get(country.lower(), []) or []:
        offer_type = SA_TYPES.get(opt.get("type"))
        service = opt.get("service") or {}
        if not offer_type or not service.get("id"):
            continue
        price = opt.get("price") or {}
        out.append({
            "service_id": service["id"],
            "service_name": service.get("name") or service["id"],
            "home_page": service.get("homePage"),
            "type": offer_type,
            # videoLink веде прямо на відео, link - на сторінку тайтлу (є завжди)
            "link": opt.get("videoLink") or opt.get("link"),
            "price": price.get("formatted"),
            "audio_uk": _has_uk(opt.get("audios") or []),
            "subs_uk": any(_has_uk([s.get("locale") or {}]) for s in (opt.get("subtitles") or [])),
        })
    return [o for o in out if o["link"]]


class StreamingAvailabilityClient:
    def __init__(self, api_key: str, base_url: str, auth_header: str = "X-API-Key",
                 country: str = "ua", client: httpx.Client | None = None):
        self.base_url = base_url.rstrip("/")
        self.country = country.lower()
        self.headers = {auth_header: api_key}
        self.http = client or httpx.Client(timeout=10)

    def get_options(self, media_type: str, tmdb_id: int) -> list[dict]:
        r = self.http.get(f"{self.base_url}/shows/{media_type}/{tmdb_id}",
                          params={"country": self.country}, headers=self.headers)
        if r.status_code == 404:
            return []  # тайтла немає в базі сервісу - це не помилка
        r.raise_for_status()
        return normalize_options(r.json(), self.country)

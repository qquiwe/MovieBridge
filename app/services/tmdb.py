"""Клієнт TMDb API та нормалізація відповідей до єдиного формату.

Єдиний формат тайтлу (dict):
    tmdb_id, media_type, title, original_title, overview, poster_path, year,
    vote_average, popularity, genres[], cast[], imdb_id,
    providers: {"link": str, "subscription": [{"id", "name"}], "rent": [...], "buy": [...], "free": [...]} | None
"""
import httpx

from ..config import settings

BASE = "https://api.themoviedb.org/3"


def _year(date: str | None) -> int | None:
    return int(date[:4]) if date and date[:4].isdigit() else None


def normalize_providers(raw: dict | None, region: str) -> dict | None:
    """Відповідь /watch/providers -> {"link", "subscription", "rent", "buy", "free"} для регіону."""
    if raw is None:
        return None
    reg = (raw.get("results") or {}).get(region) or {}

    def pick(*keys):
        out, seen = [], set()
        for key in keys:
            for p in reg.get(key, []) or []:
                if p["provider_id"] not in seen:
                    seen.add(p["provider_id"])
                    out.append({"id": p["provider_id"], "name": p["provider_name"]})
        return out

    return {
        "link": reg.get("link"),
        "subscription": pick("flatrate"),
        "rent": pick("rent"),
        "buy": pick("buy"),
        "free": pick("free", "ads"),
    }


def normalize_item(raw: dict, media_type: str | None = None) -> dict:
    """Елемент зі /search, /trending або /movie/{id}, /tv/{id} -> єдиний формат."""
    mt = media_type or raw.get("media_type") or ("tv" if "name" in raw else "movie")
    is_tv = mt == "tv"
    return {
        "tmdb_id": raw["id"],
        "media_type": mt,
        "title": (raw.get("name") if is_tv else raw.get("title")) or "",
        "original_title": (raw.get("original_name") if is_tv else raw.get("original_title")),
        "overview": raw.get("overview") or "",
        "poster_path": raw.get("poster_path"),
        "year": _year(raw.get("first_air_date") if is_tv else raw.get("release_date")),
        "vote_average": float(raw.get("vote_average") or 0),
        "popularity": float(raw.get("popularity") or 0),
    }


def normalize_details(raw: dict, media_type: str, region: str) -> dict:
    data = normalize_item(raw, media_type)
    data["genres"] = [g["name"] for g in raw.get("genres", [])]
    credits = raw.get("credits") or {}
    data["cast"] = [c["name"] for c in credits.get("cast", [])[:8]]
    directors = [c["name"] for c in credits.get("crew", []) if c.get("job") == "Director"]
    directors += [c["name"] for c in raw.get("created_by", []) or []]  # серіали: автори
    data["directors"] = list(dict.fromkeys(directors))[:4]
    data["imdb_id"] = raw.get("imdb_id") or (raw.get("external_ids") or {}).get("imdb_id")
    data["providers"] = normalize_providers(raw.get("watch/providers"), region)
    return data


class TMDbClient:
    def __init__(self, api_key: str, language: str = "uk-UA", region: str = "UA", client: httpx.Client | None = None):
        self.language = language
        self.region = region
        self.http = client or httpx.Client(timeout=10)
        # v4 "Read Access Token" починається з "eyJ" і передається заголовком; v3 ключ - параметром
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key.startswith("eyJ") else {}
        self._params = {} if api_key.startswith("eyJ") else {"api_key": api_key}

    def _get(self, path: str, **params) -> dict:
        r = self.http.get(f"{BASE}{path}", params={**self._params, "language": self.language, **params},
                          headers=self._headers)
        r.raise_for_status()
        return r.json()

    def fetch_title(self, media_type: str, tmdb_id: int) -> dict | None:
        try:
            raw = self._get(f"/{media_type}/{tmdb_id}", append_to_response="credits,external_ids,watch/providers")
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                return None
            raise
        return normalize_details(raw, media_type, self.region)

    def fetch_providers(self, media_type: str, tmdb_id: int) -> dict | None:
        raw = self._get(f"/{media_type}/{tmdb_id}/watch/providers")
        return normalize_providers(raw, self.region)

    def search(self, query: str) -> list[dict]:
        """Пошук за назвою; якщо знайдено людину (актор/режисер) - додаємо її відомі роботи (known_for)."""
        raw = self._get("/search/multi", query=query, include_adult="false")
        out = []
        for r in raw.get("results", []):
            if r.get("media_type") in ("movie", "tv"):
                out.append(normalize_item(r))
            elif r.get("media_type") == "person":
                out += [normalize_item(k) for k in r.get("known_for", []) if k.get("media_type") in ("movie", "tv")]
        return out

    def trending(self) -> list[dict]:
        raw = self._get("/trending/all/week")
        return [normalize_item(r) for r in raw.get("results", []) if r.get("media_type") in ("movie", "tv")]

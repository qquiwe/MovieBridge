"""Гібридна рекомендаційна модель (контентна фільтрація + буст за підписками).

Алгоритм (для підрозділу 3.3.1):
1. Ознаки тайтла: жанри (вага 1.0), перші 5 акторів (0.5), тип контенту фільм/серіал (0.3).
2. Профіль користувача = сума ознак тайтлів зі списку "Обране" (вага +1.0)
   і оцінених тайтлів (вага (score-5)/5: від -0.8 для оцінки 1 до +1.0 для оцінки 10).
3. content = max(0, cosine(профіль, ознаки кандидата)).
4. Якщо кандидат доступний на підключеній підписці (тип subscription або free):
       score = content * (1 + BOOST) + 0.05 * (rating / 10)
   інакше:
       score = content + 0.05 * (rating / 10)
   BOOST береться з налаштувань (за замовчуванням 0.5).
5. "Відсоток збігу" для інтерфейсу = round(100 * min(score, 1)).
6. Холодний старт (профіль порожній): score = (rating / 10) * (1 + BOOST, якщо є на підписці).
Результат кешується окремо (TTL 6 год у ТЗ); у цій реалізації розрахунок швидкий і кеш не потрібен.
"""
import math
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Title, User

SUBSCRIBED_TYPES = ("subscription", "free")


@dataclass
class Recommendation:
    title: Title
    score: float
    percent: int
    platforms: list[str] = field(default_factory=list)  # підключені підписки, де тайтл доступний
    reason: str = ""


def features(t: Title) -> dict[str, float]:
    f: dict[str, float] = {}
    for g in t.genres or []:
        f[f"g:{g}"] = 1.0
    for a in (t.cast_names or [])[:5]:
        f[f"a:{a}"] = 0.5
    f[f"t:{t.media_type}"] = 0.3
    return f


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    dot = sum(v * b[k] for k, v in a.items() if k in b)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def build_profile(user: User) -> tuple[dict[str, float], set[int]]:
    weights: dict[int, float] = {}
    titles: dict[int, Title] = {}
    for t in user.watchlist:
        weights[t.id] = weights.get(t.id, 0.0) + 1.0
        titles[t.id] = t
    for r in user.reviews:
        weights[r.title_id] = weights.get(r.title_id, 0.0) + (r.score - 5) / 5
        titles[r.title_id] = r.title
    profile: dict[str, float] = {}
    for tid, w in weights.items():
        for k, v in features(titles[tid]).items():
            profile[k] = profile.get(k, 0.0) + w * v
    return profile, set(weights)


def available_on(t: Title, platform_ids: set[int]) -> list[str]:
    return sorted({a.platform.name for a in t.availability
                   if a.platform_id in platform_ids and a.offer_type in SUBSCRIBED_TYPES})


def recommend(db: Session, user: User, limit: int = 12) -> list[Recommendation]:
    profile, seen = build_profile(user)
    my_platforms = {p.id for p in user.subscriptions}
    boost = settings.recommend_boost
    cold = not profile

    out: list[Recommendation] = []
    candidates = db.scalars(select(Title).where(Title.details_updated_at.is_not(None))).all()
    for t in candidates:
        if t.id in seen:
            continue
        mine = available_on(t, my_platforms)
        prior = 0.05 * (t.vote_average / 10)
        if cold:
            score = (t.vote_average / 10) * (1 + boost if mine else 1)
        else:
            content = max(0.0, cosine(profile, features(t)))
            score = content * (1 + boost if mine else 1) + prior
        reason = ("Доступно за вашою підпискою" if mine else "Може сподобатися за вашими вподобаннями")
        if cold:
            reason = "Популярне на ваших підписках" if mine else "Популярне"
        out.append(Recommendation(t, score, round(100 * min(score, 1)), mine, reason))

    out.sort(key=lambda r: (-r.score, r.title.id))
    return out[:limit]

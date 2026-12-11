"""Налаштування застосунку. Значення беруться зі змінних середовища або файлу .env."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # База даних: SQLite для розробки, PostgreSQL для "бойового" запуску,
    # напр. postgresql+psycopg://user:pass@localhost:5432/cinema
    database_url: str = "sqlite:///./cinema.db"

    # Безпека
    secret_key: str = "dev-secret-change-me"
    cookie_secure: bool = False  # True, коли сайт працює через HTTPS
    access_token_minutes: int = 60 * 24
    admin_email: str = ""  # користувач із цією поштою при реєстрації стає адміністратором

    # TMDb (метадані). Порожній ключ = демо-режим із вбудованими прикладами.
    tmdb_api_key: str = ""
    tmdb_language: str = "uk-UA"
    region: str = "UA"

    # Streaming Availability API (прямі посилання). Необов'язково.
    sa_api_key: str = ""
    sa_base_url: str = "https://api.movieofthenight.com/v4"
    sa_auth_header: str = "X-API-Key"  # для RapidAPI: X-RapidAPI-Key

    # Кешування
    details_ttl_days: int = 7
    availability_ttl_hours: int = 24

    # Рекомендації
    recommend_boost: float = 0.5

    @property
    def demo_mode(self) -> bool:
        return not self.tmdb_api_key


settings = Settings()

import os

os.environ["DATABASE_URL"] = "sqlite://"   # in-memory БД для тестів
os.environ["TMDB_API_KEY"] = ""            # демо-режим
os.environ["SA_API_KEY"] = ""
os.environ["ADMIN_EMAIL"] = "admin@example.com"
os.environ["SECRET_KEY"] = "test-secret-key-that-is-long-enough-32b"

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.db import SessionLocal


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:   # запускає lifespan: створює таблиці й демо-дані
        yield c


@pytest.fixture()
def db():
    with SessionLocal() as s:
        yield s


def register_and_login(client, email, password="Passw0rdX", name="Тест"):
    client.post("/register", data={"name": name, "email": email, "password": password,
                                   "password2": password, "accept": "1"})
    r = client.post("/login", data={"email": email, "password": password}, follow_redirects=False)
    return r

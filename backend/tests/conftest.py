import os

os.environ["ENVIRONMENT"] = "test"
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["SECRET_KEY"] = "test-secret-key-for-workmate-ai-32b"
os.environ["DEMO_SEED"] = "false"
os.environ["EMBEDDED_WORKER"] = "false"
os.environ["OPENAI_API_KEY"] = ""
os.environ["TOKEN_ENCRYPTION_KEY"] = ""
os.environ["REDIS_URL"] = ""

import pytest
from fastapi.testclient import TestClient

from app.core.database import Base, SessionLocal, engine
from app.main import app


@pytest.fixture()
def db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client(db):
    with TestClient(app) as test_client:
        yield test_client


class Api:
    def __init__(self, client: TestClient):
        self.client = client
        self.token = None

    def request(self, method: str, path: str, **kwargs):
        headers = dict(kwargs.pop("headers", {}) or {})
        headers["X-Workmate-Request"] = "1"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return self.client.request(method, path, headers=headers, **kwargs)

    def register(self, email: str, organisation: str = "Northwind"):
        response = self.request(
            "POST",
            "/api/auth/register",
            json={"full_name": "Test User", "email": email, "password": "Workmate-19", "organisation_name": organisation},
        )
        assert response.status_code == 200, response.text
        self.token = response.json()["access_token"]
        return response.json()


@pytest.fixture()
def api(client):
    return Api(client)

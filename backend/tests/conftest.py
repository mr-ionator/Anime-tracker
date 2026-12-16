import os
import tempfile

_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_db.name}"
os.environ["EMBEDDED_WORKER"] = "false"
os.environ["ENCRYPTION_KEY"] = ""
# Override anything in a developer's .env so tests never use real credentials.
os.environ["ANILIST_CLIENT_ID"] = "test-anilist-id"
os.environ["ANILIST_CLIENT_SECRET"] = "test-anilist-secret"
os.environ["MAL_CLIENT_ID"] = "test-mal-id"
os.environ["MAL_CLIENT_SECRET"] = "test-mal-secret"
os.environ["GOOGLE_CLIENT_ID"] = "test-google-id"
for _p in ("TRAKT", "SIMKL"):
    os.environ[f"{_p}_CLIENT_ID"] = f"test-{_p.lower()}-id"
    os.environ[f"{_p}_CLIENT_SECRET"] = f"test-{_p.lower()}-secret"
os.environ["GOOGLE_CLIENT_SECRET"] = "test-google-secret"
os.environ["SMTP_HOST"] = ""
os.environ["CLIENT_IP_HEADER"] = ""
os.environ["FRONTEND_URL"] = "http://app.test"
os.environ["API_URL"] = "http://test"

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.api import ratelimit  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Anime  # noqa: E402


@pytest.fixture(autouse=True)
async def fresh_db():
    ratelimit.reset()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield


@pytest.fixture
async def session():
    async with SessionLocal() as s:
        yield s


def make_anime(id_: int, title: str, episodes: int | None = 12, genres=None, **kw) -> Anime:
    return Anime(
        id=id_,
        mal_id=kw.pop("mal_id", id_ + 100000),
        title_english=title,
        title_romaji=title,
        episodes=episodes,
        episode_duration=kw.pop("episode_duration", 24),
        format=kw.pop("format", "TV"),
        airing_status=kw.pop("airing_status", "FINISHED"),
        genres=genres or ["Action"],
        tags=kw.pop("tags", []),
        studios=kw.pop("studios", ["Studio A"]),
        average_score=kw.pop("average_score", 75),
        popularity=kw.pop("popularity", 10000),
        **kw,
    )


@pytest.fixture
async def seeded(session):
    session.add_all([
        make_anime(1, "Alpha", 12, ["Action", "Fantasy"]),
        make_anime(2, "Bravo", 24, ["Comedy"]),
        make_anime(3, "Charlie", None, ["Drama"], airing_status="RELEASING"),
    ])
    await session.commit()


async def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def client():
    async with await _client() as c:
        yield c


async def signup(c: httpx.AsyncClient, email: str = "a@example.com") -> dict:
    r = await c.post("/api/auth/signup", json={"email": email, "password": "password123"})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
async def authed(client):
    await signup(client)
    return client


@pytest.fixture
def new_client():
    return _client

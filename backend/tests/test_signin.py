import hashlib
import re
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.api.routes import integrations, signin
from app.main import app
from app.models import AuthToken, Identity, Integration, User, UserList, UserSession

PASSWORD = "correct-horse-battery"


def new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def client():
    async with new_client() as c:
        yield c


@pytest.fixture
def outbox(monkeypatch):
    sent: list[tuple[str, str]] = []

    async def fake_send(to, subject, text):
        sent.append((to, text))

    monkeypatch.setattr(signin.email, "send", fake_send)
    monkeypatch.setattr(signin, "run_in_background", lambda name, fn, *a: sent.append(("job", (fn, a))))
    return sent


@pytest.fixture
def no_import(monkeypatch):
    started: list = []
    monkeypatch.setattr(integrations, "run_in_background", lambda name, *a: started.append(name))
    return started


async def signup(client, address="a@example.com"):
    r = await client.post("/api/auth/signup", json={"email": address, "password": PASSWORD})
    assert r.status_code == 201, r.text
    return r.json()


async def start(client, provider, **params) -> str:
    r = await client.get(f"/api/auth/oauth/{provider}/start", params=params)
    assert r.status_code == 307, r.text
    return parse_qs(urlparse(r.headers["location"]).query)["state"][0]


def mock_google(mock, sub="g-1", address="a@example.com", verified=True):
    mock.post(signin.GOOGLE_TOKEN).respond(json={"access_token": "at"})
    mock.get(signin.GOOGLE_USERINFO).respond(json={"sub": sub, "email": address, "email_verified": verified, "name": "Gee"})


async def google(client, state):
    return await client.get("/api/auth/google/callback", params={"code": "c", "state": state})


async def count(session, model) -> int:
    return await session.scalar(select(func.count()).select_from(model))


async def test_password_reset_flow(client, session, outbox):
    await signup(client)
    async with new_client() as other:
        assert (await other.post("/api/auth/forgot", json={"email": "a@example.com"})).status_code == 202
        fn, args = outbox[-1][1]
        await fn(None, *args)
        token = re.search(r"token=([\w-]+)", outbox[-1][1]).group(1)
        r = await other.post("/api/auth/reset", json={"token": token, "password": "a-brand-new-password"})
        assert r.status_code == 200, r.text
        assert (await other.get("/api/auth/me")).status_code == 200
        # one use only
        assert (await other.post("/api/auth/reset", json={"token": token, "password": "another-password"})).status_code == 400
    assert (await client.get("/api/auth/me")).status_code == 401  # old sessions are signed out
    bad = await client.post("/api/auth/login", json={"email": "a@example.com", "password": PASSWORD})
    assert bad.status_code == 401
    good = await client.post("/api/auth/login", json={"email": "a@example.com", "password": "a-brand-new-password"})
    assert good.status_code == 200


async def test_forgot_does_not_reveal_accounts(client, outbox):
    r = await client.post("/api/auth/forgot", json={"email": "nobody@example.com"})
    assert r.status_code == 202 and r.json() == {"ok": True}
    assert outbox == []


@respx.mock
async def test_google_creates_an_account(client, session):
    mock_google(respx.mock, address="new@example.com")
    r = await google(client, await start(client, "google"))
    assert r.headers["location"] == "http://app.test/integrations?welcome=1"
    me = (await client.get("/api/auth/me")).json()
    assert me["email"] == "new@example.com" and me["has_password"] is False
    assert await count(session, UserList) == 3
    # signing in again finds the same account
    r = await google(client, await start(client, "google"))
    assert r.headers["location"] == "http://app.test/"
    assert await count(session, User) == 1


@respx.mock
async def test_google_does_not_take_over_an_unverified_account(client, session):
    await signup(client)
    async with new_client() as other:
        mock_google(respx.mock)
        r = await google(other, await start(other, "google"))
        assert "/login?error=" in r.headers["location"]
        assert (await other.get("/api/auth/me")).status_code == 401
    assert await count(session, Identity) == 0


@respx.mock
async def test_callback_must_come_from_the_same_browser(client):
    mock_google(respx.mock)
    state = await start(client, "google")
    async with new_client() as other:
        r = await google(other, state)
        assert "/login?error=" in r.headers["location"]


@respx.mock
async def test_android_app_sign_in(client, session):
    verifier = "v" * 43
    challenge = hashlib.sha256(verifier.encode()).hexdigest()
    mock_google(respx.mock, address="droid@example.com")
    r = await google(client, await start(client, "google", app_challenge=challenge))  # system browser
    ticket = re.search(r"ticket=([\w-]+)", r.text).group(1)
    assert "io.github.mrionator.animetracker://auth" in r.text
    assert await count(session, UserSession) == 0
    async with new_client() as webview:
        wrong = await webview.get("/api/auth/app-login", params={"ticket": ticket, "verifier": "x" * 43})
        assert "/login?error=" in wrong.headers["location"]
        ok = await webview.get("/api/auth/app-login", params={"ticket": ticket, "verifier": verifier})
        assert ok.headers["location"] == "/integrations?welcome=1"
        assert (await webview.get("/api/auth/me")).json()["email"] == "droid@example.com"
    assert await count(session, AuthToken) == 0


@respx.mock
async def test_sign_up_with_anilist_imports_the_list(client, session, no_import):
    respx.post(integrations.ANILIST_TOKEN).respond(json={"access_token": "tok", "expires_in": 3600})
    respx.post("https://graphql.anilist.co").respond(json={"data": {"Viewer": {"id": 77, "name": "Frieren"}}})
    state = await start(client, "anilist")
    r = await client.get("/api/integrations/anilist/callback", params={"code": "c", "state": state})
    assert r.headers["location"] == "http://app.test/integrations?welcome=1"
    me = (await client.get("/api/auth/me")).json()
    assert me["email"] is None and me["display_name"] == "Frieren"
    assert no_import == ["import-anilist"]
    integ = await session.scalar(select(Integration))
    assert integ.external_user_id == "77" and integ.last_sync_at is None
    # disconnecting sync keeps the only way of signing in
    assert (await client.delete("/api/integrations/anilist")).status_code == 204
    assert await count(session, Identity) == 1
    # a second sign-in is the same account and does not import again
    state = await start(client, "anilist")
    r = await client.get("/api/integrations/anilist/callback", params={"code": "c", "state": state})
    assert r.headers["location"] == "http://app.test/"
    assert await count(session, User) == 1 and no_import == ["import-anilist"]


async def test_delete_account_removes_everything(client, session, seeded):
    await signup(client)
    lists = (await client.get("/api/lists")).json()
    await client.post("/api/library", json={"anime_id": 1, "status": "watching", "list_ids": [lists[0]["id"]]})
    assert (await client.post("/api/auth/delete-account", json={"confirm": "nope"})).status_code == 422
    assert (await client.post("/api/auth/delete-account", json={"confirm": "DELETE"})).status_code == 204
    assert (await client.get("/api/auth/me")).status_code == 401
    for table in (User, UserList, UserSession):
        assert await count(session, table) == 0


@respx.mock
async def test_stremio_sign_in_by_link(client, session, monkeypatch):
    monkeypatch.setattr(integrations, "run_in_background", lambda *a: None)
    await signup(client)
    respx.get("https://link.stremio.com/api/v2/create").respond(
        json={"result": {"success": True, "code": "AB12", "link": "https://link.stremio.com/AB12"}})
    read = respx.get("https://link.stremio.com/api/v2/read")
    read.respond(json={"error": {"code": 101, "message": "Invalid or expired token"}})
    assert (await client.post("/api/integrations/stremio/link")).json()["code"] == "AB12"
    check = lambda: client.post("/api/integrations/stremio/link/check", json={"code": "AB12"})  # noqa: E731
    assert (await check()).json() == {"connected": False}
    async with new_client() as other:  # someone else's code is useless
        await signup(other, "b@example.com")
        assert (await other.post("/api/integrations/stremio/link/check", json={"code": "AB12"})).status_code == 400
    read.respond(json={"result": {"success": True, "authKey": "stremio-key"}})
    respx.post("https://api.strem.io/api/getUser").respond(json={"result": {"_id": "s1", "email": "s@example.com"}})
    assert (await check()).json() == {"connected": True, "username": "s@example.com"}
    assert (await check()).status_code == 400  # used up


async def test_login_is_rate_limited(client):
    for _ in range(10):
        await client.post("/api/auth/login", json={"email": "a@example.com", "password": "wrong"})
    r = await client.post("/api/auth/login", json={"email": "a@example.com", "password": "wrong"})
    assert r.status_code == 429

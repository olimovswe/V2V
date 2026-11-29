import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_register_login_and_current_user(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "  PERSON@example.com ", "password": "a-strong-password"},
    )
    assert response.status_code == 201
    assert response.json()["user"]["email"] == "person@example.com"
    assert response.json()["user"]["role"] == "user"
    assert "v2v_access" in client.cookies
    assert "v2v_csrf" in client.cookies

    me = await client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "person@example.com"

    await client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": client.cookies.get("v2v_csrf", "")},
    )
    login = await client.post(
        "/api/v1/auth/login",
        json={"email": "person@example.com", "password": "a-strong-password"},
    )
    assert login.status_code == 200


@pytest.mark.asyncio
async def test_admin_deep_link_serves_frontend(client: AsyncClient) -> None:
    response = await client.get("/admin")
    assert response.status_code == 200
    assert 'id="adminPanel"' in response.text


@pytest.mark.asyncio
async def test_registration_rejects_short_password_and_duplicate_email(client: AsyncClient) -> None:
    short_password = await client.post(
        "/api/v1/auth/register",
        json={"email": "person@example.com", "password": "short"},
    )
    assert short_password.status_code == 422

    payload = {"email": "person@example.com", "password": "a-strong-password"}
    assert (await client.post("/api/v1/auth/register", json=payload)).status_code == 201
    duplicate = await client.post("/api/v1/auth/register", json=payload)
    assert duplicate.status_code == 409


@pytest.mark.asyncio
async def test_unauthenticated_user_cannot_access_jobs_or_admin(client: AsyncClient) -> None:
    jobs = await client.get("/api/v1/dub/jobs")
    admin = await client.get("/api/v1/admin/overview")
    assert jobs.status_code == 401
    assert admin.status_code == 401

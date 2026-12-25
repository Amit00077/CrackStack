"""Regression tests for the critical QA findings (auth, ownership, onboarding)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient

API = "/api/v1"


async def _register(client: AsyncClient, email: str) -> dict:
    resp = await client.post(f"{API}/auth/register", json={"email": email, "password": "strongpassword123"})
    assert resp.status_code == 201
    return resp.json()


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _onboard(client: AsyncClient, token: str, goal: str = "Learn Rust") -> None:
    resp = await client.post(
        f"{API}/onboarding/complete",
        json={
            "goal": goal,
            "skill_level": "beginner",
            "daily_study_hours": 2,
            "target_date": (date.today() + timedelta(days=60)).isoformat(),
        },
        headers=_h(token),
    )
    assert resp.status_code == 200, resp.text


# ---------------------------------------------------------------- tokens

@pytest.mark.asyncio
async def test_refresh_token_cannot_be_used_as_access_token(client: AsyncClient):
    tokens = await _register(client, "a@example.com")
    resp = await client.get(f"{API}/users/me", headers=_h(tokens["refresh_token"]))
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_refresh_token_is_single_use(client: AsyncClient):
    tokens = await _register(client, "a@example.com")
    first = await client.post(f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert first.status_code == 200
    reused = await client.post(f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert reused.status_code == 401
    # The rotated token still works.
    rotated = await client.post(f"{API}/auth/refresh", json={"refresh_token": first.json()["refresh_token"]})
    assert rotated.status_code == 200


@pytest.mark.asyncio
async def test_logout_revokes_access_and_refresh_tokens(client: AsyncClient):
    tokens = await _register(client, "a@example.com")
    resp = await client.post(
        f"{API}/auth/logout", json={"refresh_token": tokens["refresh_token"]}, headers=_h(tokens["access_token"])
    )
    assert resp.status_code == 200
    assert (await client.get(f"{API}/users/me", headers=_h(tokens["access_token"]))).status_code == 401
    refresh = await client.post(f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refresh.status_code == 401


@pytest.mark.asyncio
async def test_logout_cannot_revoke_another_users_refresh_token(client: AsyncClient):
    a = await _register(client, "a@example.com")
    b = await _register(client, "b@example.com")
    await client.post(f"{API}/auth/logout", json={"refresh_token": b["refresh_token"]}, headers=_h(a["access_token"]))
    resp = await client.post(f"{API}/auth/refresh", json={"refresh_token": b["refresh_token"]})
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_deleted_account_sessions_are_revoked(client: AsyncClient):
    tokens = await _register(client, "a@example.com")
    assert (await client.delete(f"{API}/users/me", headers=_h(tokens["access_token"]))).status_code == 200
    assert (await client.get(f"{API}/users/me", headers=_h(tokens["access_token"]))).status_code == 401
    refresh = await client.post(f"{API}/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert refresh.status_code == 401


# ------------------------------------------------------------ ownership

@pytest.mark.asyncio
async def test_cannot_update_or_delete_another_users_roadmap_task(client: AsyncClient):
    a = await _register(client, "a@example.com")
    b = await _register(client, "b@example.com")
    await _onboard(client, b["access_token"])
    roadmap_b = (await client.get(f"{API}/roadmap", headers=_h(b["access_token"]))).json()
    task_b = roadmap_b["weeks"][0]["tasks"][0]

    resp = await client.put(
        f"{API}/roadmap/tasks/{task_b['id']}", json={"task_text": "HACKED"}, headers=_h(a["access_token"])
    )
    assert resp.status_code == 404
    resp = await client.delete(f"{API}/roadmap/tasks/{task_b['id']}", headers=_h(a["access_token"]))
    assert resp.status_code == 404

    roadmap_b = (await client.get(f"{API}/roadmap", headers=_h(b["access_token"]))).json()
    texts = [t["task_text"] for w in roadmap_b["weeks"] for t in w["tasks"]]
    assert "HACKED" not in texts and task_b["task_text"] in texts

    # The owner can still edit their own task.
    resp = await client.put(
        f"{API}/roadmap/tasks/{task_b['id']}", json={"task_text": "mine"}, headers=_h(b["access_token"])
    )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_reorder_rejects_weeks_of_another_user(client: AsyncClient):
    a = await _register(client, "a@example.com")
    b = await _register(client, "b@example.com")
    await _onboard(client, a["access_token"])
    await _onboard(client, b["access_token"])
    week_a = (await client.get(f"{API}/roadmap", headers=_h(a["access_token"]))).json()["weeks"][0]
    week_b = (await client.get(f"{API}/roadmap", headers=_h(b["access_token"]))).json()["weeks"][0]

    resp = await client.patch(
        f"{API}/roadmap/weeks/reorder",
        json={"items": [{"id": week_a["id"], "sort_order": 1}, {"id": week_b["id"], "sort_order": 999}]},
        headers=_h(a["access_token"]),
    )
    assert resp.status_code == 404
    weeks_b = (await client.get(f"{API}/roadmap", headers=_h(b["access_token"]))).json()["weeks"]
    assert next(w for w in weeks_b if w["id"] == week_b["id"])["sort_order"] == week_b["sort_order"]


# ----------------------------------------------------------- onboarding

@pytest.mark.asyncio
async def test_reonboarding_keeps_a_single_active_roadmap(client: AsyncClient):
    a = await _register(client, "a@example.com")
    await _onboard(client, a["access_token"], goal="Learn Rust")
    await _onboard(client, a["access_token"], goal="Learn Go")

    resp = await client.get(f"{API}/roadmap", headers=_h(a["access_token"]))
    assert resp.status_code == 200
    assert "Learn Go" in resp.json()["title"]
    assert (await client.get(f"{API}/tasks/today", headers=_h(a["access_token"]))).status_code == 200
    assert (await client.delete(f"{API}/roadmap", headers=_h(a["access_token"]))).status_code == 204

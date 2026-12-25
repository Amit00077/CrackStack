"""Regression tests for the high-priority QA findings."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models.notification import Notification
from app.models.user import User
from app.utils.timezone import local_today, set_request_timezone
from app.tests.conftest import _test_session_factory

API = "/api/v1"


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _register(client: AsyncClient, email: str = "u@example.com", password: str = "strongpassword123") -> dict:
    resp = await client.post(f"{API}/auth/register", json={"email": email, "password": password})
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _onboard(client: AsyncClient, token: str, days: int = 60, goal: str = "Learn Rust"):
    return await client.post(
        f"{API}/onboarding/complete",
        json={
            "goal": goal,
            "skill_level": "beginner",
            "daily_study_hours": 2,
            "target_date": (local_today() + timedelta(days=days)).isoformat(),
        },
        headers=_h(token),
    )


@pytest.fixture
def sent_emails(monkeypatch):
    sent: list[dict] = []

    async def fake_send(to, subject, body):
        sent.append({"to": to, "subject": subject, "body": body})
        return True

    monkeypatch.setattr("app.services.auth.send_email", fake_send)
    return sent


# ------------------------------------------------------------ onboarding / plan

@pytest.mark.asyncio
async def test_onboarding_rejects_past_target_date(client: AsyncClient):
    t = await _register(client)
    resp = await _onboard(client, t["access_token"], days=-10)
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_onboarding_keeps_target_date_and_starts_week_one_today(client: AsyncClient):
    t = await _register(client)
    resp = await _onboard(client, t["access_token"], days=45)
    assert resp.status_code == 200
    assert resp.json()["ai_generated"] is False  # no provider in tests -> template, and we say so

    goal = (await client.get(f"{API}/goals/active", headers=_h(t["access_token"]))).json()
    assert goal["target_date"] == (local_today() + timedelta(days=45)).isoformat()

    roadmap = (await client.get(f"{API}/roadmap", headers=_h(t["access_token"]))).json()
    assert roadmap["weeks_count"] == 7  # ceil(45 / 7)
    week1 = min(roadmap["weeks"], key=lambda w: w["week_number"])
    assert week1["start_date"] == local_today().isoformat()
    assert week1["status"] == "active"
    assert all(t_["assigned_date"] >= week1["start_date"] for t_ in week1["tasks"])
    # spread across the week, not crammed into the first days
    assert len({t_["assigned_date"] for t_ in week1["tasks"]}) == len(week1["tasks"])


@pytest.mark.asyncio
async def test_today_has_roadmap_task_on_day_one_and_ids_are_stable(client: AsyncClient):
    t = await _register(client)
    await _onboard(client, t["access_token"])
    first = (await client.get(f"{API}/tasks/today", headers=_h(t["access_token"]))).json()
    assert any(x["source"] == "roadmap" for x in first["tasks"])
    second = (await client.get(f"{API}/tasks/today", headers=_h(t["access_token"]))).json()
    assert {x["id"] for x in first["tasks"]} == {x["id"] for x in second["tasks"]}
    # ticking a task (including the filler) works after a reload
    for task in second["tasks"]:
        resp = await client.patch(f"{API}/tasks/{task['id']}/toggle", headers=_h(t["access_token"]))
        assert resp.status_code == 200


@pytest.mark.asyncio
async def test_regenerate_roadmap_from_settings(client: AsyncClient):
    t = await _register(client)
    await _onboard(client, t["access_token"])
    before = (await client.get(f"{API}/tasks/today", headers=_h(t["access_token"]))).json()
    resp = await client.post(f"{API}/goals/regenerate-roadmap", headers=_h(t["access_token"]))
    assert resp.status_code == 200
    assert resp.json()["ai_generated"] is False
    assert (await client.get(f"{API}/roadmap", headers=_h(t["access_token"]))).status_code == 200
    after = (await client.get(f"{API}/tasks/today", headers=_h(t["access_token"]))).json()
    # old plan's open tasks were removed, not mixed with the new plan's
    assert not ({x["id"] for x in before["tasks"]} & {x["id"] for x in after["tasks"]})
    assert after["total_count"] == before["total_count"]


@pytest.mark.asyncio
async def test_regenerate_roadmap_without_goal_is_404(client: AsyncClient):
    t = await _register(client)
    resp = await client.post(f"{API}/goals/regenerate-roadmap", headers=_h(t["access_token"]))
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_create_task_without_category_uses_defaults(client: AsyncClient):
    t = await _register(client)
    resp = await client.post(
        f"{API}/tasks", json={"task_text": "Custom", "assigned_date": local_today().isoformat()},
        headers=_h(t["access_token"]),
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["category"] == "study" and resp.json()["time_estimate"] == 60
    bad = await client.post(
        f"{API}/tasks", json={"task_text": "", "time_estimate": -5, "assigned_date": local_today().isoformat()},
        headers=_h(t["access_token"]),
    )
    assert bad.status_code == 422


# ------------------------------------------------------------ timezone / prefs

@pytest.mark.asyncio
async def test_profile_timezone_is_persisted_and_validated(client: AsyncClient):
    t = await _register(client)
    resp = await client.patch(f"{API}/users/me", json={"timezone": "Asia/Kolkata"}, headers=_h(t["access_token"]))
    assert resp.status_code == 200
    me = (await client.get(f"{API}/users/me", headers=_h(t["access_token"]))).json()
    assert me["timezone"] == "Asia/Kolkata"
    bad = await client.patch(f"{API}/users/me", json={"timezone": "Mars/Base"}, headers=_h(t["access_token"]))
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_notification_preferences_are_persisted(client: AsyncClient):
    t = await _register(client)
    resp = await client.put(
        f"{API}/users/me/preferences",
        json={"weekly_report_enabled": False, "daily_reminder": False, "reminder_time": "18:30"},
        headers=_h(t["access_token"]),
    )
    assert resp.status_code == 200
    prefs = (await client.get(f"{API}/users/me/preferences", headers=_h(t["access_token"]))).json()
    assert prefs["weekly_report_enabled"] is False
    assert prefs["daily_reminder"] is False
    assert prefs["reminder_time"] == "18:30"


def test_local_today_follows_request_timezone():
    try:
        set_request_timezone("Pacific/Kiritimati")  # UTC+14
        assert local_today() == datetime.now(ZoneInfo("Pacific/Kiritimati")).date()
        set_request_timezone("Not/AZone")
        assert local_today() == datetime.now(timezone.utc).date()
    finally:
        set_request_timezone(None)


# ------------------------------------------------------------ password reset / verification

@pytest.mark.asyncio
async def test_forgot_and_reset_password_flow(client: AsyncClient, sent_emails):
    t = await _register(client, "reset@example.com")
    assert (await client.post(f"{API}/auth/forgot-password", json={"email": "reset@example.com"})).status_code == 200
    reset_mail = [m for m in sent_emails if "Reset" in m["subject"]][-1]
    token = re.search(r"token=([\w\-]+)", reset_mail["body"]).group(1)

    resp = await client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": "brandnewpass123"})
    assert resp.status_code == 200, resp.text
    login = await client.post(f"{API}/auth/login", json={"email": "reset@example.com", "password": "brandnewpass123"})
    assert login.status_code == 200
    # existing sessions end after a reset
    assert (await client.post(f"{API}/auth/refresh", json={"refresh_token": t["refresh_token"]})).status_code == 401
    # token is single use
    again = await client.post(f"{API}/auth/reset-password", json={"token": token, "new_password": "anotherpass123"})
    assert again.status_code == 400


@pytest.mark.asyncio
async def test_email_verification_flow(client: AsyncClient, sent_emails):
    t = await _register(client, "verify@example.com")
    assert (await client.post(f"{API}/auth/resend-verification", json={"email": "verify@example.com"})).status_code == 200
    assert (await client.post(f"{API}/auth/resend-verification", json={"email": "nobody@example.com"})).status_code == 200
    token = re.search(r"token=([\w\-]+)", sent_emails[-1]["body"]).group(1)
    assert (await client.post(f"{API}/auth/verify-email", json={"token": token})).status_code == 200
    me = (await client.get(f"{API}/users/me", headers=_h(t["access_token"]))).json()
    assert me["is_verified"] is True


# ------------------------------------------------------------ chat

@pytest.mark.asyncio
async def test_chat_sends_history_and_hides_provider_errors(client: AsyncClient, monkeypatch):
    from app.services import chat as chat_module

    seen: list[list[dict]] = []

    async def fake_stream(messages, db):
        seen.append(messages)
        yield f"reply {len(seen)}"

    monkeypatch.setattr(chat_module, "stream_response", fake_stream)
    t = await _register(client)
    r1 = await client.post(f"{API}/chat/message", json={"message": "My name is Zed"}, headers=_h(t["access_token"]))
    sid = re.search(r'"session_id": "([^"]+)"', r1.text).group(1)
    await client.post(f"{API}/chat/message", json={"message": "What is my name?", "session_id": sid},
                      headers=_h(t["access_token"]))
    second_call = [m["content"] for m in seen[1]]
    assert "My name is Zed" in second_call and "reply 1" in second_call

    async def failing_stream(messages, db):
        raise chat_module.AIUnavailableError()
        yield  # pragma: no cover

    monkeypatch.setattr(chat_module, "stream_response", failing_stream)
    r3 = await client.post(f"{API}/chat/message", json={"message": "hi", "session_id": sid}, headers=_h(t["access_token"]))
    assert "unavailable" in r3.text and "Invalid API Key" not in r3.text
    session = (await client.get(f"{API}/chat/sessions/{sid}", headers=_h(t["access_token"]))).json()
    assert chat_module.AI_UNAVAILABLE_MESSAGE not in [m["content"] for m in session["messages"]]


@pytest.mark.asyncio
async def test_chat_into_foreign_session_is_404(client: AsyncClient):
    a = await _register(client, "a@example.com")
    b = await _register(client, "b@example.com")
    sid_resp = await client.post(f"{API}/chat/message", json={"message": "x"}, headers=_h(a["access_token"]))
    sid = re.search(r'"session_id": "([^"]+)"', sid_resp.text).group(1)
    resp = await client.post(f"{API}/chat/message", json={"message": "hi", "session_id": sid}, headers=_h(b["access_token"]))
    assert resp.status_code == 404


# ------------------------------------------------------------ admin / scheduler / reports

@pytest.mark.asyncio
async def test_admin_audit_logs_record_provider_changes(client: AsyncClient, db_session):
    t = await _register(client, "admin@example.com")
    user = (await db_session.execute(select(User).where(User.email == "admin@example.com"))).scalar_one()
    user.is_superuser = True
    await db_session.commit()

    created = await client.post(
        f"{API}/admin/providers",
        json={"name": "test", "display_name": "Test", "api_key": "sk-secret-123456", "models": ["m1"], "active_model": "m1"},
        headers=_h(t["access_token"]),
    )
    assert created.status_code == 201, created.text
    logs = await client.get(f"{API}/admin/audit-logs", headers=_h(t["access_token"]))
    assert logs.status_code == 200, logs.text
    body = logs.json()
    assert body["total"] == 1 and body["items"][0]["action"] == "provider.create"
    assert "sk-secret" not in logs.text


@pytest.mark.asyncio
async def test_scheduler_jobs_run(client: AsyncClient, monkeypatch, db_session):
    from app.tasks import scheduler

    monkeypatch.setattr(scheduler, "async_session_factory", _test_session_factory)
    t = await _register(client)
    await _onboard(client, t["access_token"])
    # reminder hour = now (UTC) so the hourly job fires for this user
    hour = datetime.now(timezone.utc).strftime("%H:00")
    await client.put(f"{API}/users/me/preferences", json={"timezone": "UTC", "reminder_time": hour},
                     headers=_h(t["access_token"]))

    await scheduler.daily_task_sync_job()  # used to crash with NameError: Roadmap
    await scheduler.notification_job()
    await scheduler.notification_job()  # second run must not duplicate

    notes = (await client.get(f"{API}/notifications", headers=_h(t["access_token"]))).json()
    reminders = [n for n in notes if n["type"] == "daily_reminder"]
    assert len(reminders) == 1
    count = (await client.get(f"{API}/notifications/unread-count", headers=_h(t["access_token"]))).json()
    assert count["count"] >= 1


@pytest.mark.asyncio
async def test_report_marks_template_reports_as_not_ai(client: AsyncClient):
    t = await _register(client)
    await client.post(f"{API}/reports/generate", headers=_h(t["access_token"]))
    report = (await client.get(f"{API}/reports/latest", headers=_h(t["access_token"]))).json()
    assert report["ai_generated"] is False

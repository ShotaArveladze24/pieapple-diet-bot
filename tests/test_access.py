"""The bot answers the .env IDs plus the people Pineapple Hub allows (access_control.py)."""

import asyncio

import httpx
import pytest

import access_control
import config


@pytest.fixture
def hub(monkeypatch):
    """A fake hub; `state` decides what it answers."""
    state = {"ids": [555], "status": 200, "seen": []}

    def handler(request: httpx.Request) -> httpx.Response:
        state["seen"].append((str(request.url), request.headers.get("x-hub-secret")))
        if state["status"] != 200:
            return httpx.Response(state["status"])
        return httpx.Response(200, json={"app": "diet", "telegram_ids": state["ids"]})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(access_control.httpx, "AsyncClient",
                        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(config, "ALLOWED_TELEGRAM_IDS", {42})
    monkeypatch.setattr(config, "HUB_SECRET", "diet-key")
    monkeypatch.setattr(config, "HUB_URL", "http://127.0.0.1:8100")
    monkeypatch.setattr(access_control, "_hub_ids", set())
    return state


def refresh():
    asyncio.run(access_control.refresh_from_hub())


def test_env_ids_and_hub_people_are_allowed(hub):
    assert access_control.is_allowed(42) and not access_control.is_allowed(555)
    refresh()
    assert hub["seen"] == [("http://127.0.0.1:8100/hub/api/apps/diet/telegram-ids", "diet-key")]
    assert access_control.is_allowed(555) and access_control.is_allowed(42)
    assert not access_control.is_allowed(777) and not access_control.is_allowed(None)


def test_removed_in_the_hub_means_removed_from_the_bot(hub):
    refresh()
    hub["ids"] = []
    refresh()
    assert not access_control.is_allowed(555)


def test_hub_down_keeps_the_last_list(hub):
    refresh()
    hub["status"] = 503
    refresh()
    assert access_control.is_allowed(555)


def test_without_the_hub_only_env_ids(hub, monkeypatch):
    monkeypatch.setattr(config, "HUB_SECRET", "")
    refresh()
    assert hub["seen"] == [] and not access_control.is_allowed(555) and access_control.is_allowed(42)


def test_nobody_configured_lets_start_show_the_id(monkeypatch):
    monkeypatch.setattr(config, "ALLOWED_TELEGRAM_IDS", set())
    monkeypatch.setattr(config, "HUB_SECRET", "")
    assert access_control.is_allowed(123)


def test_filter_and_callback_guard(hub):
    refresh()

    class User:
        def __init__(self, uid):
            self.id = uid

    class FakeUpdate:
        def __init__(self, uid):
            self.effective_user = User(uid)
            self.callback_query = None

    assert access_control.allowed_filter.filter(FakeUpdate(555))
    assert not access_control.allowed_filter.filter(FakeUpdate(777))

    calls = []

    @access_control.owner_only
    async def handler(update, context):
        calls.append(update.effective_user.id)

    asyncio.run(handler(FakeUpdate(777), None))
    asyncio.run(handler(FakeUpdate(555), None))
    assert calls == [555]

"""Temporary network errors are not reported one by one; real errors always are."""
import httpx
from telegram.error import BadRequest, NetworkError, TimedOut

import error_notify
from error_notify import TransientTracker


def test_network_errors_are_transient():
    # python-telegram-bot wraps httpx.ReadError as NetworkError("httpx.ReadError: ...")
    assert error_notify.is_transient(NetworkError(f"httpx.ReadError: {httpx.ReadError('')}"))
    assert error_notify.is_transient(TimedOut())
    assert not error_notify.is_transient(BadRequest("Message is not modified"))
    assert not error_notify.is_transient(ValueError("bug"))
    assert not error_notify.is_transient(None)


def test_occasional_drops_stay_quiet():
    t = TransientTracker(threshold=5, window=900, quiet=3600)
    # one drop every 20 minutes, all day: never more than one in the 15-minute window
    assert not any(t.should_notify(now=i * 1200) for i in range(72))


def test_repeated_drops_notify_once_per_quiet_period():
    t = TransientTracker(threshold=5, window=900, quiet=3600)
    results = [t.should_notify(now=i * 60) for i in range(30)]  # one a minute for 30 minutes
    assert results.count(True) == 1 and results.index(True) == 4
    later = [t.should_notify(now=3600 + 300 + i * 60) for i in range(5)]  # still failing an hour later
    assert later.count(True) == 1

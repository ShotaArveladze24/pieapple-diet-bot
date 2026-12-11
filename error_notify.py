"""Which bot errors are worth a Telegram message to the owner.

The bot polls Telegram over a long-lived HTTP connection. When Wi-Fi blips, the router drops an idle connection or
Telegram resets it, python-telegram-bot raises NetworkError/TimedOut (httpx.ReadError, ConnectError, ...) and retries
by itself a few seconds later: nothing is lost. Those are only logged. The owner hears about them only when they keep
coming (THRESHOLD within WINDOW seconds), at most once every QUIET seconds. Every other error is still reported.
"""
import time

from telegram.error import BadRequest, NetworkError, TimedOut

THRESHOLD = 5
WINDOW = 15 * 60
QUIET = 60 * 60


def is_transient(error: BaseException | None) -> bool:
    """A temporary network problem talking to Telegram (TimedOut is a NetworkError too). BadRequest is also a
    NetworkError in python-telegram-bot, but it means Telegram refused what the bot sent: a real error."""
    return isinstance(error, (NetworkError, TimedOut)) and not isinstance(error, BadRequest)


class TransientTracker:
    def __init__(self, threshold: int = THRESHOLD, window: float = WINDOW, quiet: float = QUIET):
        self.threshold, self.window, self.quiet = threshold, window, quiet
        self.times: list[float] = []
        self.last_notice = float("-inf")

    def should_notify(self, now: float | None = None) -> bool:
        """Record one transient error; True when the owner should be told the connection is unstable."""
        now = time.monotonic() if now is None else now
        self.times = [t for t in self.times if now - t < self.window] + [now]
        if len(self.times) >= self.threshold and now - self.last_notice >= self.quiet:
            self.last_notice = now
            self.times = []
            return True
        return False

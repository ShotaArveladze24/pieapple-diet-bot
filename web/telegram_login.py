"""Verifies the data the Telegram Login Widget sends back.

Telegram signs the payload with HMAC-SHA256 using SHA256(bot token) as the key, over the
alphabetically sorted "key=value" lines of every field except `hash`. Anything that does
not verify, or is older than `max_age_seconds`, is rejected.
https://core.telegram.org/widgets/login#checking-authorization"""

import hashlib
import hmac
import time

SIGNED_FIELDS = ("id", "first_name", "last_name", "username", "photo_url", "auth_date")


class LoginError(Exception):
    pass


def sign(data: dict[str, str], bot_token: str) -> str:
    check_string = "\n".join(f"{key}={data[key]}" for key in sorted(data) if key != "hash")
    secret = hashlib.sha256(bot_token.encode()).digest()
    return hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()


def verify(data: dict[str, str], bot_token: str, max_age_seconds: int = 86400, now: float | None = None) -> int:
    """Returns the Telegram user id if `data` is genuine and fresh, else raises LoginError."""
    if not bot_token:
        raise LoginError("The server has no bot token configured.")
    received = data.get("hash", "")
    if not received or "id" not in data or "auth_date" not in data:
        raise LoginError("Incomplete Telegram login data.")
    if not hmac.compare_digest(sign(data, bot_token), received):
        raise LoginError("Telegram login could not be verified.")
    try:
        age = (now if now is not None else time.time()) - int(data["auth_date"])
        user_id = int(data["id"])
    except ValueError:
        raise LoginError("Malformed Telegram login data.") from None
    if age > max_age_seconds or age < -300:
        raise LoginError("This Telegram login has expired. Try again.")
    return user_id

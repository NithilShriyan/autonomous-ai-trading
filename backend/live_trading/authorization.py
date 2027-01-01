import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path


log = logging.getLogger(__name__)
AUTHORIZATION_CONFIRMATION = "AUTHORIZE AUTO TRADING"


def authorization_is_active(
    path: Path,
    *,
    now: datetime | None = None,
) -> bool:
    try:
        authorization = json.loads(path.read_text(encoding="utf-8"))
        expires_at = datetime.fromisoformat(authorization["expires_at"])
    except FileNotFoundError:
        return False
    except (OSError, KeyError, TypeError, ValueError):
        log.warning("Auto-trading authorization file is invalid")
        return False

    if expires_at.tzinfo is None or expires_at.utcoffset() is None:
        log.warning("Auto-trading authorization expiry has no timezone")
        return False
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("AUTHORIZATION_CLOCK_MUST_BE_TIMEZONE_AWARE")
    return (
        isinstance(authorization, dict)
        and authorization.get("mode") == "AUTO"
        and expires_at.astimezone(timezone.utc)
        > current_time.astimezone(timezone.utc)
    )


def create_auto_authorization(
    path: Path,
    duration_minutes: int,
    *,
    now: datetime | None = None,
) -> datetime:
    if isinstance(duration_minutes, bool) or not 1 <= duration_minutes <= 120:
        raise ValueError("AUTO_AUTHORIZATION_DURATION_INVALID")
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("AUTHORIZATION_CLOCK_MUST_BE_TIMEZONE_AWARE")
    current_time = current_time.astimezone(timezone.utc)
    expires_at = current_time + timedelta(minutes=duration_minutes)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    payload = {
        "mode": "AUTO",
        "authorized_at": current_time.isoformat(),
        "expires_at": expires_at.isoformat(),
    }
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(payload, stream, separators=(",", ":"), sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    return expires_at

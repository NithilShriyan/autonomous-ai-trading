import base64
import binascii
import hashlib
import hmac
import re
import struct
import time


def generate_totp(secret: str, at_time: float | None = None) -> str:
    normalized = re.sub(r"[\s-]", "", secret).upper()
    if not normalized or not re.fullmatch(r"[A-Z2-7]+=*", normalized):
        raise ValueError("TOTP_SECRET_INVALID")

    try:
        key = base64.b32decode(
            normalized + "=" * (-len(normalized) % 8),
            casefold=True,
        )
    except (ValueError, binascii.Error):
        raise ValueError("TOTP_SECRET_INVALID") from None

    counter = int((time.time() if at_time is None else at_time) // 30)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary_code = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{binary_code % 1_000_000:06d}"

"""Password hashing, signed admin tokens and a tiny rate limiter. Standard library only."""
import base64
import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path

_DATA = Path(os.environ.get("CRUMB_DATA_DIR", Path(__file__).resolve().parent / "data"))
_SECRET_FILE = _DATA / "secret.key"


def _secret() -> bytes:
    _DATA.mkdir(parents=True, exist_ok=True)
    if not _SECRET_FILE.exists():
        _SECRET_FILE.write_bytes(secrets.token_bytes(32))
    return _SECRET_FILE.read_bytes()


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return salt.hex() + "$" + dk.hex()


def verify_password(pw: str, stored: str) -> bool:
    try:
        salt_hex, dk_hex = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt_hex), 200_000)
    except ValueError:
        return False
    return hmac.compare_digest(dk.hex(), dk_hex)


def make_token(user: str, hours: int = 12) -> str:
    payload = f"{user}|{int(time.time() + hours * 3600)}"
    sig = hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{payload}|{sig}".encode()).decode()


def read_token(token: str):
    """Return the username if the token is valid and not expired, else None."""
    try:
        user, exp, sig = base64.urlsafe_b64decode(token.encode()).decode().rsplit("|", 2)
        good = hmac.new(_secret(), f"{user}|{exp}".encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig, good) and int(exp) > time.time():
            return user
    except Exception:
        pass
    return None


class RateLimiter:
    """Allow at most n hits per key in a sliding window of secs seconds (in memory)."""

    def __init__(self, n: int, secs: int):
        self.n, self.secs, self.hits = n, secs, defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.time()
        q = self.hits[key]
        while q and q[0] < now - self.secs:
            q.popleft()
        if len(q) >= self.n:
            return False
        q.append(now)
        return True

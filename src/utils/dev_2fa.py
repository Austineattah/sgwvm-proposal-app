import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote


def current_timestep(period: int = 30, now_epoch: int | None = None) -> int:
    ts = int(time.time()) if now_epoch is None else int(now_epoch)
    return ts // max(1, int(period))


def generate_totp_secret(length_bytes: int = 20) -> str:
    raw = secrets.token_bytes(max(16, int(length_bytes)))
    return base64.b32encode(raw).decode("ascii").rstrip("=")


def _normalize_b32(secret: str) -> bytes:
    cleaned = "".join(ch for ch in str(secret or "").upper() if ch.isalnum())
    if not cleaned:
        raise ValueError("TOTP secret is empty.")
    padded = cleaned + ("=" * ((8 - (len(cleaned) % 8)) % 8))
    return base64.b32decode(padded, casefold=True)


def compute_totp_code(secret: str, timestep: int, digits: int = 6) -> str:
    key = _normalize_b32(secret)
    msg = struct.pack(">Q", int(timestep))
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    mod = 10 ** int(digits)
    return str(code_int % mod).zfill(int(digits))


def verify_totp_code(
    secret: str,
    candidate_code: str,
    last_timestep: int | None = None,
    window: int = 1,
    period: int = 30,
    now_epoch: int | None = None,
) -> tuple[bool, int | None]:
    normalized = "".join(ch for ch in str(candidate_code or "").strip() if ch.isdigit())
    if len(normalized) != 6:
        return False, None
    center = current_timestep(period=period, now_epoch=now_epoch)
    for delta in range(-int(window), int(window) + 1):
        step = center + delta
        if last_timestep is not None and step <= int(last_timestep):
            continue
        expected = compute_totp_code(secret, step, digits=6)
        if hmac.compare_digest(expected, normalized):
            return True, step
    return False, None


def build_totp_uri(username: str, secret: str, issuer: str = "NexusVault Dev Console") -> str:
    label = quote(f"{issuer}:{username.strip()}")
    params = f"secret={quote(secret)}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"
    return f"otpauth://totp/{label}?{params}"


def hash_token_code(raw_code: str) -> str:
    normalized = str(raw_code or "").strip().upper()
    if not normalized:
        raise ValueError("Token code cannot be empty.")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def verify_token_hash(raw_code: str, expected_hash: str) -> bool:
    if not raw_code or not expected_hash:
        return False
    actual = hash_token_code(raw_code)
    return hmac.compare_digest(actual, str(expected_hash).strip().lower())


def generate_recovery_codes(count: int = 8) -> list[str]:
    codes: list[str] = []
    for _ in range(max(1, int(count))):
        part_a = secrets.token_hex(2).upper()
        part_b = secrets.token_hex(2).upper()
        codes.append(f"{part_a}-{part_b}")
    return codes


def generate_challenge_code(digits: int = 6) -> str:
    upper = 10 ** int(digits)
    return str(secrets.randbelow(upper)).zfill(int(digits))

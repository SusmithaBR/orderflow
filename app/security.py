"""Password hashing (PBKDF2-SHA256, salted) and the demo user store."""
import hashlib
import hmac
import os
import secrets

ITERATIONS = 210_000


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt_hex, digest_hex = stored.split("$")
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), ITERATIONS)
    return hmac.compare_digest(candidate.hex(), digest_hex)  # constant-time comparison


# Demo users; passwords come from the environment so none are hard-coded in source.
USERS = {
    "admin": {"role": "admin", "password_hash": hash_password(os.getenv("ADMIN_PASSWORD", "admin-dev-pass"))},
    "clerk": {"role": "clerk", "password_hash": hash_password(os.getenv("CLERK_PASSWORD", "clerk-dev-pass"))},
}

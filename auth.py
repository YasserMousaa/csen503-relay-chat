"""Account helpers: username rules, password hashing and session tokens.

Passwords are never stored. We store a *salted hash* made with PBKDF2:
  * salt  = 16 random bytes, different for every user, so two users with the
            same password get different hashes.
  * PBKDF2 runs SHA-256 many times on purpose, which makes guessing
    passwords from a stolen database slow.
"""

import hashlib
import hmac
import re
import secrets

USERNAME_PATTERN = re.compile(r"^[a-z0-9_]{3,20}$")
PBKDF2_ITERATIONS = 120_000


def normalize_username(raw):
    """Usernames are case-insensitive: 'Alice ' -> 'alice'."""
    return (raw or "").strip().lower()


def username_problem(username):
    """Return a human-readable problem with the username, or None if fine."""
    if not USERNAME_PATTERN.match(username):
        return "Username must be 3-20 characters: letters, numbers or _"
    return None


def password_problem(password):
    if not isinstance(password, str) or len(password) < 4:
        return "Password must be at least 4 characters"
    if len(password) > 200:
        return "Password is too long"
    return None


def hash_password(password, salt_hex=None):
    """Returns (salt_hex, hash_hex)."""
    salt = bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return salt.hex(), digest.hex()


def verify_password(password, salt_hex, expected_hash_hex):
    _, actual = hash_password(password, salt_hex)
    # compare_digest takes the same time whether or not the strings match,
    # so an attacker cannot learn anything from response timing.
    return hmac.compare_digest(actual, expected_hash_hex)


def new_token():
    """A random, unguessable session token."""
    return secrets.token_urlsafe(32)

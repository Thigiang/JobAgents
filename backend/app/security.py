"""Passwords and login tokens.

Passwords: hashed with Argon2id. A hash is one-way: it can check a guess but never reveals the password.
Argon2 is deliberately slow and memory-hungry, so trying millions of guesses against a stolen database
is impractically expensive. Each hash includes a random "salt", so two users with the same password get
different hashes.

Login tokens: after a successful login, the browser gets a long random token in a cookie. The database
keeps only a SHA-256 hash of it (a fast hash is fine here: the token is random, not a guessable word).
"""
import hashlib
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()  # library defaults follow the current recommendation (RFC 9106)

# Checked when an email isn't found, so a wrong email takes as long as a wrong password. Otherwise the
# response time would reveal which emails have accounts.
_DUMMY_HASH = _hasher.hash("not-a-real-password")

MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 128  # long enough for passphrases; limits the work a single request can cause


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """True if the hash used older, weaker settings; it is then replaced at the next successful login."""
    return _hasher.check_needs_rehash(password_hash)


def new_token() -> str:
    return secrets.token_urlsafe(32)  # 256 random bits


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

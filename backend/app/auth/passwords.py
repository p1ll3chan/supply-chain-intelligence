"""
Password hashing with scrypt (Python standard library, no extra dependency).

Parameters follow the OWASP Password Storage Cheat Sheet (N=2^14, r=8, p=5, about 16 MiB).
Hashes are self-describing ("scrypt$N$r$p$salt$hash"), so parameters can be raised later;
`needs_rehash` tells the login flow to upgrade a hash made with older parameters.
"""
import base64
import hashlib
import hmac
import secrets

N, R, P = 2 ** 14, 8, 5
KEY_LEN = 32
_MAXMEM = 64 * 1024 * 1024


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P, dklen=KEY_LEN, maxmem=_MAXMEM)
    return f"scrypt${N}${R}${P}${_b64(salt)}${_b64(key)}"


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        # Spend the same time as a real check, so response time does not reveal unknown accounts.
        hashlib.scrypt(password.encode(), salt=b"\0" * 16, n=N, r=R, p=P, dklen=KEY_LEN, maxmem=_MAXMEM)
        return False
    try:
        scheme, n, r, p, salt, key = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(key)
        actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r),
                                p=int(p), dklen=len(expected), maxmem=_MAXMEM)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def needs_rehash(stored: str) -> bool:
    return not stored.startswith(f"scrypt${N}${R}${P}$")


def password_problems(password: str, min_length: int, email: str = "") -> list[str]:
    """Length-based policy (NIST SP 800-63B): no composition rules, but reject the obvious."""
    problems = []
    if len(password) < min_length:
        problems.append(f"Use at least {min_length} characters.")
    if len(password) > 256:
        problems.append("Use at most 256 characters.")
    local = email.split("@")[0].lower()
    if local and len(local) >= 4 and local in password.lower():
        problems.append("Don't include your email address.")
    if len(set(password)) < 4:
        problems.append("Use more varied characters.")
    return problems

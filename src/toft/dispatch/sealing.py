"""The key that a password gives, and the cipher it is for: what the vault's export and a parcel
with a password share. Each has a file format of its own.

The key is scrypt (`hashlib`) of the password (NFC, UTF-8) and a salt that each file has for itself.
What scrypt is to cost stands in the file, as a later toft may ask for more. So a reader takes r 8,
p 1 and log2 N 14-20 and nothing else, and looks before it derives a key: a crafted header must not
cost gigabytes of memory.

`cryptography` is main's extra: it is imported only as something is sealed or opened, so a runtime
(toft with no extra) imports this module."""

from __future__ import annotations

import hashlib
import unicodedata
from typing import Any

from toft.core.checkout import INSTALL
from toft.core.errors import ErrorCategory, HandlerError

LOG2_N = 17  # scrypt's cost: N = 2**17 (128 MiB with r 8), read at call time
R = 8
P = 1
LOG2_N_ACCEPTED = range(14, 21)  # 2**20 is 1 GiB of memory: the most a header may ask for
KEY_BYTES = 32  # AES-256
TAG_BYTES = 16


def accepted(log2_n: int, r: int, p: int) -> bool:
    """Whether a key may be derived with what a file asks scrypt for."""
    return r == R and p == P and log2_n in LOG2_N_ACCEPTED


def derive(
    password: str, salt: bytes, log2_n: int, r: int, p: int, length: int = KEY_BYTES
) -> bytes:
    n = 1 << log2_n
    # OpenSSL needs 128*r*(N+2) bytes for V and 128*r*p for B; the default allows 32 MiB
    maxmem = 128 * r * (n + p + 2)
    secret = unicodedata.normalize("NFC", password).encode("utf-8")
    return hashlib.scrypt(secret, salt=salt, n=n, r=r, p=p, maxmem=maxmem, dklen=length)


def aesgcm(so: str) -> Any:
    """The AES-GCM class (`cryptography`, main's extra), imported here only. NOT_INSTALLED without
    it, which says what follows: `so` the vault cannot encrypt or decrypt an export."""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "NOT_INSTALLED",
            f"cryptography is not installed, so {so}",
            INSTALL,
        ) from None
    return AESGCM

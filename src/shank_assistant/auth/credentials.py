"""Password credentials (Phase 6): Argon2id hashes only, never plaintext, never logged.

Parameters follow RFC 9106's second recommended option, scaled to this 16 GB CPU-only laptop:
memory 64 MiB, 3 passes, 1 lane (≈0.1-0.2 s per hash; one login at a time costs 64 MiB briefly).
`needs_rehash` upgrades stored hashes transparently if parameters change.

Unknown accounts are verified against a dummy hash so that "no such user" and "wrong password"
take the same time and give the same generic error (no account enumeration).
"""

from __future__ import annotations

import time

import sqlalchemy as sa
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from sqlalchemy import Engine

HASHER = PasswordHasher(time_cost=3, memory_cost=64 * 1024, parallelism=1, hash_len=32)
_DUMMY = HASHER.hash("dummy-password-for-timing-equalisation")

_T = sa.table(
    "auth_credentials",
    sa.column("employee_id"),
    sa.column("password_hash"),
    sa.column("disabled"),
    sa.column("updated_at"),
)


class WeakPassword(ValueError):
    pass


def check_strength(password: str, employee_id: str, min_length: int) -> None:
    if len(password) < min_length:
        raise WeakPassword(f"password must be at least {min_length} characters")
    if employee_id.lower() in password.lower():
        raise WeakPassword("password must not contain the employee ID")
    if len(set(password)) < 6:
        raise WeakPassword("password is too repetitive")


class CredentialStore:
    def __init__(self, engine: Engine, min_length: int = 12) -> None:
        self._e = engine
        self._min = min_length

    def set_password(self, employee_id: str, password: str) -> None:
        check_strength(password, employee_id, self._min)
        row = {
            "employee_id": employee_id,
            "password_hash": HASHER.hash(password),
            "disabled": False,
            "updated_at": time.time(),
        }
        with self._e.begin() as c:
            c.execute(sa.delete(_T).where(_T.c.employee_id == employee_id))
            c.execute(sa.insert(_T).values(**row))

    def set_disabled(self, employee_id: str, disabled: bool) -> None:
        with self._e.begin() as c:
            c.execute(
                sa.update(_T).where(_T.c.employee_id == employee_id).values(disabled=disabled)
            )

    def has_account(self, employee_id: str) -> bool:
        with self._e.connect() as c:
            row = c.execute(sa.select(_T.c.disabled).where(_T.c.employee_id == employee_id)).first()
        return row is not None and not row[0]

    def verify(self, employee_id: str, password: str) -> bool:
        with self._e.connect() as c:
            row = c.execute(
                sa.select(_T.c.password_hash, _T.c.disabled).where(_T.c.employee_id == employee_id)
            ).first()
        stored = row[0] if row is not None else _DUMMY
        try:
            ok: bool = HASHER.verify(stored, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            ok = False
        if row is None or row[1]:
            return False  # dummy verify already spent the same time
        if ok and HASHER.check_needs_rehash(stored):
            with self._e.begin() as c:
                c.execute(
                    sa.update(_T)
                    .where(_T.c.employee_id == employee_id)
                    .values(password_hash=HASHER.hash(password), updated_at=time.time())
                )
        return ok

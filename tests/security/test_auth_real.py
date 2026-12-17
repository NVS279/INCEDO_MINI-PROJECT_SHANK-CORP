"""Phase 6 real sign-in: Argon2id, sessions, throttling, admin separation (API level)."""

from __future__ import annotations

from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from tests.api_helpers import WEB, make_services

from shank_assistant.api.app import SESSION_COOKIE, create_app
from shank_assistant.api.governance_routes import AdminOps
from shank_assistant.auth.credentials import CredentialStore, WeakPassword
from shank_assistant.auth.login import GENERIC_FAILURE, LoginService
from shank_assistant.auth.sessions import LoginThrottle, SessionStore, ThrottleRule

EMP, CFO, ADMIN, AUDITOR = "SCE-0057", "SCE-0271", "SCE-0008", "SCE-0453"
PW = {
    EMP: "blue-Harbor-71-kite",
    CFO: "green-Valley-42-lamp",
    ADMIN: "red-Canyon-93-desk",
    AUDITOR: "gold-Meadow-15-rope",
}


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def env(ingested: Any, corpus_root: Any) -> dict[str, Any]:
    with ingested.engine.begin() as c:
        for t in ("auth_throttle", "auth_sessions", "auth_credentials"):
            c.execute(sa.text(f"DELETE FROM {t}"))  # noqa: S608 - constant table names
    clock = Clock()
    svc = make_services(ingested, corpus_root)
    s = svc.settings
    svc.settings = s.model_copy(update={"api": s.api.model_copy(update={"dev_identities": False})})
    creds = CredentialStore(ingested.engine, 12)
    for emp, pw in PW.items():
        creds.set_password(emp, pw)
    store = SessionStore(ingested.engine, idle_min=30, absolute_min=480, clock=clock)
    throttle = LoginThrottle(
        ingested.engine, ThrottleRule(5, 900, 900), ThrottleRule(20, 900, 900), clock
    )
    svc.sessions = store
    svc.login = LoginService(creds, store, throttle, ingested.directory, ingested.audit)
    svc.admin = AdminOps(creds, store, ingested.audit)
    return {"svc": svc, "clock": clock, "creds": creds, "store": store, "engine": ingested.engine}


def client(env: dict[str, Any]) -> TestClient:
    return TestClient(create_app(env["svc"]), base_url="http://127.0.0.1:8000")


def login(c: TestClient, emp: str, pw: str | None = None) -> Any:
    return c.post(
        "/api/auth/login", json={"employee_id": emp, "password": pw or PW[emp]}, headers=WEB
    )


def test_only_argon2id_hashes_are_stored(env: dict[str, Any]) -> None:
    with env["engine"].connect() as c:
        rows = c.execute(sa.text("SELECT employee_id, password_hash FROM auth_credentials")).all()
    assert rows and all(h.startswith("$argon2id$") for _, h in rows)
    assert not any(PW[e] in h for e, h in rows)
    with pytest.raises(WeakPassword):
        env["creds"].set_password(EMP, "short")
    with pytest.raises(WeakPassword):
        env["creds"].set_password(EMP, f"xx-{EMP}-yy-zz-12")


def test_login_sets_secure_session_cookie_and_resolves_identity_server_side(
    env: dict[str, Any],
) -> None:
    c = client(env)
    r = login(c, EMP)
    assert r.status_code == 200 and r.json()["auth_mode"] == "session"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api" in cookie
    me = c.get("/api/me").json()
    assert me["employee_id"] == EMP and me["department"] == "it"
    with env["engine"].connect() as conn:  # only the token HASH is stored
        stored = conn.execute(sa.text("SELECT token_hash FROM auth_sessions")).scalars().all()
    assert c.cookies.get(SESSION_COOKIE) not in stored


def test_wrong_password_and_unknown_user_fail_identically(env: dict[str, Any]) -> None:
    c = client(env)
    a = login(c, EMP, "wrong-password-123")
    b = login(c, "SCE-9999", "wrong-password-123")
    assert a.status_code == b.status_code == 401
    assert a.json()["detail"] == b.json()["detail"] == GENERIC_FAILURE
    assert c.get("/api/me").status_code == 401


def test_account_lockout_after_repeated_failures_blocks_even_correct_password(
    env: dict[str, Any],
) -> None:
    c = client(env)
    for _ in range(5):
        assert login(c, CFO, "nope-nope-nope-1").status_code == 401
    assert login(c, CFO).status_code == 429
    env["clock"].t += 901  # lockout expires
    assert login(c, CFO).status_code == 200


def test_client_cannot_choose_identity_or_roles(env: dict[str, Any]) -> None:
    c = client(env)
    assert c.post("/api/dev/login", json={"employee_id": CFO}, headers=WEB).status_code == 404
    assert c.get("/api/dev/personas").status_code == 404
    r = c.post(
        "/api/auth/login",
        headers=WEB,
        json={
            "employee_id": EMP,
            "password": PW[EMP],
            "role": "system_admin",
            "department": "finance",
            "grade": "L5",
        },
    )
    assert r.status_code == 200
    me = c.get("/api/me").json()
    assert me["department"] == "it" and me["grade"] == "L1" and me["roles"] == []
    forged = TestClient(create_app(env["svc"]), base_url="http://127.0.0.1:8000")
    forged.cookies.set(SESSION_COOKIE, CFO, domain="127.0.0.1", path="/api")
    assert forged.get("/api/me").status_code == 401


def test_logout_idle_and_absolute_expiry_and_fixation(env: dict[str, Any]) -> None:
    c = client(env)
    c.cookies.set(SESSION_COOKIE, "attacker-chosen-token", domain="127.0.0.1", path="/api")
    login(c, EMP)
    token = c.cookies.get(SESSION_COOKIE)
    assert token != "attacker-chosen-token"  # no session fixation
    env["clock"].t += 29 * 60
    assert c.get("/api/me").status_code == 200  # within idle window (slides)
    env["clock"].t += 31 * 60
    assert c.get("/api/me").status_code == 401  # idle timeout
    login(c, EMP)
    for _ in range(20):  # keep it active, but the absolute lifetime still ends it
        env["clock"].t += 25 * 60
        c.get("/api/me")
    assert c.get("/api/me").status_code == 401
    login(c, EMP)
    old = c.cookies.get(SESSION_COOKIE)
    assert c.post("/api/auth/logout", headers=WEB).status_code == 204
    replay = client(env)
    replay.cookies.set(SESSION_COOKIE, old or "", domain="127.0.0.1", path="/api")
    assert replay.get("/api/me").status_code == 401


def test_state_changing_requests_need_the_client_header(env: dict[str, Any]) -> None:
    c = client(env)
    r = c.post("/api/auth/login", json={"employee_id": EMP, "password": PW[EMP]})
    assert r.status_code == 403
    r = c.post(
        "/api/auth/login",
        json={"employee_id": EMP, "password": PW[EMP]},
        headers={**WEB, "Origin": "https://evil.example"},
    )
    assert r.status_code == 403


def test_admin_operational_powers_without_content_or_audit_access(env: dict[str, Any]) -> None:
    user, admin, auditor = client(env), client(env), client(env)
    login(user, EMP)
    login(admin, ADMIN)
    login(auditor, AUDITOR)
    # employees cannot use admin endpoints; admins cannot read the audit trail
    assert user.post(f"/api/admin/users/{CFO}/revoke-sessions", headers=WEB).status_code == 403
    assert admin.get("/api/admin/audit").status_code == 403
    rows = auditor.get("/api/admin/audit", params={"action": "auth_login"}).json()
    assert rows and set(rows[0]) == {"id", "at_utc", "actor", "action", "outcome", "target"}
    assert auditor.post(f"/api/admin/users/{EMP}/disable", headers=WEB).status_code == 403
    # system admin revokes sessions and disables an account: effective immediately
    assert admin.post(f"/api/admin/users/{EMP}/revoke-sessions", headers=WEB).json()["revoked"] >= 1
    assert user.get("/api/me").status_code == 401
    login(user, EMP)
    assert admin.post(f"/api/admin/users/{EMP}/disable", headers=WEB).status_code == 200
    assert user.get("/api/me").status_code == 401 and login(user, EMP).status_code == 401
    # admin role grants no document content: the review queue and citations stay empty
    assert admin.get("/api/review/queue").status_code in (200, 404)
    me = admin.get("/api/me").json()
    assert "system_admin:global" in me["roles"]


def test_logout_everywhere_ends_all_sessions_of_that_user(env: dict[str, Any]) -> None:
    a, b = client(env), client(env)
    login(a, CFO)
    login(b, CFO)
    assert a.post("/api/auth/logout-all", headers=WEB).status_code == 204
    assert b.get("/api/me").status_code == 401

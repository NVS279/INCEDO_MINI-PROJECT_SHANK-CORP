"""Login decision (Phase 6): one generic failure for every reason, audited without secrets.

Order: throttle check -> password verify (always, even for unknown IDs: equal timing) ->
directory re-resolution (inactive / left employees fail even with a correct password).
The client never states its role, department or grade: those come from the directory only.
"""

from __future__ import annotations

from dataclasses import dataclass

from shank_assistant.auth.credentials import CredentialStore
from shank_assistant.auth.identity import Directory, UserContext
from shank_assistant.auth.sessions import LoginThrottle, SessionStore
from shank_assistant.core.audit import AuditLog
from shank_assistant.core.errors import AccessDenied

GENERIC_FAILURE = "Sign-in failed. Check your employee ID and password."
LOCKED = "Too many failed sign-in attempts. Try again later."


class LoginFailed(Exception):
    def __init__(self, message: str = GENERIC_FAILURE) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class LoginService:
    credentials: CredentialStore
    sessions: SessionStore
    throttle: LoginThrottle
    directory: Directory
    audit: AuditLog | None = None

    def login(self, employee_id: str, password: str, address: str) -> tuple[UserContext, str]:
        emp = employee_id.strip().upper()[:32]
        acct = LoginThrottle.key("acct", emp)
        ip = LoginThrottle.key("ip", address or "unknown")
        if self.throttle.locked(acct, ip):
            self._audit(emp, "locked")
            raise LoginFailed(LOCKED)
        ok = self.credentials.verify(emp, password[:256])
        user: UserContext | None = None
        if ok:
            try:
                user = self.directory.resolve(emp)
            except AccessDenied:
                user = None
        if user is None:
            self.throttle.fail(acct, ip)
            self._audit(emp, "failed")
            raise LoginFailed()
        self.throttle.clear(acct)
        token = self.sessions.create(user.employee_id)
        self._audit(user.employee_id, "success")
        return user, token

    def _audit(self, emp: str, outcome: str) -> None:
        if self.audit is not None:
            # The typed ID is recorded (needed to investigate attacks); passwords never are.
            self.audit.record(emp or "-", "auth_login", outcome, None)

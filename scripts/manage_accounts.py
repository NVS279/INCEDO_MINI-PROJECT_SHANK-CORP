"""Local account administration (Phase 6). Thin CLI over auth/credentials.py.

seed-demo            random passwords for `auth.seed_accounts`; written ONLY to the git-ignored
                     var/secrets/demo_credentials.local.txt (never printed, never committed)
set-password EMP     prompt (hidden) for a new password
disable EMP / enable EMP
"""

from __future__ import annotations

import getpass
import secrets
import string
import sys

from shank_assistant.app.container import open_app
from shank_assistant.auth.credentials import CredentialStore
from shank_assistant.auth.sessions import SessionStore

ALPHABET = string.ascii_letters + string.digits + "-_.!@#"


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    app = open_app()
    s = app.settings
    creds = CredentialStore(app.engine, s.auth.password_min_length)
    store = SessionStore(app.engine, s.auth.session_idle_min, s.auth.session_absolute_min)
    cmd = argv[0]
    if cmd == "seed-demo":
        out = s.data_path / "secrets" / "demo_credentials.local.txt"
        out.parent.mkdir(parents=True, exist_ok=True)
        lines = ["# LOCAL DEMO ONLY - synthetic employees. Do not share or commit.\n"]
        for emp in s.auth.seed_accounts:
            app.directory.resolve(emp)  # must be an active employee
            pw = "".join(secrets.choice(ALPHABET) for _ in range(16))
            creds.set_password(emp, pw)
            store.revoke_all(emp)
            lines.append(f"{emp}\t{pw}\n")
        out.write_text("".join(lines), encoding="utf-8")
        app.audit.record(
            "cli", "auth_seed_demo", "ok", None, {"accounts": len(s.auth.seed_accounts)}
        )
        print(f"seeded {len(s.auth.seed_accounts)} demo accounts -> {out} (git-ignored)")
        return 0
    if len(argv) != 2:
        print(__doc__)
        return 2
    emp = argv[1].upper()
    app.directory.resolve(emp)
    if cmd == "set-password":
        pw = getpass.getpass("New password: ")
        if pw != getpass.getpass("Repeat: "):
            print("passwords differ")
            return 1
        creds.set_password(emp, pw)
        store.revoke_all(emp)  # password change ends every session
    elif cmd in ("disable", "enable"):
        creds.set_disabled(emp, cmd == "disable")
        store.revoke_all(emp)
    else:
        print(__doc__)
        return 2
    app.audit.record("cli", f"auth_{cmd.replace('-', '_')}", "ok", emp)
    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

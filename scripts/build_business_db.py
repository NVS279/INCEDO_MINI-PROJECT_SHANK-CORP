"""Build var/business.sqlite from the canonical structured tables (Phase 5, ADR 0020).

Usage: python scripts/tasks.py business-db
Deterministic: same master data + facts -> same snapshot id. Safe to re-run (atomic replace).
"""

from __future__ import annotations

import sys

from shank_assistant.auth.identity import GENERATED_DIR
from shank_assistant.core.config import load_settings
from shank_assistant.sql.store import build_business_db


def main() -> int:
    s = load_settings()
    snap, counts = build_business_db(s.business_db_path, GENERATED_DIR)
    print(f"business db: {s.business_db_path} snapshot={snap}")
    for name, n in counts.items():
        print(f"  {name:16s} {n:6d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Cross-platform task runner: the single implementation behind Makefile / tasks.cmd / tasks.ps1.

Why Python instead of make/PowerShell: `make` is not installed on Windows by default and endpoint
security software may block PowerShell; Python is already required, so this always works.

Usage: python scripts/tasks.py <task> [extra args]
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WIN = os.name == "nt"
TOOLS_UV = ROOT / ".tools" / ("Scripts/uv.exe" if WIN else "bin/uv")


def _uv() -> str:
    if TOOLS_UV.exists():
        return str(TOOLS_UV)
    found = shutil.which("uv")
    if found:
        return found
    sys.exit("uv not found: run `python scripts/tasks.py setup` first")


def _run(*cmd: str) -> int:
    print("$", " ".join(cmd), flush=True)
    return subprocess.call(list(cmd), cwd=ROOT)


def _uvrun(*cmd: str) -> int:
    return _run(_uv(), "run", "--frozen", *cmd)


def setup(_: list[str]) -> int:
    """Create project-local tools venv with uv, then install locked deps into .venv."""
    if not TOOLS_UV.exists() and not shutil.which("uv"):
        rc = _run(sys.executable, "-m", "venv", str(ROOT / ".tools"))
        py = ROOT / ".tools" / ("Scripts/python.exe" if WIN else "bin/python")
        rc = rc or _run(str(py), "-m", "pip", "install", "-q", "uv==0.9.30")
        if rc:
            return rc
    return _run(_uv(), "sync", "--frozen")


def lint(a: list[str]) -> int:
    return _uvrun("ruff", "check", "src", "scripts", "tests", *a)


def fmt(a: list[str]) -> int:
    return _uvrun("ruff", "format", "src", "scripts", "tests", *a)


def typecheck(a: list[str]) -> int:
    return _uvrun("mypy", *a)


def test(a: list[str]) -> int:
    """Full suite with coverage (the gate). Slowest 15 tests are listed for profiling."""
    return _uvrun("pytest", "--cov", "--cov-report=term", "--durations=15", *a)


def test_fast(a: list[str]) -> int:
    """Pure unit + router eval tests: seconds, no corpus fixture (inner dev loop)."""
    return _uvrun("pytest", "tests/unit", "tests/eval", *a)


def test_security(a: list[str]) -> int:
    """Authorization, egress, evidence-integrity and citation regression tests."""
    return _uvrun("pytest", "tests/security", *a)


def test_integration(a: list[str]) -> int:
    """Real SQLite/Qdrant/OCR on temporary paths (slowest: corpus generation + ingestion)."""
    return _uvrun("pytest", "tests/integration", *a)


def check(a: list[str]) -> int:
    return lint([]) or typecheck([]) or test(a)


def resources(a: list[str]) -> int:
    return _uvrun("python", "scripts/check_resources.py", *a)


def seed(a: list[str]) -> int:
    return _uvrun("python", "scripts/generate_master_data.py", *a) or validate_data([])


def validate_data(a: list[str]) -> int:
    return _uvrun("python", "scripts/validate_master_data.py", *a)


def probe_storage(a: list[str]) -> int:
    return _uvrun("python", "scripts/probe_storage.py", *a)


def migrate(a: list[str]) -> int:
    return _uvrun("alembic", "upgrade", "head", *a)


def audit(_: list[str]) -> int:
    rc = _uvrun("pip-audit", "--skip-editable", "--progress-spinner", "off")
    rc2 = _uvrun(
        "pip-licenses",
        "--format=markdown",
        "--order=license",
        "--output-file=docs/generated/python_licenses.md",
    )
    return rc or rc2


def bench_llm(a: list[str]) -> int:
    return _uvrun("python", "scripts/benchmark_local_llm.py", *a)


def fetch_models(a: list[str]) -> int:
    """The only task that downloads model files (embedder + OCR recogniser)."""
    return _uvrun("python", "scripts/fetch_models.py", *a)


def corpus(a: list[str]) -> int:
    return _uvrun("python", "scripts/generate_corpus.py", *a)


def business_db(a: list[str]) -> int:
    return _uvrun("python", "scripts/build_business_db.py", *a)


def ingest(a: list[str]) -> int:
    return _uvrun("python", "scripts/ingest.py", *a)


def ask(a: list[str]) -> int:
    """Local CLI answer: python scripts/tasks.py ask --as SCE-0057 "question"."""
    return _uvrun("python", "scripts/ask.py", *a)


def experiment(a: list[str]) -> int:
    """python scripts/tasks.py experiment configs/experiments/exp_001.yaml [--mode full]."""
    return _uvrun("python", "scripts/run_experiment.py", *a)


def cleanup(a: list[str]) -> int:
    """Prune old production collections (+ --workspaces); dry run unless --apply."""
    return _uvrun("python", "scripts/cleanup.py", *a)


def evaluate(a: list[str]) -> int:
    """Retrieval-only evaluation of the Phase 1 dev set (fast, no LLM)."""
    return _uvrun(
        "python",
        "scripts/run_experiment.py",
        "configs/experiments/exp_001.yaml",
        "--mode",
        "retrieval",
        *a,
    )


def _not_yet(phase: str) -> object:
    def task(_: list[str]) -> int:
        print(f"Not available yet: implemented in {phase}. See docs/PROJECT_STATE.md.")
        return 2

    task.__doc__ = f"(arrives in {phase})"
    return task


TASKS = {
    "setup": setup,
    "lint": lint,
    "format": fmt,
    "typecheck": typecheck,
    "test": test,
    "test-fast": test_fast,
    "test-security": test_security,
    "test-integration": test_integration,
    "bench-serving": lambda a: _uvrun("python", "scripts/bench_serving.py", *a),
    "answer-report": lambda a: _uvrun("python", "scripts/answer_report.py", *a),
    "check": check,
    "resources": resources,
    "seed": seed,
    "validate-data": validate_data,
    "probe-storage": probe_storage,
    "migrate": migrate,
    "audit": audit,
    "bench-llm": bench_llm,
    "fetch-models": fetch_models,
    "corpus": corpus,
    "business-db": business_db,
    "ingest": ingest,
    "ask": ask,
    "run-local": ask,
    "eval": evaluate,
    "experiment": experiment,
    "cleanup": cleanup,
    "run": lambda a: _uvrun("python", "scripts/run_api.py", *a),
    "accounts": lambda a: _uvrun("python", "scripts/manage_accounts.py", *a),
    "ui-build": lambda a: _run("npm", "--prefix", "frontend", "run", "build", *a),
    "ui-test": lambda a: _run("npm", "--prefix", "frontend", "run", "test", *a),
}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("task", choices=sorted(TASKS))
    p.add_argument("args", nargs=argparse.REMAINDER)
    ns = p.parse_args()
    return int(TASKS[ns.task](ns.args))  # type: ignore[operator]


if __name__ == "__main__":
    sys.exit(main())

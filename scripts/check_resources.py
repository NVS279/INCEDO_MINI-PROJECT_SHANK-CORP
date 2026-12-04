"""Measured resource report: RAM, disk, CPU, toolchain and local Ollama reachability.

Read-only. Writes a JSON copy to var/resource_report.json so later phases can compare.
Lists the top memory-consuming process *names* (local only) to help decide what to close
before running heavy model jobs.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx
import psutil

from shank_assistant.core.config import load_settings
from shank_assistant.core.resources import GB, take_snapshot

ROOT = Path(__file__).resolve().parents[1]


def _version(cmd: list[str]) -> str | None:
    exe = shutil.which(cmd[0])
    if not exe:
        return None
    try:
        out = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, timeout=10)  # noqa: S603
    except (OSError, subprocess.TimeoutExpired):
        return "present (version check failed)"
    return (out.stdout or out.stderr).strip().splitlines()[0] if (out.stdout or out.stderr) else ""


def _top_processes(n: int = 8) -> list[dict[str, object]]:
    agg: dict[str, float] = {}
    for p in psutil.process_iter(["name", "memory_info"]):
        mi = p.info.get("memory_info")
        if mi is not None:
            agg[p.info["name"] or "?"] = agg.get(p.info["name"] or "?", 0.0) + mi.rss / GB
    top = sorted(agg.items(), key=lambda kv: kv[1], reverse=True)[:n]
    return [{"name": k, "rss_gb": round(v, 2)} for k, v in top]


def main() -> int:
    s = load_settings()
    snap = take_snapshot(ROOT)
    base_url = s.providers["ollama"].base_url or "http://127.0.0.1:11434"
    try:
        r = httpx.get(f"{base_url}/api/version", timeout=1.5)
        ollama = {"reachable": True, "version": r.json().get("version")}
    except (httpx.HTTPError, ValueError):
        ollama = {"reachable": False, "version": None}
    report = {
        "measured_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "cpu_model": platform.processor(),
        "python": sys.version.split()[0],
        "snapshot": snap.__dict__,
        "reserve_gb_configured": s.resources.min_free_ram_gb,
        "headroom_for_models_gb": round(snap.ram_available_gb - s.resources.min_free_ram_gb, 2),
        "tools": {
            t: _version(c)
            for t, c in {
                "git": ["git", "--version"],
                "node": ["node", "--version"],
                "ollama": ["ollama", "--version"],
                "tesseract": ["tesseract", "--version"],
                "make": ["make", "--version"],
            }.items()
        },
        "ollama_server": ollama,
        "top_processes_by_rss": _top_processes(),
    }
    out = s.data_path / "resource_report.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    sn = snap
    print(
        f"RAM {sn.ram_available_gb:.2f}/{sn.ram_total_gb:.2f} GB available "
        f"({sn.ram_percent_used:.0f}% used), swap used {sn.swap_used_gb} GB"
    )
    print(
        f"Headroom for models after {s.resources.min_free_ram_gb} GB reserve: "
        f"{report['headroom_for_models_gb']} GB"
    )
    print(
        f"CPU {sn.cpu_physical} physical / {sn.cpu_logical} logical; disk free {sn.disk_free_gb} GB"
    )
    print(f"Ollama server reachable: {ollama['reachable']}")
    print(f"Tools: {json.dumps(report['tools'])}")
    print(f"Full report: {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

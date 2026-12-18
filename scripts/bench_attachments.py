"""Phase 10 attachment processing benchmark (no LLM): validate + parse/OCR + chunk + embed.

Usage: python scripts/bench_attachments.py [--out docs/experiments/p10/p10_attachments.json]
Uses representative corpus files (text PDF, scanned PDF, DOCX, XLSX, CSV) and one generated
PNG receipt, the real query embedder (bge-small) and Tesseract, a throw-away attachment store and
a synthetic owner. Records per-file processing ms, chunks, OCR confidence and process RSS
(before/peak). Stop Ollama first so the measurement is not contended.
"""

from __future__ import annotations

import argparse
import io
import json
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import psutil

from shank_assistant.app.container import open_app
from shank_assistant.attachments.service import AttachmentService
from shank_assistant.attachments.store import AttachmentStore
from shank_assistant.core.config import PROJECT_ROOT

FILES = [
    "data/raw/finance/DOC-069.pdf",
    "data/raw/admin/DOC-168.docx",
    "data/raw/admin/DOC-164.xlsx",
    "data/raw/finance/DOC-071.csv",
]


def _receipt_png() -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1400, 420), "white")
    d = ImageDraw.Draw(img)
    f = ImageFont.load_default(size=40)
    for i, line in enumerate(["CITY CABS RECEIPT", "Trip Pune airport to office",
                              "Fare 1450 Toll 120", "Total paid 1570 rupees"]):  # fmt: skip
        d.text((30, 30 + i * 90), line, fill="black", font=f)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _scanned_pdf(root: Path) -> str | None:
    for line in (root / "data" / "metadata.csv").read_text(encoding="utf-8").splitlines()[1:]:
        cols = line.split(",")
        if len(cols) > 5 and cols[5] == "scan":
            hits = list((root / "data" / "raw").rglob(f"{cols[0]}.pdf"))
            if hits:
                return str(hits[0].relative_to(root)).replace("\\", "/")
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/experiments/p10/p10_attachments.json")
    args = ap.parse_args()
    app = open_app()
    proc = psutil.Process()
    peak = {"rss": proc.memory_info().rss}
    stop = threading.Event()

    def watch() -> None:
        while not stop.is_set():
            peak["rss"] = max(peak["rss"], proc.memory_info().rss)
            time.sleep(0.05)

    files = list(FILES)
    scan = _scanned_pdf(PROJECT_ROOT)
    if scan:
        files.insert(1, scan)
    rows: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp:
        svc = AttachmentService(app.settings, AttachmentStore(Path(tmp) / "a.sqlite"),
                                app.embedder, app.audit)  # fmt: skip
        user = app.directory.resolve("SCE-0057")  # a dev persona; owner key only
        rss0 = proc.memory_info().rss
        threading.Thread(target=watch, daemon=True).start()
        inputs = [(f, (PROJECT_ROOT / f).read_bytes()) for f in files]
        inputs.append(("generated/receipt.png", _receipt_png()))
        for i, (name, data) in enumerate(inputs):
            t = time.perf_counter()
            r = svc.upload(user, f"bench{i}", Path(name).name, data)
            ms = round((time.perf_counter() - t) * 1000, 1)
            rows.append({"file": name, "bytes": len(data), "status": r.status, "reason": r.reason,
                         "ms": ms, "chunks": r.chunks, "pages": r.page_count, "ocr": r.ocr_used,
                         "ocr_conf": r.ocr_conf})  # fmt: skip
            t = time.perf_counter()
            again = svc.upload(user, f"bench{i}", Path(name).name, data)
            rows[-1]["reuse_ms"] = round((time.perf_counter() - t) * 1000, 2)
            rows[-1]["reused_same_id"] = again.att_id == r.att_id
        ctx = svc.context(user.employee_id, "bench0")
        t = time.perf_counter()
        n = len(ctx.evidence("What is the total?", 4)) if ctx else 0
        retr_ms = round((time.perf_counter() - t) * 1000, 1)
        t = time.perf_counter()
        for _ in range(200):
            svc.context(user.employee_id, "no-attachments-chat")
        free_ctx_ms = round((time.perf_counter() - t) * 1000 / 200, 3)
        stop.set()
        svc.store.close()  # Windows: release the file before the temp dir is removed
    out = {
        "rows": rows,
        "attachment_retrieval_ms": retr_ms, "retrieved": n,
        "attachment_free_lookup_ms_per_ask": free_ctx_ms,
        "rss_before_mb": round(rss0 / 1048576), "rss_peak_mb": round(peak["rss"] / 1048576),
        "available_ram_gb_after": round(psutil.virtual_memory().available / 1073741824, 2),
        "date": time.strftime("%Y-%m-%d %H:%M"),
    }  # fmt: skip
    Path(args.out).write_text(json.dumps(out, indent=2), encoding="utf-8")
    for row in rows:
        print(f"{row['file']:<34} {row['status']:<8} {row['ms']:>8} ms  chunks {row['chunks']:>3}  "
              f"ocr {row['ocr_conf']}  reuse {row['reuse_ms']} ms")  # fmt: skip
    print(
        f"retrieval {retr_ms} ms; attachment-free lookup {free_ctx_ms} ms/ask; "
        f"RSS {out['rss_before_mb']} -> peak {out['rss_peak_mb']} MB"
    )
    app.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

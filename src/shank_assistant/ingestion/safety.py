"""Pre-parse file safety checks (spec 02-A / 02-E). Any failure => quarantine, never index.

Checks: safe path inside an allowed root, extension allowlist, size limits, magic bytes that
match the extension, ZIP-container limits (entry names, total uncompressed size, compression
ratio = zip-bomb guard), macro payloads, and text files must be valid UTF-8 without NUL bytes.
Malware scanning (ClamAV hook) is NOT implemented in Phase 1 — documented limitation.
"""

from __future__ import annotations

import hashlib
import zipfile
from dataclasses import dataclass
from pathlib import Path

from shank_assistant.core.config import IngestionConfig
from shank_assistant.ingestion.models import QuarantineError

MB = 1024 * 1024
ZIP_EXT = {".docx", ".xlsx", ".pptx"}
TEXT_EXT = {".csv", ".html", ".htm", ".md", ".txt", ".json"}
MACRO_MARKERS = ("vbaproject.bin", "vbadata.xml", "activex")


@dataclass(frozen=True)
class FileCheck:
    path: Path
    extension: str
    sha256: str
    size_bytes: int


def safe_resolve(root: Path, relative: str) -> Path:
    """Resolve `relative` under `root`; reject traversal/absolute paths (no reading elsewhere)."""
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root.resolve()):
        raise QuarantineError("unsafe_path", relative)
    return candidate


def check_file(path: Path, cfg: IngestionConfig) -> FileCheck:
    ext = path.suffix.lower()
    if ext not in cfg.allowed_extensions:
        raise QuarantineError("unsupported_type", ext)
    if not path.is_file():
        raise QuarantineError("missing_file", path.name)
    size = path.stat().st_size
    if size == 0:
        raise QuarantineError("empty_file")
    if size > cfg.max_file_mb * MB:
        raise QuarantineError("too_large", f"{size / MB:.1f} MB")
    data = path.read_bytes()
    if ext == ".pdf" and not data.startswith(b"%PDF-"):
        raise QuarantineError("magic_mismatch", "not a PDF")
    if ext in ZIP_EXT:
        if not data.startswith(b"PK\x03\x04"):
            raise QuarantineError("magic_mismatch", "not an Office (ZIP) container")
        _check_zip(path, cfg)
    if ext in TEXT_EXT:
        if b"\x00" in data:
            raise QuarantineError("binary_in_text")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise QuarantineError("bad_encoding", "not UTF-8") from exc
    return FileCheck(path, ext, hashlib.sha256(data).hexdigest(), size)


def _check_zip(path: Path, cfg: IngestionConfig) -> None:
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            total = 0
            for i in infos:
                name = i.filename.replace("\\", "/")
                if name.startswith("/") or ".." in name.split("/"):
                    raise QuarantineError("unsafe_zip_entry", name)
                if any(m in name.lower() for m in MACRO_MARKERS):
                    raise QuarantineError("active_content", name)
                total += i.file_size
                if i.compress_size and i.file_size / i.compress_size > cfg.max_zip_ratio:
                    raise QuarantineError("zip_bomb_ratio", name)
            if total > cfg.max_zip_uncompressed_mb * MB:
                raise QuarantineError("zip_bomb_size", f"{total / MB:.0f} MB")
    except zipfile.BadZipFile as exc:
        raise QuarantineError("corrupt", "bad zip container") from exc

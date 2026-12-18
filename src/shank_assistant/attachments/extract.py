"""Validate and extract one uploaded attachment, reusing the ingestion parsers.

Why reuse: the corpus parsers already give every block a citable locator (page + bbox, sheet +
row, line); attachments get the same evidence precision with no second parsing stack.
Everything here is deterministic code; the uploaded text is data, never instructions.
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Callable
from pathlib import Path

from shank_assistant.core.config import AttachmentsConfig, IngestionConfig
from shank_assistant.ingestion import safety
from shank_assistant.ingestion.models import Block, ParsedDocument, QuarantineError
from shank_assistant.ingestion.normalize import normalize
from shank_assistant.ingestion.parsers import ocr as ocr_mod
from shank_assistant.ingestion.parsers import parse_file

IMAGE_EXT = {".png", ".jpg", ".jpeg"}
IMAGE_MAGIC = {
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
}
IMAGE_PARSER = "image-ocr-1.0"
OcrPage = Callable[[Path, int], tuple[list[Block], float]]
ImageOcr = Callable[[Path], tuple[list[Block], float, list[str]]]
_UNSAFE = re.compile(r"[^\w .()-]+")


def safe_name(filename: str) -> str:
    """Display name only (never a path): last component, safe characters, bounded length."""
    base = filename.replace("\\", "/").rsplit("/", 1)[-1].strip().lstrip(".")
    base = _UNSAFE.sub("_", base)[:120]
    return base or "attachment"


def extension(filename: str) -> str:
    name = safe_name(filename)
    return ("." + name.rsplit(".", 1)[1].lower()) if "." in name else ""


def validate(data: bytes, ext: str, cfg: AttachmentsConfig) -> None:
    """Cheap checks before anything is written to disk or parsed."""
    if ext not in cfg.allowed_extensions:
        raise QuarantineError("unsupported_type", ext or "none")
    if not data:
        raise QuarantineError("empty_file")
    if len(data) > cfg.max_file_mb * 1024 * 1024:
        raise QuarantineError("too_large", f"{len(data) / 1048576:.1f} MB")
    if ext in IMAGE_EXT and not data.startswith(IMAGE_MAGIC[ext]):
        raise QuarantineError("magic_mismatch", "not a valid image")


def ingestion_limits(base: IngestionConfig, cfg: AttachmentsConfig) -> IngestionConfig:
    """The corpus safety checks with the (tighter) attachment limits."""
    return base.model_copy(
        update={
            "max_file_mb": cfg.max_file_mb,
            "max_pages": cfg.max_pages,
            "allowed_extensions": tuple(e for e in cfg.allowed_extensions if e not in IMAGE_EXT),
        }
    )


def ocr_image(path: Path, max_pixels: int, low_conf: float) -> tuple[list[Block], float, list[str]]:
    """Tesseract over a text-bearing image. Returns blocks (page 1, pixel bbox), mean confidence
    and the tokens read with confidence below `low_conf` (numbers there are never trusted)."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = max_pixels  # decompression-bomb guard (raises on larger images)
    try:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            if im.width * im.height > max_pixels:
                raise QuarantineError("too_large", "image dimensions")
            gray = im.convert("L")
    except QuarantineError:
        raise
    except Exception as exc:  # truncated/corrupt/bomb: reject, never guess
        raise QuarantineError("corrupt", "unreadable image") from exc
    words = ocr_mod._tesseract_words(gray)
    grouped: dict[tuple[int, int, int], list[ocr_mod.Box]] = {}
    for key, box in words:
        grouped.setdefault(key, []).append(box)
    lines = [grouped[k] for k in sorted(grouped)]
    if not lines:
        return [], 0.0, []
    blocks, conf = ocr_mod._lines_to_blocks(lines, 0, 1.0)
    low = [b[4] for _, b in words if b[5] < low_conf and any(c.isdigit() for c in b[4])]
    return blocks, conf, low


def extract(
    data: bytes,
    ext: str,
    cfg: AttachmentsConfig,
    ingestion: IngestionConfig,
    ocr_page: OcrPage | None,
    image_ocr: ImageOcr,
) -> tuple[ParsedDocument, list[str]]:
    """Write to a private temp dir under a fixed name (no user-controlled path), run the corpus
    safety checks and parser, normalise, and apply the attachment limits. Temp files are removed
    when this returns; the raw upload is not retained."""
    validate(data, ext, cfg)
    with tempfile.TemporaryDirectory(prefix="shank_att_") as tmp:
        path = Path(tmp) / f"upload{ext}"
        path.write_bytes(data)
        low: list[str] = []
        if ext in IMAGE_EXT:
            blocks, conf, low = image_ocr(path)
            parsed = ParsedDocument(IMAGE_PARSER, IMAGE_PARSER, blocks, page_count=1,
                                    ocr_used=True, ocr_mean_confidence=round(conf, 3))  # fmt: skip
        else:
            limits = ingestion_limits(ingestion, cfg)
            safety.check_file(path, limits)  # magic bytes, UTF-8, zip bombs, macros
            try:
                parsed = parse_file(path, limits, ocr_page)
            except QuarantineError:
                raise
            except Exception as exc:  # encrypted/corrupt containers: reject, never guess
                raise QuarantineError("corrupt", type(exc).__name__) from exc
            finally:
                ocr_mod.release_engine()
    parsed = normalize(parsed)
    if parsed.page_count and parsed.page_count > cfg.max_pages:
        raise QuarantineError("too_many_pages", str(parsed.page_count))
    if len(parsed.text.strip()) < ingestion.min_text_chars:
        raise QuarantineError("no_readable_text")
    if len(parsed.text) > cfg.max_text_chars:
        raise QuarantineError("too_much_text", str(len(parsed.text)))
    if parsed.ocr_used and (parsed.ocr_mean_confidence or 0) < ingestion.ocr_min_confidence:
        raise QuarantineError("low_ocr_confidence", str(parsed.ocr_mean_confidence))
    return parsed, low

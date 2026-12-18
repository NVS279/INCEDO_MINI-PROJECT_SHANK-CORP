"""Phase 10: personal conversation attachments (ADR 0030).

An attachment belongs to ONE user and ONE conversation. It is parsed once with the existing
ingestion parsers (Tesseract OCR for images and scanned PDF pages), chunked with the production
chunker, embedded without the shared embedding cache, and kept in a separate local store. It is
never written to the company catalog or index, never published, and always CONFIDENTIAL (local
generation only). Retrieval returns ordinary `Evidence` objects so the existing verification,
citation, output-guard and egress code applies unchanged.
"""

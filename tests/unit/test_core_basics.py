from __future__ import annotations

import pytest

from shank_assistant.core.classification import Classification, strongest
from shank_assistant.core.errors import AccessDenied, ConfigError
from shank_assistant.core.plugins import Registry
from shank_assistant.core.request_context import current_request_id, request_scope


def test_strongest_classification_and_fail_closed() -> None:
    C = Classification
    assert strongest([C.PUBLIC, C.CONFIDENTIAL, C.INTERNAL]) is C.CONFIDENTIAL
    assert strongest([]) is C.UNKNOWN
    assert C.parse("Restricted") is C.RESTRICTED
    assert C.parse("top-secret") is C.UNKNOWN  # unrecognised label fails closed


def test_public_error_payload_hides_detail() -> None:
    err = AccessDenied("doc FIN-PAYROLL-2026 exists but user lacks grant", request_id="r1")
    payload = err.to_public()
    assert "FIN-PAYROLL" not in str(payload)
    assert payload == {
        "code": "access_denied",
        "message": "Not found or not permitted.",
        "request_id": "r1",
    }


def test_request_scope_binds_and_resets() -> None:
    assert current_request_id() is None
    with request_scope() as rid:
        assert current_request_id() == rid and len(rid) == 32
        with request_scope("inner"):
            assert current_request_id() == "inner"
        assert current_request_id() == rid
    assert current_request_id() is None


def test_registry_create_and_errors() -> None:
    reg: Registry[str] = Registry("chunker")
    reg.register("upper")(lambda text: text.upper())
    assert reg.create("upper", text="a") == "A"
    with pytest.raises(ConfigError, match="unknown chunker"):
        reg.create("missing")
    with pytest.raises(ConfigError, match="duplicate"):
        reg.register("upper")(lambda: "")

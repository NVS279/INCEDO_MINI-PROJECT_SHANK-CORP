"""Typed application errors.

Every error carries a stable machine `code`, an HTTP status for the API layer and a
*generic* public message. Internal detail stays in `detail` (for logs, after masking) and
is never shown to end users, so error text cannot leak whether a restricted document exists.
"""

from __future__ import annotations


class ShankError(Exception):
    code = "internal_error"
    http_status = 500
    public_message = "The request could not be completed."

    def __init__(self, detail: str = "", *, request_id: str | None = None) -> None:
        super().__init__(detail or self.public_message)
        self.detail = detail
        self.request_id = request_id

    def to_public(self) -> dict[str, str | None]:
        """Safe payload for clients: no internal detail."""
        return {"code": self.code, "message": self.public_message, "request_id": self.request_id}


class ConfigError(ShankError):
    code = "config_error"


class AccessDenied(ShankError):
    code = "access_denied"
    http_status = 403
    # Deliberately identical for "forbidden" and "does not exist" (no existence leaks).
    public_message = "Not found or not permitted."


class EgressDenied(ShankError):
    code = "egress_denied"
    http_status = 403
    public_message = "This request cannot be processed by an external service."


class ResourceUnavailable(ShankError):
    code = "resource_unavailable"
    http_status = 503
    public_message = "The assistant is busy or low on resources. Please retry shortly."


class ProviderError(ShankError):
    code = "provider_error"
    http_status = 502
    public_message = "The answer service is temporarily unavailable."

    def __init__(
        self,
        detail: str = "",
        *,
        provider: str = "",
        retryable: bool = False,
        request_id: str | None = None,
    ) -> None:
        super().__init__(detail, request_id=request_id)
        self.provider = provider
        self.retryable = retryable


class GenerationCancelled(ProviderError):
    """P9: the user stopped the request while the local model was generating."""

    code = "cancelled"


class HostedQuotaExhausted(ProviderError):
    """P9: every eligible hosted provider was skipped for its free-tier quota AND the local model
    could not serve. Distinct code so the UI/dashboard can say "quota used up" honestly."""

    code = "hosted_quota_exhausted"
    public_message = "Today's free hosted quota is used up and the local model is unavailable."


class ValidationFailed(ShankError):
    code = "validation_failed"
    http_status = 422
    public_message = "The input or output failed validation."

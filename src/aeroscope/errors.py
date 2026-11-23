"""Download/source errors. ``retriable`` decides whether the retry policy may try again."""

from __future__ import annotations


class ProviderError(Exception):
    retriable = False

    def __init__(self, message: str, *, status_code: int | None = None, attempts: int = 1):
        super().__init__(message)
        self.status_code = status_code
        self.attempts = attempts

    @property
    def code(self) -> str:
        return f"SOURCE_HTTP_{self.status_code}" if self.status_code else "SOURCE_ERROR"


class TransientProviderError(ProviderError):
    """5xx, timeout or connection failure: safe to retry."""

    retriable = True

    def __init__(self, message: str, *, status_code: int | None = None, attempts: int = 1, kind: str = "TIMEOUT"):
        super().__init__(message, status_code=status_code, attempts=attempts)
        self.kind = kind

    @property
    def code(self) -> str:
        return f"SOURCE_HTTP_{self.status_code}" if self.status_code else f"SOURCE_{self.kind}"


class RateLimitError(TransientProviderError):
    def __init__(self, message: str, *, retry_after: float | None = None, **kw):
        super().__init__(message, status_code=429, **kw)
        self.retry_after = retry_after


class AuthError(ProviderError):
    """401/403: never retried. Some sites (e.g. FAA registry) block automated clients."""

    @property
    def code(self) -> str:
        return f"SOURCE_FORBIDDEN_{self.status_code}" if self.status_code else "SOURCE_FORBIDDEN"


class BadFileError(ProviderError):
    """Downloaded file is not the expected format (not a zip, missing CSV, wrong columns)."""

    @property
    def code(self) -> str:
        return "BAD_SOURCE_FILE"

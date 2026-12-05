from __future__ import annotations


class AnalysisError(RuntimeError):
    """A failure that ends an analysis step. ``code`` is stable and shown to users/logs."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class DependencyMissing(AnalysisError):
    def __init__(self, what: str) -> None:
        super().__init__("ML_UNAVAILABLE", f"Audio analysis dependency not installed: {what}")

from __future__ import annotations

from .arrange import ArrangementPipeline
from .base import MockNotAllowedError, Pipeline
from .mock import MockPipeline


def get_pipeline(profile: str, app_env: str, step_delay_s: float = 0.0) -> Pipeline:
    """Return the configured pipeline. Refuses mock pipelines in production (fail-fast)."""
    if profile in ("arrange", ArrangementPipeline.name):
        return ArrangementPipeline()
    if profile in ("mock", MockPipeline.name):
        if app_env == "production":
            raise MockNotAllowedError(
                "Mock pipeline is not allowed when APP_ENV=production. "
                "No real analysis models are connected yet (Phase 2)."
            )
        return MockPipeline(step_delay_s=step_delay_s)
    raise ValueError(f"unknown or not-yet-implemented pipeline profile: {profile!r}")

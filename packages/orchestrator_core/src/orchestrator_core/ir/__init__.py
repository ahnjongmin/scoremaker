"""Musical IR v1 (see docs/MUSICAL_IR_SCHEMA.md). Phase 2 produces ``stage="analysis"`` documents."""

from .models import SCHEMA_VERSION, IRDocument

__all__ = ["SCHEMA_VERSION", "IRDocument"]

"""Write the OpenAPI schema used to generate the frontend types (apps/web/src/lib/api-schema.d.ts)."""

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("SEED_INSTRUMENTS_ON_STARTUP", "false")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import create_app  # noqa: E402

out = Path(sys.argv[1] if len(sys.argv) > 1 else "../web/src/lib/openapi.json")
out.write_text(json.dumps(create_app().openapi(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"wrote {out}")

"""Write the public API schema for TypeScript generation from the repository root."""
import json
from pathlib import Path

from src.api.main import app

if __name__ == "__main__":
    Path("frontend/openapi.json").write_text(json.dumps(app.openapi()), encoding="utf-8")

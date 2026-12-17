"""Write the API's OpenAPI schema to a file (used to generate the frontend's typed client).

Usage:  uv run python scripts/export_openapi.py ../frontend/openapi.json
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("APP_ENV", "development")

from supportai.main import create_app


def main() -> None:
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "openapi.json")
    schema = create_app().openapi()
    target.write_text(
        json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"wrote {target}")


if __name__ == "__main__":
    main()

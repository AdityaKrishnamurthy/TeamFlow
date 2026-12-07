import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import create_app  # noqa: E402


def main() -> None:
    """Export TeamFlow OpenAPI JSON schema to stdout cleanly."""
    app = create_app()
    sys.stdout.write(json.dumps(app.openapi(), indent=2))
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()

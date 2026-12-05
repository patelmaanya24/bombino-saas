import sys
from pathlib import Path

_API_DIR = str(Path(__file__).resolve().parent.parent / "bombino-saas" / "apps" / "api")
if _API_DIR not in sys.path:
    sys.path.insert(0, _API_DIR)

from main import app  # noqa: E402, F401

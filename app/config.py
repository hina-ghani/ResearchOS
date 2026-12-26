"""Settings. Anything private (such as an API key) is read from the .env file, never written in the code."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
SAMPLES = ROOT / "samples"
STATIC = ROOT / "app" / "static"


def _read_env_file():
    path = ROOT / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, separator, value = line.partition("=")
            if separator and not name.strip().startswith("#"):
                os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


_read_env_file()

DATA = Path(os.environ.get("DATA_FOLDER") or ROOT / "data")
MAX_UPLOAD_MB = 20
SESSION_DAYS = 7

# The language model is optional. With no key the app answers with exact quotations instead.
LLM_API_KEY = os.environ.get("LLM_API_KEY", "")
LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "").rstrip("/") or "https://generativelanguage.googleapis.com/v1beta/openai"
LLM_MODEL = os.environ.get("LLM_MODEL", "") or "gemini-3.8-flash"

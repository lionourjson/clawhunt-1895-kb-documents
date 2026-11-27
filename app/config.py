"""Configuration is read from environment variables only (see .env.example).

The upload limit KB_MAX_FILE_MB is a deployment setting, so it is read lazily
via ``kb_max_file_mb()`` — a process that starts with one value should not be
restarted to pick up a changed environment variable, and tests can set the
variable per test.  Work-order contract constants (the allowed file kinds, the
upload roles) live in app/kb/content_types.py / app/kb/service.py.
"""
import os


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


APP_ENV = _get("APP_ENV", "dev")

# Business database URL is supplied through APP_DATABASE_URL.
DATABASE_URL = _get(
    "APP_DATABASE_URL",
    "postgresql+psycopg://postgres@127.0.0.1:5432/kb_docs",
)

# Admin connection used by pytest's conftest to create the test database
DATABASE_ADMIN_URL = _get(
    "APP_DATABASE_ADMIN_URL",
    "postgresql+psycopg://postgres@127.0.0.1:5432/postgres",
)

# Root directory of the local-disk object-storage pile (app/storage/local.py).
# In the real integration the customer's object storage (S2-INFRA) replaces it.
STORAGE_DIR = _get("KB_STORAGE_DIR", "var/storage")


def header_identity_stub_enabled() -> bool:
    """Enable caller-header identity only for an explicitly opted-in local stub."""
    return _get("KB_ENABLE_HEADER_IDENTITY_STUB", "").strip().lower() == "true"


def kb_max_file_mb() -> int:
    """Upload size limit in decimal megabytes (1 MB = 1,000,000 bytes)."""
    raw = _get("KB_MAX_FILE_MB", "50")
    try:
        value = int(raw)
    except ValueError:
        return 50
    return value if value > 0 else 50


HOST = _get("APP_HOST", "127.0.0.1")
PORT = int(_get("APP_PORT", "8000"))

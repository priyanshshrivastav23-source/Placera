import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("PLACERA_SECRET_KEY")
    if env_key:
        return env_key
    instance_dir = BASE_DIR / "instance"
    instance_dir.mkdir(exist_ok=True)
    key_file = instance_dir / ".secret_key"
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip()
    generated = secrets.token_hex(32)
    key_file.write_text(generated, encoding="utf-8")
    return generated


class Config:
    SECRET_KEY = _load_or_create_secret_key()
    DATABASE_PATH = str(BASE_DIR / "database" / "placera.db")
    SCHEMA_PATH = str(BASE_DIR / "database" / "schema.sql")
    SEED_PATH = str(BASE_DIR / "database" / "seed.sql")
    UPLOAD_FOLDER = str(BASE_DIR / "uploads" / "resumes")
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 MB max resume upload
    ALLOWED_RESUME_EXTENSIONS = {"pdf"}
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_DAYS = 14
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600


class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False

"""Configuración de la aplicación, leída desde variables de entorno (.env)."""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _flag(name, default="0"):
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "si", "sí"}


def _secret_key(instance_dir: Path) -> str:
    """Usa SECRET_KEY o genera una persistente dentro de instance/ (ignorada por git)."""
    if os.getenv("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    instance_dir.mkdir(parents=True, exist_ok=True)
    key_file = instance_dir / "secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32), encoding="utf-8")
    return key_file.read_text(encoding="utf-8").strip()


def load_config(overrides=None) -> dict:
    overrides = overrides or {}
    instance = Path(overrides.get("INSTANCE_DIR") or os.getenv("INSTANCE_DIR") or BASE_DIR / "instance")
    config = {
        "INSTANCE_DIR": instance,
        "SQLALCHEMY_DATABASE_URI": os.getenv("DATABASE_URL") or f"sqlite:///{(instance / 'chiriqui.db').as_posix()}",
        # Réplica relacional (Supabase / PostgreSQL) y réplica NoSQL (MongoDB)
        "REPLICA_SQL_URL": os.getenv("SUPABASE_DB_URL", "").strip(),
        "REPLICA_SQL_SCHEMA": os.getenv("SUPABASE_SCHEMA", "chiriqui").strip(),
        "MONGO_URI": os.getenv("MONGO_URI", "").strip(),
        "MONGO_DB": os.getenv("MONGO_DB", "chiriqui").strip(),
        "REPLICATION_WORKER": _flag("REPLICATION_WORKER", "1"),
        "REPLICATION_INTERVAL": float(os.getenv("REPLICATION_INTERVAL", "3")),
        # Correo
        "SMTP_HOST": os.getenv("SMTP_HOST", "").strip(),
        "SMTP_PORT": int(os.getenv("SMTP_PORT", "587")),
        "SMTP_USER": os.getenv("SMTP_USER", "").strip(),
        "SMTP_PASSWORD": os.getenv("SMTP_PASSWORD", ""),
        "SMTP_TLS": _flag("SMTP_TLS", "1"),
        "MAIL_FROM": os.getenv("MAIL_FROM", "reservas@chiriqui.test"),
        "COMPANY_EMAIL": os.getenv("COMPANY_EMAIL", "empresa@chiriqui.test"),
        # Pagos Yappy (simulado: el cliente paga desde su app y sube la captura)
        "YAPPY_NUMBER": os.getenv("YAPPY_NUMBER", "6000-0000"),
        "YAPPY_NAME": os.getenv("YAPPY_NAME", "Chiriquí, S.A."),
        # Administrador inicial (requisito del examen)
        "ADMIN_USERNAME": os.getenv("ADMIN_USERNAME", "admin"),
        "ADMIN_PASSWORD": os.getenv("ADMIN_PASSWORD", "admin2026"),
        # Seguridad
        "MAX_CONTENT_LENGTH": 5 * 1024 * 1024,
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": _flag("SESSION_COOKIE_SECURE"),
        "PERMANENT_SESSION_LIFETIME": 60 * 60 * 4,
        "CSRF_ENABLED": True,
    }
    config.update(overrides)
    config["INSTANCE_DIR"] = Path(config["INSTANCE_DIR"])
    config.setdefault("SECRET_KEY", _secret_key(config["INSTANCE_DIR"]))
    return config

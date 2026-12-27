"""Typed application settings loaded from environment / backend/.env."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _resolve_backend_dir() -> Path:
    """Resolve backend root containing `fixtures/` in both editable dev and Docker installs."""
    candidates = [
        Path(__file__).resolve().parents[3],
        Path.cwd(),
        Path("/app"),
    ]
    for candidate in candidates:
        if (candidate / "fixtures").is_dir():
            return candidate
    return candidates[0]


BACKEND_DIR = _resolve_backend_dir()


class QRKeyConfig(BaseModel):
    """Configuration entry for a QR signing key version."""

    kv: int = Field(gt=0)
    secret: str = Field(min_length=16)
    status: Literal["ACTIVE", "RETIRED", "COMPROMISED"]
    created_at: str


class NonceKeyConfig(BaseModel):
    """Configuration entry for a public verification scan-nonce key."""

    nkv: int = Field(gt=0)
    secret: str = Field(min_length=16)
    status: Literal["ACTIVE", "RETIRED"]
    created_at: str


class CDPKeyConfig(BaseModel):
    """Configuration entry for a NeuralQR Copy-Detection Pattern (CDP) seed key."""

    cv: int = Field(gt=0)
    secret: str = Field(min_length=16)
    status: Literal["ACTIVE", "RETIRED", "COMPROMISED"]
    created_at: str


class Settings(BaseSettings):
    """Global settings matching PRD.md, database.md, and api-spec.md."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    environment: Literal["dev", "test", "staging", "prod"] = "dev"
    app_name: str = "ProductEnsure"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    log_level: str = "INFO"

    database_url: str
    migrator_database_url: str

    cache_backend: Literal["memory", "redis"] = "memory"
    redis_url: str = "redis://127.0.0.1:6379/0"

    job_runner: Literal["background", "celery"] = "background"
    celery_broker_url: str = "redis://127.0.0.1:6379/1"
    celery_result_backend: str = "redis://127.0.0.1:6379/2"

    storage_backend: Literal["local", "s3"] = "local"
    local_storage_dir: str = ".local_storage"
    s3_endpoint_url: str = ""
    s3_bucket: str = "productensure-pdfs"
    s3_region: str = "auto"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""

    sms_provider: Literal["console", "msg91"] = "console"
    dev_expose_otp: bool = False
    msg91_auth_key: str = ""
    msg91_sender_id: str = ""
    msg91_template_id_login: str = ""
    msg91_template_id_onboarding: str = ""
    msg91_template_id_fraud_report: str = ""

    email_provider: Literal["console", "smtp"] = "console"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_tls: bool = True

    allowed_b2b_origin: str = "http://localhost:5173,http://127.0.0.1:5173"
    verify_origin: str = "http://127.0.0.1:8000"
    public_verify_base_url: str = "https://verify.productensure.com"
    public_app_base_url: str = "http://127.0.0.1:5173"
    cookie_secure: bool = False

    jwt_secret: str
    jwt_access_ttl_seconds: int = 900
    refresh_token_ttl_days: int = 30
    login_ticket_ttl_seconds: int = 300
    qr_keys_json: str = "[]"
    nonce_keys_json: str = "[]"
    cdp_keys_json: str = "[]"
    hmac_peppers_json: str = "{}"

    geoip_db_path: str = "assets/GeoLite2-City.mmdb"
    bot_ua_patterns_path: str = "fixtures/bot_user_agents.json"
    datacenter_cidrs_path: str = "fixtures/datacenter_cidrs.json"
    breached_passwords_path: str = "fixtures/breached_passwords.txt"

    b2b_rate_limit_per_min: int = 300
    verify_get_ip_per_min: int = 60
    verify_get_prefix_per_min: int = 600
    verify_new_cookie_prefix_per_min: int = 100
    verify_invalid_alarm_ip_per_min: int = 30
    verify_inapp_ip_per_min: int = 60
    fraud_multi_device_threshold: int = 3
    fraud_multi_prefix_threshold: int = 2
    fraud_impossible_travel_km: int = 500
    fraud_impossible_travel_hours: int = 2
    scan_dedup_window_minutes: int = 10
    pdf_presigned_ttl_seconds: int = 300
    pdf_retention_days: int = 90

    @property
    def allowed_b2b_origins(self) -> list[str]:
        """Parse comma-separated B2B frontend origins for CORS & Origin checks."""
        return [o.strip() for o in self.allowed_b2b_origin.split(",") if o.strip()]

    @property
    def should_expose_dev_otp(self) -> bool:
        """Return True ONLY when running in dev with explicit DEV_EXPOSE_OTP and console SMS."""
        return (
            self.environment == "dev"
            and self.dev_expose_otp
            and self.sms_provider == "console"
        )

    @property
    def should_expose_dev_invite_url(self) -> bool:
        """Return True ONLY in dev with DEV_EXPOSE_OTP and console email."""
        return (
            self.environment == "dev"
            and self.dev_expose_otp
            and self.email_provider == "console"
        )

    @property
    def sync_app_database_url(self) -> str:
        """Normalize SQLAlchemy psycopg URL for runtime pe_app connections."""
        return self.database_url

    @property
    def sync_migrator_database_url(self) -> str:
        """Normalize SQLAlchemy psycopg URL for pe_migrator Alembic/seed runs."""
        return self.migrator_database_url

    @property
    def qr_keys(self) -> list[QRKeyConfig]:
        """Parse configured QR key ring."""
        raw: list[dict[str, object]] = json.loads(self.qr_keys_json)
        return [QRKeyConfig.model_validate(item) for item in raw]

    @property
    def nonce_keys(self) -> list[NonceKeyConfig]:
        """Parse configured public scan-nonce key ring."""
        raw: list[dict[str, object]] = json.loads(self.nonce_keys_json)
        return [NonceKeyConfig.model_validate(item) for item in raw]

    @property
    def cdp_keys(self) -> list[CDPKeyConfig]:
        """Parse configured NeuralQR CDP embedding key ring."""
        raw: list[dict[str, object]] = json.loads(self.cdp_keys_json)
        return [CDPKeyConfig.model_validate(item) for item in raw]

    @property
    def hmac_peppers(self) -> dict[str, str]:
        """Parse configured keyed-HMAC peppers by domain purpose."""
        parsed: dict[str, str] = json.loads(self.hmac_peppers_json)
        return {str(k): str(v) for k, v in parsed.items()}

    @property
    def resolved_local_storage_dir(self) -> Path:
        """Return absolute path for local dev PDF storage."""
        path = Path(self.local_storage_dir)
        return path if path.is_absolute() else BACKEND_DIR / path


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton settings instance."""
    return Settings()

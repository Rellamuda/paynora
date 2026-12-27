import os
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

_ROOT_ENV = Path(__file__).resolve().parents[2] / ".env"
_BACKEND_ENV = Path(__file__).resolve().parents[1] / ".env"

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=[str(_ROOT_ENV), str(_BACKEND_ENV), ".env"],
        env_file_encoding="utf-8",
        extra="ignore",
    )
    APP_NAME: str = "SendMoni Global Financial Core"
    ENV: str = "development"
    PORT: int = 8000
    HOST: str = "0.0.0.0"

    # PostgreSQL Database
    POSTGRES_HOST: str = os.getenv("POSTGRES_HOST", "localhost")
    POSTGRES_PORT: int = int(os.getenv("POSTGRES_PORT", "5432"))
    POSTGRES_USER: str = os.getenv("POSTGRES_USER", "paynora_user")
    POSTGRES_PASSWORD: str = os.getenv("POSTGRES_PASSWORD", "paynora_password")
    POSTGRES_DB: str = os.getenv("POSTGRES_DB", "paynora_db")

    @property
    def DATABASE_URL(self) -> str:
        return f"postgresql://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"

    # Redis
    REDIS_HOST: str = os.getenv("REDIS_HOST", "localhost")
    REDIS_PORT: int = int(os.getenv("REDIS_PORT", "6379"))

    # Kafka
    KAFKA_BOOTSTRAP_SERVERS: str = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")

    # Security
    JWT_SECRET: str = os.getenv("JWT_SECRET", "super_secret_paynora_jwt_key_2026_dev")
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 43200  # 30 days for mobile app sessions

    # Payment Gateways (Smart Multi-Rail Engine - Loaded from Environment)
    PAYSTACK_SECRET_KEY: str = os.getenv("PAYSTACK_SECRET_KEY", "")
    PAYSTACK_PUBLIC_KEY: str = os.getenv("PAYSTACK_PUBLIC_KEY", "")
    FLW_SECRET_KEY: str = os.getenv("FLW_SECRET_KEY", "")
    FLW_PUBLIC_KEY: str = os.getenv("FLW_PUBLIC_KEY", "")
    FLW_ENCRYPTION_KEY: str = os.getenv("FLW_ENCRYPTION_KEY", "")
    FLW_WEBHOOK_HASH: str = os.getenv("FLW_WEBHOOK_HASH", "N7xKp9Qv2Lm8Rt4Yz6Hs1Wc5Jf3Bn0Dx8K")

    # Polaris Bank Open Banking (Vulte / SureGate via OnePipe v2 — T+0 NGN Virtual Accounts & Disbursements)
    POLARIS_API_KEY: str = os.getenv("POLARIS_API_KEY", "")
    POLARIS_SECRET_KEY: str = os.getenv("POLARIS_SECRET_KEY", "")
    POLARIS_BASE_URL: str = os.getenv("POLARIS_BASE_URL", "https://api.openbanking.vulte.ng")
    POLARIS_MOCK_MODE: str = os.getenv("POLARIS_MOCK_MODE", "Live")  # "Live" | "Inspect"
    POLARIS_APP_ID: str = os.getenv("POLARIS_APP_ID", "6b1671c41d160fb150d6d36a")
    POLARIS_ENABLED: bool = os.getenv("POLARIS_ENABLED", "false").strip().lower() in ("1", "true", "yes")

    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

    # Live mobile-network (HLR / MNP) lookup — detects the CURRENT network of ported numbers
    TERMII_API_KEY: str = os.getenv("TERMII_API_KEY", "")
    TERMII_BASE_URL: str = os.getenv("TERMII_BASE_URL", "https://api.ng.termii.com")
    TWILIO_ACCOUNT_SID: str = os.getenv("TWILIO_ACCOUNT_SID", "")
    TWILIO_AUTH_TOKEN: str = os.getenv("TWILIO_AUTH_TOKEN", "")

    # Live Biometric KYC & ID Verification (Didit v3)
    DIDIT_API_KEY: str = os.getenv("DIDIT_API_KEY", "")

    # VTpass Dedicated Nigerian VTU & Utility Bills Dispensing (Airtime, Data, Electricity)
    VTPASS_API_KEY: str = os.getenv("VTPASS_API_KEY", "")
    VTPASS_PUBLIC_KEY: str = os.getenv("VTPASS_PUBLIC_KEY", "")
    VTPASS_SECRET_KEY: str = os.getenv("VTPASS_SECRET_KEY", "")
    VTPASS_BASE_URL: str = os.getenv("VTPASS_BASE_URL", "")
    VTPASS_SANDBOX: bool = os.getenv("VTPASS_SANDBOX", "false").strip().lower() in ("1", "true", "yes")

    # Multi-App Webhook Forwarder (comma-separated URLs for Knot, JobHub, Properties & Autos)
    PAYSTACK_FORWARD_URLS: str = os.getenv("PAYSTACK_FORWARD_URLS", "")
    FLW_FORWARD_URLS: str = os.getenv("FLW_FORWARD_URLS", "")
    POLARIS_FORWARD_URLS: str = os.getenv("POLARIS_FORWARD_URLS", "")

settings = Settings()

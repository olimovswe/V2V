from urllib.parse import urlsplit

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import model_validator


class Settings(BaseSettings):
    app_name: str = "V2V AI Dubbing API"
    environment: str = "development"
    database_url: str = "sqlite+aiosqlite:///./v2v.db"
    redis_url: str = "redis://localhost:6379/0"
    gemini_api_key: str = ""
    secret_key: str = "development-only-secret-change-before-production"
    access_token_expire_minutes: int = 60
    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: str | None = None
    telegram_client_id: str | None = None
    telegram_client_secret: str | None = None
    telegram_bot_id: str | None = None
    telegram_redirect_uri: str | None = None
    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_redirect_uri: str | None = None
    gemini_model_text: str = "gemini-3.5-flash-lite"
    gemini_model_text_fallback: str = "gemini-3.6-flash"
    gemini_model_text_fallback_2: str = "gemini-3.8-flash"
    gemini_model_stt: str = "gemini-3.5-transcribe"
    gemini_model_tts: str = "gemini-3.8-flash-lite-tts"
    gemini_model_tts_fallback: str = "gemini-3.8-flash-tts"
    gemini_api_version: str = "v1beta"
    voice_storage_limit: int = 200
    basic_plan_minutes: int = 300
    premium_plan_minutes: int = 900
    free_plan_seconds: int = 600
    max_video_duration_sec: int = 900  # MVP v1: maksimal 15 daqiqa (900 soniya)
    max_upload_size_bytes: int = 1_000_000_000
    chunk_duration_sec: int = 20       # HLS segmentlari bilan mos audio bo'lak davomiyligi
    max_concurrent_chunks: int = 2     # Free Tier RPM limitiga urilmaslik uchun parallel bo'laklar limiti
    default_free_seconds: int = 600    # Yangi userga 10 daqiqa bepul kvota

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        populate_by_name=True,
    )

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        if self.environment == "production" and (
            self.secret_key == "development-only-secret-change-before-production"
            or len(self.secret_key) < 32
        ):
            raise ValueError("SECRET_KEY must be configured with at least 32 characters in production")
        if bool(self.bootstrap_admin_email) != bool(self.bootstrap_admin_password):
            raise ValueError("BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD must be set together")
        telegram_settings = (
            self.telegram_client_id,
            self.telegram_client_secret,
            self.telegram_redirect_uri,
        )
        if any(telegram_settings) and not all(telegram_settings):
            raise ValueError(
                "TELEGRAM_CLIENT_ID, TELEGRAM_CLIENT_SECRET, and TELEGRAM_REDIRECT_URI "
                "must be configured together"
            )
        if self.telegram_bot_id and not self.telegram_bot_id.isdecimal():
            raise ValueError("TELEGRAM_BOT_ID must contain only digits")
        if self.telegram_redirect_uri:
            redirect = urlsplit(self.telegram_redirect_uri)
            if (
                redirect.scheme not in {"http", "https"}
                or not redirect.netloc
                or redirect.path != "/api/v1/auth/telegram/callback"
                or redirect.query
                or redirect.fragment
                or redirect.username
                or redirect.password
            ):
                raise ValueError("TELEGRAM_REDIRECT_URI must be the exact Telegram callback URL")
            if self.environment == "production" and redirect.scheme != "https":
                raise ValueError("TELEGRAM_REDIRECT_URI must use HTTPS in production")
        google_settings = (
            self.google_client_id,
            self.google_client_secret,
            self.google_redirect_uri,
        )
        if any(google_settings) and not all(google_settings):
            raise ValueError(
                "GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, and GOOGLE_REDIRECT_URI "
                "must be configured together"
            )
        if self.google_redirect_uri:
            redirect = urlsplit(self.google_redirect_uri)
            if (
                redirect.scheme not in {"http", "https"}
                or not redirect.netloc
                or redirect.path not in {"", "/"}
                or redirect.query
                or redirect.fragment
                or redirect.username
                or redirect.password
            ):
                raise ValueError("GOOGLE_REDIRECT_URI must be the exact authorized root callback URL")
            if self.environment == "production" and redirect.scheme != "https":
                raise ValueError("GOOGLE_REDIRECT_URI must use HTTPS in production")
        return self

    @property
    def telegram_auth_enabled(self) -> bool:
        return all(
            (
                self.telegram_client_id,
                self.telegram_client_secret,
                self.telegram_bot_id,
                self.telegram_redirect_uri,
            )
        )

    @property
    def google_auth_enabled(self) -> bool:
        return all((self.google_client_id, self.google_client_secret, self.google_redirect_uri))


settings = Settings()

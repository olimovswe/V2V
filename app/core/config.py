from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "V2V AI Dubbing API"
    environment: str = "development"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/v2v"
    redis_url: str = "redis://localhost:6379/0"
    gemini_api_key: str = ""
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
    chunk_duration_sec: int = 45       # Har bir audio bo'lak 45 soniya
    max_concurrent_chunks: int = 2     # Free Tier RPM limitiga urilmaslik uchun parallel bo'laklar limiti
    default_free_seconds: int = 600    # Yangi userga 10 daqiqa bepul kvota

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
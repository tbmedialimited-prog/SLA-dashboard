"""Application configuration loaded from .env."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Mintsoft
    mintsoft_api_key: str = ""
    mintsoft_base_url: str = "https://api.mintsoft.co.uk"

    # DPD Local
    dpd_username: str = ""
    dpd_password: str = ""
    dpd_account_number: str = ""
    dpd_base_url: str = "https://api.dpdlocal.co.uk"

    # SLA
    warehouse_cutoff_hour: int = 13
    warehouse_cutoff_minute: int = 0
    dpd_delivery_sla_days: int = 1

    # Sync
    initial_backfill_days: int = 90
    sync_interval_minutes: int = 15

    # App
    database_url: str = "sqlite+aiosqlite:///./sla.db"
    app_port: int = 8000
    debug_api: bool = False


settings = Settings()

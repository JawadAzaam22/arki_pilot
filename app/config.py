from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")


    database_url: str = f"sqlite:///{(ROOT / 'agripilot.db').as_posix()}"
    device_api_key: str = "dev-device-key-change-me"
    cors_origins: str = "http://localhost:8501"
    data_dir: Path = ROOT / "data"
    gee_project: str = ""
    log_level: str = "INFO"


settings = Settings()

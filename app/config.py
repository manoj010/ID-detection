from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str = "mysql+pymysql://root:@127.0.0.1:3306/id_verify"
    client_api_key: str = ""
    admin_api_key: str = ""

    storage_dir: Path = ROOT / "storage"
    builtin_models_dir: Path = ROOT / "models"
    max_upload_mb: int = 10

    docshield_enabled: bool = True
    docshield_base_url: str = ""
    docshield_api_key: str = ""
    docshield_auth_header: str = "Authorization"
    docshield_auth_scheme: str = "Bearer"
    docshield_model: str = "docshield-7b"
    docshield_temperature: float = 0.2
    docshield_timeout: float = 120.0
    docshield_structured: bool = True

    docuguard_enabled: bool = True

    @property
    def uploads_dir(self) -> Path:
        return self.storage_dir / "uploads"

    @property
    def samples_dir(self) -> Path:
        return self.storage_dir / "samples"

    @property
    def trained_models_dir(self) -> Path:
        return self.storage_dir / "models"


@lru_cache
def get_settings() -> Settings:
    return Settings()

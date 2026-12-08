from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    database_url: str = "mysql+pymysql://root:@127.0.0.1:3306/id_verify"

    # Where the server listens. 127.0.0.1 = this computer only; 0.0.0.0 = the network.
    host: str = "127.0.0.1"
    port: int = 8100
    # Optional key for every /v1 route (X-API-Key header). Empty = no key.
    # The server will not listen beyond this computer without one unless ALLOW_OPEN_ACCESS=true.
    api_key: str = ""
    allow_open_access: bool = False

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

    # A trained model goes live on its own only if it clears these bars and beats the active one.
    # Otherwise it is saved inactive and an admin can still activate it by hand.
    min_activate_val_acc: float = 0.8
    min_activate_samples: int = 20

    # Perceptual-hash distance (0-64) at or below which two images count as the same document
    duplicate_max_distance: int = 6

    @field_validator("storage_dir", "builtin_models_dir")
    @classmethod
    def _inside_project(cls, v: Path) -> Path:
        """Relative paths are taken from the project folder, not from where the server was started."""
        return v if v.is_absolute() else (ROOT / v).resolve()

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

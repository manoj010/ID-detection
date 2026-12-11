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
    # The API needs a signed-in user or a key. false = open when API_KEY is empty (only for 127.0.0.1)
    login_required: bool = True

    storage_dir: Path = ROOT / "storage"
    builtin_models_dir: Path = ROOT / "models"
    signup_enabled: bool = True  # anyone can make an account; switch off under Settings
    max_upload_mb: int = 10
    # Documents one account (or a project's key) may send per minute, so nobody fills the queue. 0 = no limit
    checks_per_minute: int = 20
    # Plans (monthly allowance, trial end) and the per-minute limit. Off for now: access to a project means no limits.
    limits_enabled: bool = False
    retention_days: int = 0  # checks older than this are deleted with their images. 0 = keep them

    # Email (confirming a new address, forgotten passwords). Off until smtp_host and public_url are set.
    public_url: str = ""  # how people reach this server, e.g. https://verify.example.com
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_security: str = "starttls"  # starttls | ssl | none

    # Background checks (POST /v1/checks mode=async): parallel workers, and the key used to sign
    # callbacks (X-IDVerify-Signature: sha256=HMAC of the body). Empty secret = API_KEY.
    check_workers: int = 2
    webhook_secret: str = ""

    docshield_enabled: bool = True
    docshield_base_url: str = ""
    docshield_api_key: str = ""
    docshield_auth_header: str = "Authorization"
    docshield_auth_scheme: str = "Bearer"
    docshield_model: str = "docshield-7b"
    docshield_temperature: float = 0.0
    docshield_timeout: float = 300.0
    docshield_structured: bool = True
    # /health sends a tiny real request to DocShield at most this often
    docshield_probe_seconds: int = 300

    # Text reader (OCR): a second vision model that only transcribes the document, e.g. a Qwen VL on LM Studio.
    # Its fields are compared with DocShield's. Empty URL / key = use DocShield's.
    ocr_enabled: bool = False
    ocr_base_url: str = ""
    ocr_api_key: str = ""
    ocr_model: str = ""
    ocr_timeout: float = 120.0
    ocr_structured: bool = True
    # When the two readers disagree on a field: "ocr" or "docshield"
    ocr_prefer: str = "ocr"

    docuguard_enabled: bool = True

    # A trained model goes live on its own only if it clears these bars and beats the active one.
    # Otherwise it is saved inactive and an admin can still activate it by hand.
    min_activate_val_acc: float = 0.8
    min_activate_samples: int = 20

    # Perceptual-hash distance (0-64) at or below which two images count as the same document
    duplicate_max_distance: int = 6

    # Stage 3: faces (InsightFace). Model packs download on first use into face_models_dir.
    face_enabled: bool = True
    face_model: str = "buffalo_l"
    face_models_dir: Path | None = None  # default: STORAGE_DIR/insightface
    # 1024 finds the small, faded ghost photo on a National ID that 640 misses
    face_det_size: int = 1024
    face_det_thresh: float = 0.5
    # Cosine similarity below which a card's ghost photo does not match its main photo
    face_ghost_min_similarity: float = 0.05
    # Comparing a customer's documents (cosine similarity of the two photos)
    face_match_threshold: float = 0.35       # at or above: same person
    face_match_threshold_aged: float = 0.25  # same, when the photos are years apart
    face_large_age_gap_years: float = 10
    face_different_threshold: float = 0.12   # below: clearly a different person
    # At or above this, a face on another customer's document is reported
    face_other_customer_threshold: float = 0.5

    # Selfie check (docs/SELFIE.md): the anti-spoofing models, and the score at or above which a selfie counts as live
    liveness_enabled: bool = True
    liveness_threshold: float = 0.7

    @field_validator("storage_dir", "builtin_models_dir", "face_models_dir")
    @classmethod
    def _inside_project(cls, v: Path | None) -> Path | None:
        """Relative paths are taken from the project folder, not from where the server was started."""
        if v is None:
            return None
        return v if v.is_absolute() else (ROOT / v).resolve()

    @property
    def insightface_dir(self) -> Path:
        return self.face_models_dir or self.storage_dir / "insightface"

    @property
    def faces_dir(self) -> Path:
        return self.storage_dir / "faces"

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

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_id() -> str:
    return uuid.uuid4().hex


class Check(Base):
    """One document a customer (or the admin UI) sent for verification."""

    __tablename__ = "checks"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    external_ref: Mapped[str | None] = mapped_column(String(191), index=True)
    # Which profile (use case: kyc, insurance...) this check was made under. Customers are per profile.
    profile_id: Mapped[str | None] = mapped_column(String(32), index=True)
    profile_slug: Mapped[str | None] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(16), default="api")
    doc_type_hint: Mapped[str | None] = mapped_column(String(64))  # what the sender said (None: detect it)

    image_path: Mapped[str] = mapped_column(String(512))
    image_sha256: Mapped[str] = mapped_column(String(64), index=True)
    image_mime: Mapped[str] = mapped_column(String(32))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)

    verdict: Mapped[str] = mapped_column(String(32), index=True)
    flagged: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    flag_reasons: Mapped[list] = mapped_column(JSON, default=list)
    notes: Mapped[list] = mapped_column(JSON, default=list)
    docshield: Mapped[dict | None] = mapped_column(JSON)
    docshield_error: Mapped[str | None] = mapped_column(Text)
    docuguard: Mapped[dict | None] = mapped_column(JSON)
    docuguard_error: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    # Rule checks that need no training: duplicates, passport MRZ, field consistency
    rules: Mapped[dict | None] = mapped_column(JSON)
    # 64-bit perceptual hash (hex) to find the same document sent again
    phash: Mapped[str | None] = mapped_column(String(16), index=True)
    # Stage 3: the document photo's ArcFace embedding (512 float32) and a crop of it
    face_embedding: Mapped[bytes | None] = mapped_column(LargeBinary)
    face_crop_path: Mapped[str | None] = mapped_column(String(512))
    # Normalised citizenship number read from the document, to find it on other customers' documents
    citizenship_no: Mapped[str | None] = mapped_column(String(32), index=True)
    # processing -> done (background checks); error if processing itself crashed
    status: Mapped[str] = mapped_column(String(16), default="done", server_default="done", index=True)
    # Where to POST the result when a background check finishes
    callback_url: Mapped[str | None] = mapped_column(String(1024))
    callback_status: Mapped[str | None] = mapped_column(String(255))
    # Milliseconds per stage: docshield, docuguard, face, total
    timings: Mapped[dict | None] = mapped_column(JSON)

    review_status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    review_label: Mapped[str | None] = mapped_column(String(8))
    review_doc_type: Mapped[str | None] = mapped_column(String(64))
    review_fraud_type: Mapped[str | None] = mapped_column(String(64))
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[str | None] = mapped_column(String(191))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    # A user's review is training data only once the super admin agrees: pending, approved or rejected
    training_status: Mapped[str | None] = mapped_column(String(16), index=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    @property
    def doc_type(self) -> str | None:
        """The type this document was judged as: staff's label, else what the sender said, else what DocShield detected."""
        return self.review_doc_type or self.doc_type_hint or ((self.rules or {}).get("doc_type") or {}).get("type")


class TrainingSample(Base):
    """A labelled image for training. Comes from a staff review or an admin upload."""

    __tablename__ = "training_samples"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    doc_type: Mapped[str] = mapped_column(String(64))
    doc_slug: Mapped[str] = mapped_column(String(64), index=True)
    label: Mapped[str] = mapped_column(String(8), index=True)
    fraud_type: Mapped[str | None] = mapped_column(String(64))
    image_path: Mapped[str] = mapped_column(String(512))
    image_sha256: Mapped[str] = mapped_column(String(64), index=True)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(16), index=True)
    check_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("checks.id", ondelete="SET NULL"), unique=True
    )
    created_by: Mapped[str | None] = mapped_column(String(191))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TrainingRun(Base):
    __tablename__ = "training_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    status: Mapped[str] = mapped_column(String(16), default="running", index=True)
    stage: Mapped[str] = mapped_column(String(16))
    doc_type: Mapped[str | None] = mapped_column(String(64))
    arch: Mapped[str] = mapped_column(String(16))
    epochs: Mapped[int] = mapped_column(Integer)
    batch_size: Mapped[int] = mapped_column(Integer)
    learning_rate: Mapped[float] = mapped_column(Float)
    device: Mapped[str] = mapped_column(String(16))
    tasks_total: Mapped[int] = mapped_column(Integer, default=0)
    tasks_completed: Mapped[int] = mapped_column(Integer, default=0)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    current_task: Mapped[str | None] = mapped_column(String(191))
    history: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    started_by: Mapped[str | None] = mapped_column(String(191))
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class TrainedModel(Base):
    """One version of a trained model. At most one is active per (stage, doc_slug)."""

    __tablename__ = "trained_models"
    __table_args__ = (Index("ix_trained_models_slot", "stage", "doc_slug", "active"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    stage: Mapped[str] = mapped_column(String(16))
    doc_slug: Mapped[str | None] = mapped_column(String(64))
    doc_type: Mapped[str | None] = mapped_column(String(64))
    arch: Mapped[str] = mapped_column(String(16))
    path: Mapped[str] = mapped_column(String(512))
    label_map: Mapped[dict] = mapped_column(JSON)
    val_acc: Mapped[float] = mapped_column(Float)
    num_samples: Mapped[int] = mapped_column(Integer)
    run_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("training_runs.id", ondelete="SET NULL"))
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    # Why it was or was not made active after training
    activation_note: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Rule(Base):
    """An instruction for the checks, set by an admin (or shipped as a default).

    prompt: plain-language text added to what DocShield is asked ("names must be names").
    field:  a test on a field DocShield read from the document, run in code, so it is reliable
            ("no_placeholder" on every field). A failed test flags the check.
    """

    __tablename__ = "rules"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    # Set on the rules that ship with the app; those can be switched off or edited, not deleted
    builtin_key: Mapped[str | None] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(191))
    kind: Mapped[str] = mapped_column(String(8))
    # Empty = every document. "citizenship" covers citizenship_front and citizenship_back.
    doc_type: Mapped[str | None] = mapped_column(String(64), index=True)
    # prompt: the instruction. field: the message shown when the test fails.
    text: Mapped[str] = mapped_column(Text)
    # field rules: which field(s) (comma-separated, or "*" for all), the test, its argument, the severity
    field: Mapped[str | None] = mapped_column(String(191))
    op: Mapped[str | None] = mapped_column(String(24))
    pattern: Mapped[str | None] = mapped_column(String(255))
    severity: Mapped[str] = mapped_column(String(8), default="fail")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    # Set when a rule is created specifically for one API (profile); None = global rule.
    profile_id: Mapped[str | None] = mapped_column(String(32), index=True)
    created_by: Mapped[str | None] = mapped_column(String(191))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ConfidenceRule(Base):
    """Minimum confidence (percent) an engine needs for its "real" answer to be trusted on its own.
    Below it the check goes to staff review instead of being called likely real."""

    __tablename__ = "confidence_rules"

    module: Mapped[str] = mapped_column(String(16), primary_key=True)  # docshield | docuguard | face
    min_confidence: Mapped[float] = mapped_column(Float, default=80.0)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_by: Mapped[str | None] = mapped_column(String(191))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Setting(Base):
    """A setting changed in the web UI. It overrides the same name in .env / the environment."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_by: Mapped[str | None] = mapped_column(String(191))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Profile(Base):
    """A use case (kyc, insurance...) with its own settings. It stores only what differs from the
    defaults (overrides); everything else follows the global rules and settings."""

    __tablename__ = "profiles"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(191))
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    # The user who made it. None: the platform's own (only the super admin sees it)
    owner_id: Mapped[str | None] = mapped_column(String(32), index=True)
    overrides: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Template(Base):
    """No longer used (templates were removed). Kept so existing databases still match the models."""

    __tablename__ = "templates"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(191))
    overrides: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ProfileKey(Base):
    """An API key that belongs to one profile and the user who created it. Only its hash is kept; the key is shown once."""

    __tablename__ = "profile_keys"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    profile_id: Mapped[str] = mapped_column(String(32), ForeignKey("profiles.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(String(32), index=True)
    created_by: Mapped[str | None] = mapped_column(String(191))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    prefix: Mapped[str] = mapped_column(String(12))
    label: Mapped[str | None] = mapped_column(String(191))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime)


class ProfileAccess(Base):
    """Users granted access to use an API (profile) by a superadmin."""

    __tablename__ = "profile_access"

    profile_id: Mapped[str] = mapped_column(String(32), ForeignKey("profiles.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(8), default="owner", server_default="owner")  # owner | reviewer | viewer
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class User(Base):
    """A person who signs in to the admin UI. Callers of the API use keys instead."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(16), default="user")  # superadmin | user
    full_name: Mapped[str | None] = mapped_column(String(191))
    company: Mapped[str | None] = mapped_column(String(191))  # these three: from sign-up
    phone: Mapped[str | None] = mapped_column(String(32))
    industry: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # The plan as it was when assigned (editing a plan never changes existing users). None = no limit.
    plan_id: Mapped[str | None] = mapped_column(String(32))
    plan_name: Mapped[str | None] = mapped_column(String(191))
    monthly_checks: Mapped[int | None] = mapped_column(Integer)
    max_apis: Mapped[int | None] = mapped_column(Integer)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    verify_pending: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")  # email not confirmed yet
    selfie_access: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")  # the selfie module (superadmins always)


class Plan(Base):
    """Limits the super admin gives to users. Empty = no limit."""

    __tablename__ = "plans"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(191), unique=True)
    monthly_checks: Mapped[int | None] = mapped_column(Integer)
    max_apis: Mapped[int | None] = mapped_column(Integer)
    trial_days: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ApiRequest(Base):
    """One call that asked for a check, accepted or refused. Usage limits count these, so deleting a
    check does not give the allowance back."""

    __tablename__ = "api_requests"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner_id: Mapped[str | None] = mapped_column(String(32), index=True)
    profile_id: Mapped[str | None] = mapped_column(String(32), index=True)
    profile_slug: Mapped[str | None] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(8))  # key | ui
    units: Mapped[int] = mapped_column(Integer, default=0)  # documents accepted
    status_code: Mapped[int] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class UserSession(Base):
    __tablename__ = "user_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class AuditEvent(Base):
    """One change someone made (app/services/audit.py)."""

    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(191))
    action: Mapped[str] = mapped_column(String(64))
    target: Mapped[str] = mapped_column(String(191), default="")
    detail: Mapped[dict | None] = mapped_column(JSON)
    address: Mapped[str | None] = mapped_column(String(64))


class EmailToken(Base):
    """A one-use link sent by email: confirm the address, or reset the password."""

    __tablename__ = "email_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(8))  # verify | reset
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class SelfieSession(Base):
    """A one-time link on which a person takes a live selfie, alone or against their ID (docs/SELFIE.md)."""

    __tablename__ = "selfie_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)  # the link itself is not kept
    profile_id: Mapped[str] = mapped_column(String(32), index=True)
    user_id: Mapped[str | None] = mapped_column(String(32))  # who the checks are billed to
    source: Mapped[str] = mapped_column(String(16))
    mode: Mapped[str] = mapped_column(String(8))  # selfie | verify
    external_ref: Mapped[str] = mapped_column(String(191))
    id_doc_type: Mapped[str | None] = mapped_column(String(64))
    challenge: Mapped[str] = mapped_column(String(8))  # left | right
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | submitting | submitted | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    liveness: Mapped[dict | None] = mapped_column(JSON)
    selfie_check_id: Mapped[str | None] = mapped_column(String(32), index=True)
    id_check_id: Mapped[str | None] = mapped_column(String(32))
    callback_url: Mapped[str | None] = mapped_column(String(2048))
    callback_status: Mapped[str | None] = mapped_column(String(255))
    return_url: Mapped[str | None] = mapped_column(String(2048))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

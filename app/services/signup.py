"""Public sign-up, the way LianInbox does it: the account, a short trial on the first plan, and a place to start
working (here a project of their own)."""

import re
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Plan, Profile, User, utcnow
from app.services import profiles, usage
from app.services import users

TRIAL_DAYS = 7  # whatever the plan's own length says, as in LianInbox
# only made when no plan exists yet; the superadmin can change it afterwards
FIRST_PLAN = {"name": "Free trial", "monthly_checks": 100, "max_apis": 1, "trial_days": TRIAL_DAYS}

INDUSTRIES = [
    "Retail & E-commerce", "Healthcare", "Finance & Banking", "Insurance", "Education", "Travel & Hospitality",
    "Real Estate", "Technology & SaaS", "Telecommunications", "Logistics & Transportation", "Manufacturing",
    "Media & Entertainment", "Government & Public Sector", "Non-profit", "Other",
]
TEMPLATE_FOR = {"Insurance": "insurance", "Finance & Banking": "kyc"}  # others start from the platform defaults

_EMAIL = re.compile(r"^[a-z0-9._-]+@[a-z0-9-]+(\.[a-z0-9-]+)+$")


def is_signed_up(user: User | None) -> bool:
    """Made their own account (only sign-up records an industry), so not someone the administrator vouches for."""
    return bool(user and user.role != "superadmin" and user.industry)


def register(db: Session, *, email: str, password: str, full_name: str, company: str, phone: str, industry: str) -> User:
    """Raises ValueError with a message for the person signing up."""
    email, full_name, company, phone = email.strip().lower(), full_name.strip(), company.strip(), phone.strip()
    if not _EMAIL.match(email):
        raise ValueError("Enter a valid email address.")
    if not full_name or not company:
        raise ValueError("Enter your name and your company.")
    if not 6 <= len(re.sub(r"\D", "", phone)) <= 15 or not re.fullmatch(r"[0-9+() -]+", phone):
        raise ValueError("Enter a phone number, with the country code (for example +977 9800000000).")
    if industry not in INDUSTRIES:
        raise ValueError("Pick your industry.")
    user = users.create(db, email, password, "user", full_name)
    user.company, user.phone, user.industry = company[:191], phone[:32], industry

    plan = db.scalars(select(Plan).order_by(Plan.created_at).limit(1)).first()
    if plan is None:  # an account with no plan would have no limits at all
        plan = Plan(**FIRST_PLAN)
        db.add(plan)
        db.flush()
    usage.assign(user, plan)
    user.expires_at = utcnow() + timedelta(days=TRIAL_DAYS)

    # a name in Devanagari has no latin slug
    slug = re.sub(r"[^a-z0-9]+", "-", company.lower()).strip("-")[:40] or "project"
    template = profiles.template_by_slug(db, TEMPLATE_FOR.get(industry))
    project = Profile(slug=profiles.free_slug(db, slug, email.split("@")[0]), name=company[:191], is_default=False,
                      overrides=profiles.copy_of(db, template) if template else {})
    db.add(project)
    db.flush()
    profiles.set_access(db, project, [user.id])
    db.commit()
    return user

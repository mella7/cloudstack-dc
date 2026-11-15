"""Which CloudStack credentials a job runs with.

In per_user mode the portal's admin key does exactly one thing: create a
CloudStack account for a portal user the first time they deploy. From then
on Terraform and every API call for that user's projects run with that
user's own key. A bug in the portal's ownership checks therefore cannot
reach another student's machines, because CloudStack itself refuses.

The alternative, one powerful key that acts for everyone, is the
over-privileged pipeline identity pattern, and it is still available as
IDENTITY_MODE=shared for single-tenant labs.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from . import audit, cloudstack, policy
from .config import Settings, get_settings
from .models import User
from .security import seal, unseal
from .terraform import Credentials


def admin_credentials(s: Settings) -> Credentials:
    return Credentials(s.cloudstack_api_url, s.cloudstack_api_key, s.cloudstack_secret_key)


def credentials_for(db: Session, user: User) -> Credentials:
    s = get_settings()
    if s.identity_mode == "shared":
        return admin_credentials(s)
    if not user.cs_api_key:
        provision(db, user)
    return Credentials(s.cloudstack_api_url, user.cs_api_key, unseal(user.cs_secret_enc))


def provision(db: Session, user: User) -> None:
    s = get_settings()
    admin = cloudstack.build(admin_credentials(s), s)
    created = admin.ensure_account(user.username, policy.quota_for(user.role))
    user.cs_account = created["account"]
    user.cs_api_key = created["api_key"]
    user.cs_secret_enc = seal(created["secret_key"])
    user.cs_password_enc = seal(created["password"])
    audit.record(db, "system", "identity.provisioned", account=created["account"], user=user.username)
    db.commit()


def secrets_of(user: User) -> tuple[str, ...]:
    """Everything that must never appear in a stored log line for this user."""
    s = get_settings()
    values = [s.cloudstack_api_key, s.cloudstack_secret_key, user.cs_api_key]
    if user.cs_secret_enc:
        values.append(unseal(user.cs_secret_enc))
    if user.cs_password_enc:
        values.append(unseal(user.cs_password_enc))
    return tuple(v for v in values if v)

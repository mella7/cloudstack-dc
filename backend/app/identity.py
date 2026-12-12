"""Which cloud credentials a job runs with.

In per_user mode a cloud's admin key does exactly one thing: create an
account on that cloud for a portal user the first time they deploy there.
From then on Terraform and every API call for that user's projects run with
that user's own key. A bug in the portal's ownership checks therefore cannot
reach another user's machines, because CloudStack itself refuses.

The alternative, one powerful key that acts for everyone, is the
over-privileged pipeline identity pattern, and it is still available as
IDENTITY_MODE=shared for single-tenant setups.

The primary cloud keeps its per-user keys on the users table, as before
2.1. Clouds connected in the UI keep them in cloud_accounts.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import audit, clouds, cloudstack, policy
from .config import Settings, get_settings
from .models import Cloud, CloudAccount, User
from .security import seal, unseal
from .terraform import Credentials


def admin_credentials(s: Settings) -> Credentials:
    return Credentials(s.cloudstack_api_url, s.cloudstack_api_key, s.cloudstack_secret_key)


def _primary(cloud: Cloud | None) -> bool:
    return cloud is None or cloud.builtin


def _account(db: Session, user: User, cloud: Cloud) -> CloudAccount | None:
    return db.scalars(
        select(CloudAccount).where(CloudAccount.cloud_id == cloud.id, CloudAccount.username == user.username)
    ).first()


def credentials_for(db: Session, user: User, cloud: Cloud | None = None) -> Credentials:
    if get_settings().identity_mode == "shared":
        return clouds.admin_credentials(cloud)
    if _primary(cloud):
        s = get_settings()
        if not user.cs_api_key:
            provision(db, user)
        return Credentials(s.cloudstack_api_url, user.cs_api_key, unseal(user.cs_secret_enc))
    account = _account(db, user, cloud) or provision(db, user, cloud)
    return Credentials(cloud.endpoint, account.api_key, unseal(account.secret_enc))


def provision(db: Session, user: User, cloud: Cloud | None = None) -> CloudAccount | None:
    s = clouds.settings_for(cloud)
    admin = cloudstack.build(admin_credentials(s), s)
    created = admin.ensure_account(user.username, policy.quota_for(user.role))
    where = "primary" if _primary(cloud) else cloud.name
    audit.record(db, "system", "identity.provisioned", account=created["account"], user=user.username, cloud=where)
    if _primary(cloud):
        user.cs_account = created["account"]
        user.cs_api_key = created["api_key"]
        user.cs_secret_enc = seal(created["secret_key"])
        user.cs_password_enc = seal(created["password"])
        db.commit()
        return None
    account = CloudAccount(
        cloud_id=cloud.id,
        username=user.username,
        account=created["account"],
        api_key=created["api_key"],
        secret_enc=seal(created["secret_key"]),
        password_enc=seal(created["password"]),
    )
    db.add(account)
    db.commit()
    return account


def console_login(db: Session, user: User, cloud: Cloud | None = None) -> tuple[str, str]:
    """Account name and password for the console, which needs a session."""
    if _primary(cloud):
        return user.cs_account, unseal(user.cs_password_enc)
    account = _account(db, user, cloud)
    return (account.account, unseal(account.password_enc)) if account else ("", "")


def secrets_of(db: Session, user: User, cloud: Cloud | None = None) -> tuple[str, ...]:
    """Everything that must never appear in a stored log line for this job."""
    s = get_settings()
    values = [s.cloudstack_api_key, s.cloudstack_secret_key, user.cs_api_key]
    if user.cs_secret_enc:
        values.append(unseal(user.cs_secret_enc))
    if user.cs_password_enc:
        values.append(unseal(user.cs_password_enc))
    if not _primary(cloud):
        values.extend(clouds.secrets(cloud).values())
        account = _account(db, user, cloud)
        if account:
            values.extend([account.api_key, unseal(account.secret_enc), unseal(account.password_enc)])
    return tuple(v for v in values if v)

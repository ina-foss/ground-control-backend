"""seed local roles and default admin assignments

Local-only bootstrap. When — and only when — the application runs on a local
environment (``GC_ENVIRONMENT`` set to one of :data:`LOCAL_ENVIRONMENTS`), this
migration:

* inserts every permission declared by :class:`Permission` into the ``role``
  table (the application stores permissions as role names),
* ensures the default local admin user exists,
* grants that admin ``ground-control:project:admin`` and
  ``ground-control:access-control:manage``.

Every statement is idempotent (``ON CONFLICT DO NOTHING``), so re-running the
migration or restarting the local application never fails. On test, staging and
production the migration is a no-op: nothing is created and nothing is granted.

Revision ID: 14e6c3d87e03
Revises: c318404915cf
Create Date: 2026-09-07 13:59:30.978677

"""

import logging
import os
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from ina_ground_control.constants.roles import Permission, role_description_key

# revision identifiers, used by Alembic.
revision: str = "14e6c3d87e03"
down_revision: Union[str, None] = "c318404915cf"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")

# Environment names considered "local" (developer workstation / docker-compose).
# The bootstrap only runs when ``GC_ENVIRONMENT`` explicitly names one of them,
# so a deployment that does not set the variable is never seeded.
LOCAL_ENVIRONMENTS: frozenset[str] = frozenset({"local"})

# Default local admin, overridable with ``GC_LOCAL_ADMIN_EMAIL``.
DEFAULT_LOCAL_ADMIN_EMAIL = "admin@localhost.com"

# Roles granted to the default local admin user.
ADMIN_ROLES: tuple[Permission, ...] = (
    Permission.ADMIN_PROJECT,
    Permission.ACCESS_CONTROL,
)

# Stamped on the rows created here so that downgrade() only removes what this
# migration added, and never a grant made by a human or by the JWT role sync.
SEED_MARKER = "alembic:local-bootstrap"

# Historical description written by this migration before per-role i18n keys
# existed. Kept so a later migration can identify and backfill the rows it
# seeded, without touching a description a human has since customized.
SEED_DESCRIPTION = "Application permission seeded for local development"


def upgrade() -> None:
    """Seed roles and the default admin grants — local environments only."""
    if not _is_local("upgrade"):
        return

    bind = op.get_bind()
    admin_email = _local_admin_email()

    _seed_roles(bind)
    _ensure_local_admin(bind, admin_email)
    _grant_admin_roles(bind, admin_email)

    logger.info(
        "Local bootstrap: %s granted %s",
        admin_email,
        ", ".join(role.value for role in ADMIN_ROLES),
    )


def downgrade() -> None:
    """Remove the local grants and the unused seeded roles — local only."""
    if not _is_local("downgrade"):
        return

    bind = op.get_bind()

    # 1. Drop only the grants created by this migration.
    bind.execute(
        sa.text("DELETE FROM user_role WHERE assigned_by = :marker"),
        {"marker": SEED_MARKER},
    )

    # 2. Drop the seeded roles that nobody uses. A seeded role still referenced
    #    by a user_role row (granted through the API or the JWT sync) is kept so
    #    the downgrade cannot break an existing assignment.
    bind.execute(
        sa.text(
            """
            DELETE FROM role
            WHERE name = ANY(:names)
              AND NOT EXISTS (
                  SELECT 1 FROM user_role WHERE user_role.role_id = role.id
              )
            """
        ),
        {"names": [permission.value for permission in Permission]},
    )

    # The default admin user row itself is intentionally left in place: it is
    # also created by the regular Keycloak login flow, and deleting it would
    # cascade into the projects and annotations owned locally by that user.


def _is_local(operation: str) -> bool:
    """Return ``True`` on a local environment, logging the skipped ``operation``.

    The environment is read from ``GC_ENVIRONMENT`` (already loaded from
    ``.env.local`` by the Alembic env script). Anything that is not explicitly
    listed in :data:`LOCAL_ENVIRONMENTS` — including an unset variable — is
    treated as non-local.
    """
    environment = os.getenv("GC_ENVIRONMENT", "")
    if environment.strip().lower() in LOCAL_ENVIRONMENTS:
        return True
    logger.info(
        "Skipping local role bootstrap %s: GC_ENVIRONMENT=%r is not a local environment",
        operation,
        environment,
    )
    return False


def _local_admin_email() -> str:
    """Return the email of the local admin user to bootstrap."""
    return os.getenv("GC_LOCAL_ADMIN_EMAIL") or DEFAULT_LOCAL_ADMIN_EMAIL


def _seed_roles(bind: sa.engine.Connection) -> None:
    """Insert every application permission as a role, skipping existing ones."""
    bind.execute(
        sa.text(
            """
            INSERT INTO role (name, description, created_at, updated_at)
            VALUES (:name, :description, now(), now())
            ON CONFLICT (name) DO NOTHING
            """
        ),
        [
            {
                "name": permission.value,
                "description": role_description_key(permission.value),
            }
            for permission in Permission
        ],
    )


def _ensure_local_admin(bind: sa.engine.Connection, email: str) -> None:
    """Create the default local admin user if it does not exist yet."""
    bind.execute(
        sa.text(
            """
            INSERT INTO "user" (email, firstname, lastname, is_active,
                                created_at, updated_at)
            VALUES (:email, 'Admin', 'Administrator', true, now(), now())
            ON CONFLICT (email) DO NOTHING
            """
        ),
        {"email": email},
    )


def _grant_admin_roles(bind: sa.engine.Connection, email: str) -> None:
    """Grant :data:`ADMIN_ROLES` to ``email`` without duplicating assignments."""
    bind.execute(
        sa.text(
            """
            INSERT INTO user_role (user_email, role_id, assigned_at, assigned_by)
            SELECT :email, role.id, now(), :marker
            FROM role
            WHERE role.name = :name
            ON CONFLICT (user_email, role_id) DO NOTHING
            """
        ),
        [
            {"email": email, "marker": SEED_MARKER, "name": role.value}
            for role in ADMIN_ROLES
        ],
    )

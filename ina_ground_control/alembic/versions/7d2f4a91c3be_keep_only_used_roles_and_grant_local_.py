"""add the used roles and grant them to the local admin

Local-only bootstrap. When — and only when — the application runs on a local
environment (``GC_ENVIRONMENT`` set to one of :data:`LOCAL_ENVIRONMENTS`), this
migration:

* inserts :data:`USED_ROLES` (skipping the ones that already exist),
* ensures the local admin user :data:`LOCAL_ADMIN_EMAIL` exists,
* grants it all of :data:`USED_ROLES`.

No other role is touched. Every statement is idempotent. On test, staging and
production the migration is a no-op: nothing is created or granted.

Revision ID: 7d2f4a91c3be
Revises: 150a78a5a82a
Create Date: 2026-11-05 00:00:00.000000

"""

import logging
import os
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from ina_ground_control.constants.roles import role_description_key

# revision identifiers, used by Alembic.
revision: str = "7d2f4a91c3be"
down_revision: Union[str, None] = "150a78a5a82a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")

LOCAL_ENVIRONMENTS: frozenset[str] = frozenset({"local"})

LOCAL_ADMIN_EMAIL = "admin@localhost.com"

# Stamped on the grants created here so that downgrade() only removes those.
SEED_MARKER = "alembic:local-used-roles"

# Written as literals: a migration must not change when the enum evolves.
USED_ROLES: tuple[str, ...] = (
    # Project
    "ground-control:project:read_all",
    "ground-control:project:create",
    "ground-control:project:delete",
    "ground-control:project:finish",
    "ground-control:project:archive",
    "ground-control:project:unarchive",
    "ground-control:project:update",
    # Task
    "ground-control:task:create",
    "ground-control:task:delete",
    "ground-control:task:activate",
    "ground-control:task:update_expiration_date",
    # Plugin
    "ground-control:plugin:create",
    "ground-control:plugin:read_all",
    # Annotation
    "ground-control:annotation:review",
    # Manage roles
    "ground-control:access-control:manage",
)


def upgrade() -> None:
    """Add the used roles and grant them to the local admin — local only."""
    if not _is_local("upgrade"):
        return

    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            INSERT INTO role (name, description, created_at, updated_at)
            VALUES (:name, :description, now(), now())
            ON CONFLICT (name) DO NOTHING
            """
        ),
        [
            {"name": name, "description": role_description_key(name)}
            for name in USED_ROLES
        ],
    )
    bind.execute(
        sa.text(
            """
            INSERT INTO "user" (email, firstname, lastname, is_active,
                                created_at, updated_at)
            VALUES (:email, 'Admin', 'Administrator', true, now(), now())
            ON CONFLICT (email) DO NOTHING
            """
        ),
        {"email": LOCAL_ADMIN_EMAIL},
    )
    bind.execute(
        sa.text(
            """
            INSERT INTO user_role (user_email, role_id, assigned_at, assigned_by)
            SELECT :email, role.id, now(), :marker
            FROM role
            WHERE role.name = ANY(:names)
            ON CONFLICT (user_email, role_id) DO NOTHING
            """
        ),
        {"email": LOCAL_ADMIN_EMAIL, "marker": SEED_MARKER, "names": list(USED_ROLES)},
    )

    logger.info(
        "Local bootstrap: %s granted %d roles", LOCAL_ADMIN_EMAIL, len(USED_ROLES)
    )


def downgrade() -> None:
    """Remove the grants made here — local only.

    The roles themselves are kept: they may predate this migration.
    """
    if not _is_local("downgrade"):
        return

    op.get_bind().execute(
        sa.text("DELETE FROM user_role WHERE assigned_by = :marker"),
        {"marker": SEED_MARKER},
    )


def _is_local(operation: str) -> bool:
    """Return ``True`` on a local environment, logging the skipped ``operation``."""
    environment = os.getenv("GC_ENVIRONMENT", "")
    if environment.strip().lower() in LOCAL_ENVIRONMENTS:
        return True
    logger.info(
        "Skipping used roles bootstrap %s: GC_ENVIRONMENT=%r is not a local environment",
        operation,
        environment,
    )
    return False

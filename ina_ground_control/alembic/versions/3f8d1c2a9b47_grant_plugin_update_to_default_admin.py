"""grant the ground-control:plugin:update role to the default admin

``PUT /plugins/{id}`` checks ``ground-control:plugin:update``. The seed
migration now lists it in its ``ADMIN_ROLES``, but databases where the seed
already ran never got the grant. This migration makes sure the role exists and
grants it to the default admin.

Every statement is idempotent (``ON CONFLICT DO NOTHING``). It runs in every
environment, like the seed migration.

Revision ID: 3f8d1c2a9b47
Revises: e2b9c4f1a6d3
Create Date: 2026-12-01 00:00:00.000000

"""

import os
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3f8d1c2a9b47"
down_revision: Union[str, None] = "e2b9c4f1a6d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Written as literals: a migration must not change when the enum evolves.
ROLE_NAME = "ground-control:plugin:update"
ROLE_DESCRIPTION = "roles.plugin.update.description"

# Same default admin and marker as the seed migration (14e6c3d87e03).
DEFAULT_LOCAL_ADMIN_EMAIL = "admin@localhost.com"
SEED_MARKER = "alembic:local-bootstrap"


def _admin_email() -> str:
    """Return the email of the default admin user."""
    return os.getenv("GC_LOCAL_ADMIN_EMAIL") or DEFAULT_LOCAL_ADMIN_EMAIL


def upgrade() -> None:
    """Ensure the plugin update role exists and grant it to the default admin."""
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            INSERT INTO role (name, description, created_at, updated_at)
            VALUES (:name, :description, now(), now())
            ON CONFLICT (name) DO NOTHING
            """
        ),
        {"name": ROLE_NAME, "description": ROLE_DESCRIPTION},
    )
    bind.execute(
        sa.text(
            """
            INSERT INTO user_role (user_email, role_id, assigned_at, assigned_by)
            SELECT "user".email, role.id, now(), :marker
            FROM role, "user"
            WHERE role.name = :name AND "user".email = :email
            ON CONFLICT (user_email, role_id) DO NOTHING
            """
        ),
        {"email": _admin_email(), "marker": SEED_MARKER, "name": ROLE_NAME},
    )


def downgrade() -> None:
    """Remove the grant made by this migration. The role itself is kept."""
    op.get_bind().execute(
        sa.text(
            """
            DELETE FROM user_role
            USING role
            WHERE user_role.role_id = role.id
              AND role.name = :name
              AND user_role.user_email = :email
              AND user_role.assigned_by = :marker
            """
        ),
        {"email": _admin_email(), "marker": SEED_MARKER, "name": ROLE_NAME},
    )

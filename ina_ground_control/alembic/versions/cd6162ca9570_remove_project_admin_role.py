"""remove the ground-control:project:admin role

The ``ground-control:project:admin`` permission no longer exists: listing every
project with all its steps and tasks is now granted by
``ground-control:project:read_all``. This migration deletes the role and every
user's grant on it.

Unlike the local bootstrap migrations, it runs in every environment: the role
may have been created by the Keycloak JWT role sync anywhere.

Revision ID: cd6162ca9570
Revises: 7d2f4a91c3be
Create Date: 2026-11-10 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "cd6162ca9570"
down_revision: Union[str, None] = "7d2f4a91c3be"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Written as literals: the permission was removed from the enum.
REMOVED_ROLE = "ground-control:project:admin"
REMOVED_ROLE_DESCRIPTION = "roles.project.admin.description"


def upgrade() -> None:
    """Delete the project admin role and the grants on it."""
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            DELETE FROM user_role
            USING role
            WHERE user_role.role_id = role.id AND role.name = :name
            """
        ),
        {"name": REMOVED_ROLE},
    )
    bind.execute(sa.text("DELETE FROM role WHERE name = :name"), {"name": REMOVED_ROLE})


def downgrade() -> None:
    """Restore the project admin role. The grants users held on it are not restored."""
    op.get_bind().execute(
        sa.text(
            """
            INSERT INTO role (name, description, created_at, updated_at)
            VALUES (:name, :description, now(), now())
            ON CONFLICT (name) DO NOTHING
            """
        ),
        {"name": REMOVED_ROLE, "description": REMOVED_ROLE_DESCRIPTION},
    )

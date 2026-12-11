"""remove the ground-control:plugin:read_all role

No endpoint checks ``ground-control:plugin:read_all`` any more: listing a
step's plugins is open to every authenticated user, like reading a single
plugin. The constant stays in :class:`Permission`. This migration deletes the
role and every user's grant on it.

It runs in every environment: the role may have been created by the Keycloak
JWT role sync anywhere.

Revision ID: e2b9c4f1a6d3
Revises: a7f44c8c85ba
Create Date: 2026-11-26 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e2b9c4f1a6d3"
down_revision: Union[str, None] = "a7f44c8c85ba"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Written as literals: a migration must not change when the enum evolves.
REMOVED_ROLE = "ground-control:plugin:read_all"
REMOVED_ROLE_DESCRIPTION = "roles.plugin.read_all.description"


def upgrade() -> None:
    """Delete the plugin read_all role and the grants on it."""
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
    """Restore the plugin read_all role. The grants users held on it are not restored."""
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

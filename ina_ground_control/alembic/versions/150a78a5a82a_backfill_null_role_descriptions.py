"""backfill null role descriptions created by the JWT role sync

Most ``role`` rows are not created by the local seed migration but by the
Keycloak JWT sync (``UserRepository._sync_prefixed_jwt_roles``), which used to
insert a bare ``Role(name=role_name)`` with no ``description`` at all. That
code path now sets ``description`` to the i18n key produced by
:func:`ina_ground_control.constants.roles.role_description_key`, but rows it
already created are stuck with ``description IS NULL``.

Unlike ``14e6c3d87e03`` / ``c59ff3d4c4e2``, this backfill runs in every
environment: the JWT sync bug it fixes is not local-only. Only rows whose
``name`` matches a known ``Permission`` value and whose ``description`` is
still null or empty are touched, so a description an admin deliberately left
blank on a custom role is never overwritten.

Revision ID: 150a78a5a82a
Revises: c59ff3d4c4e2
Create Date: 2026-10-28 00:00:00.000000

"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from ina_ground_control.constants.roles import Permission, role_description_key

# revision identifiers, used by Alembic.
revision: str = "150a78a5a82a"
down_revision: Union[str, None] = "c59ff3d4c4e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Fill in the i18n description key for permission roles left null."""
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            UPDATE role
            SET description = :description, updated_at = now()
            WHERE name = :name AND (description IS NULL OR description = '')
            """
        ),
        [
            {"name": permission.value, "description": role_description_key(permission.value)}
            for permission in Permission
        ],
    )


def downgrade() -> None:
    """Clear the description this migration set, restoring the null state."""
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            UPDATE role
            SET description = NULL, updated_at = now()
            WHERE name = :name AND description = :description
            """
        ),
        [
            {"name": permission.value, "description": role_description_key(permission.value)}
            for permission in Permission
        ],
    )

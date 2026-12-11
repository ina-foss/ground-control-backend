"""backfill role descriptions with i18n keys

Local-only backfill. The ``14e6c3d87e03`` seed migration used to write the
same generic sentence ("Application permission seeded for local
development") as the ``description`` of every seeded role. The back-end now
treats ``role.description`` as an i18n translation key resolved by the
front-end, never as display text, so this migration replaces that generic
sentence with the per-role key produced by
:func:`ina_ground_control.constants.roles.role_description_key`.

Only rows that still hold the generic sentence are touched, so a description
a human has since customized through the roles API is left untouched. Like
``14e6c3d87e03``, this is a no-op outside local environments.

Revision ID: c59ff3d4c4e2
Revises: 7163176e6a15
Create Date: 2026-10-28 00:00:00.000000

"""

import logging
import os
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from ina_ground_control.constants.roles import Permission, role_description_key

# revision identifiers, used by Alembic.
revision: str = "c59ff3d4c4e2"
down_revision: Union[str, None] = "7163176e6a15"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")

LOCAL_ENVIRONMENTS: frozenset[str] = frozenset({"local"})

# Must match the historical constant of the same name in 14e6c3d87e03.
SEED_DESCRIPTION = "Application permission seeded for local development"


def upgrade() -> None:
    """Replace the generic seeded description with a per-role i18n key."""
    if not _is_local("upgrade"):
        return

    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            UPDATE role
            SET description = :description, updated_at = now()
            WHERE name = :name AND description = :seed_description
            """
        ),
        [
            {
                "name": permission.value,
                "description": role_description_key(permission.value),
                "seed_description": SEED_DESCRIPTION,
            }
            for permission in Permission
        ],
    )


def downgrade() -> None:
    """Restore the generic seeded description on rows this migration touched."""
    if not _is_local("downgrade"):
        return

    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            UPDATE role
            SET description = :seed_description, updated_at = now()
            WHERE name = :name AND description = :description
            """
        ),
        [
            {
                "name": permission.value,
                "description": role_description_key(permission.value),
                "seed_description": SEED_DESCRIPTION,
            }
            for permission in Permission
        ],
    )


def _is_local(operation: str) -> bool:
    """Return ``True`` on a local environment, logging the skipped ``operation``."""
    environment = os.getenv("GC_ENVIRONMENT", "")
    if environment.strip().lower() in LOCAL_ENVIRONMENTS:
        return True
    logger.info(
        "Skipping role description backfill %s: GC_ENVIRONMENT=%r is not a local environment",
        operation,
        environment,
    )
    return False

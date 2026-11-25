"""remove the roles no endpoint checks

The seed migration inserts every :class:`Permission` into the ``role`` table,
so the roles screen lists permissions that no endpoint ever checks. This
migration deletes :data:`UNUSED_ROLES`, leaving only the roles the application
actually enforces (the default admin roles plus ``step:delete``,
``plugin:update`` and ``plugin:delete``).

A role still granted to a user (through the API or the Keycloak JWT role sync)
is kept, so an existing assignment is never broken. It runs in every
environment, like the seed migration.

Revision ID: a7f44c8c85ba
Revises: c759380412d8
Create Date: 2026-11-24 11:25:18.674392

"""

import logging
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from ina_ground_control.constants.roles import role_description_key

# revision identifiers, used by Alembic.
revision: str = "a7f44c8c85ba"
down_revision: Union[str, None] = "c759380412d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("alembic.runtime.migration")

# Written as literals: a migration must not change when the enum evolves.
UNUSED_ROLES: tuple[str, ...] = (
    # Annotation
    "ground-control:annotation:create",
    "ground-control:annotation:finish_annotation",
    "ground-control:annotation:get_annotations_by_id",
    "ground-control:annotation:update_annotation_result",
    # Media
    "ground-control:media:create",
    "ground-control:media:delete",
    "ground-control:media:read",
    "ground-control:media:read_all",
    "ground-control:media:update",
    # Plugin
    "ground-control:plugin:read",
    "ground-control:plugin:search_plugins",
    # Project
    "ground-control:project:read",
    # Resource
    "ground-control:resource:get_transcription",
    # Step
    "ground-control:step:create",
    "ground-control:step:read",
    "ground-control:step:read_all",
    "ground-control:step:update",
    # Tag
    "ground-control:tag:delete",
    "ground-control:tag:read",
    "ground-control:tag:read_all",
    "ground-control:tag:update",
    # Task
    "ground-control:task:read",
    "ground-control:task:task_inject",
    "ground-control:task:update",
    # Task comment
    "ground-control:taskComment:create_task_comment",
    "ground-control:taskComment:delete_task_comment",
    "ground-control:taskComment:read_task_comment",
    "ground-control:taskComment:read_task_comments",
    "ground-control:taskComment:read_task_comments_by_task_id",
    "ground-control:taskComment:update_task_comment",
    # User
    "ground-control:user:create",
    "ground-control:user:get_user_by_email",
    "ground-control:user:read_all",
)


def upgrade() -> None:
    """Delete the unused roles that nobody is granted."""
    bind = op.get_bind()
    kept = bind.execute(
        sa.text(
            """
            SELECT DISTINCT role.name
            FROM role
            JOIN user_role ON user_role.role_id = role.id
            WHERE role.name = ANY(:names)
            ORDER BY role.name
            """
        ),
        {"names": list(UNUSED_ROLES)},
    ).scalars().all()
    if kept:
        logger.info("Unused roles kept because still granted: %s", ", ".join(kept))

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
        {"names": list(UNUSED_ROLES)},
    )


def downgrade() -> None:
    """Restore the unused roles, skipping the ones that still exist."""
    op.get_bind().execute(
        sa.text(
            """
            INSERT INTO role (name, description, created_at, updated_at)
            VALUES (:name, :description, now(), now())
            ON CONFLICT (name) DO NOTHING
            """
        ),
        [
            {"name": name, "description": role_description_key(name)}
            for name in UNUSED_ROLES
        ],
    )

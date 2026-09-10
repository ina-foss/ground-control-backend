"""add user_preference table and the projects listing indexes

Revision ID: a71c5f0d3e42
Revises: c318404915cf
Create Date: 2026-09-10 10:00:00.000000

Adds the per-user preferences (currently only the ordering selected for the
projects listing) and the indexes backing the new filtering/sorting of that
listing.

Existing users are not impacted: no row is created for them, and the services
fall back to the documented default (``NEWEST_FIRST``, i.e. ``created_at``
DESC) as long as a user has not chosen an ordering. The column also carries a
server default so a row inserted without the column stays valid.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a71c5f0d3e42"
down_revision: Union[str, None] = "c318404915cf"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The SQLAlchemy ``Enum(ProjectSortOrder)`` column stores the member *names*.
PROJECT_SORT_ORDER_ENUM = sa.Enum(
    "NEWEST_FIRST",
    "OLDEST_FIRST",
    "TITLE_ASC",
    "TITLE_DESC",
    name="projectsortorder",
)


def upgrade() -> None:
    bind = op.get_bind()
    PROJECT_SORT_ORDER_ENUM.create(bind, checkfirst=True)

    op.create_table(
        "user_preference",
        sa.Column("user_email", sa.String(length=255), nullable=False),
        sa.Column(
            "project_sort_order",
            PROJECT_SORT_ORDER_ENUM,
            nullable=False,
            server_default="NEWEST_FIRST",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["user_email"], ["user.email"]),
        sa.PrimaryKeyConstraint("user_email"),
    )

    # Indexes backing the filtering/sorting of the projects listing:
    # ``status`` is the main filter, ``created_at`` the default ordering and
    # ``lower(title)`` the alphabetical one (the listing orders on the lowered
    # title so the A-Z/Z-A order is case-insensitive).
    op.execute("CREATE INDEX IF NOT EXISTS idx_project_status ON project (status)")
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_project_created_at_id "
        "ON project (created_at DESC, id DESC)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_project_lower_title "
        "ON project (lower(title), id)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_project_lower_title")
    op.execute("DROP INDEX IF EXISTS idx_project_created_at_id")
    op.execute("DROP INDEX IF EXISTS idx_project_status")

    op.drop_table("user_preference")
    PROJECT_SORT_ORDER_ENUM.drop(op.get_bind(), checkfirst=True)

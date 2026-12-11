"""add_user_preference_and_project_search_indexes

Revision ID: 1bf600fb24ac
Revises: 07fd69eda341
Create Date: 2026-09-11 15:27:34.149909

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '1bf600fb24ac'
down_revision: Union[str, None] = '07fd69eda341'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The SQLAlchemy ``Enum(ProjectSortOrder)`` column stores the member *names*.
# ``create_type=False`` keeps ``create_table``/``drop_table`` from emitting their
# own CREATE/DROP TYPE for the column: the type is created once, explicitly and
# idempotently (``checkfirst=True``), otherwise the second CREATE TYPE fails with
# "type projectsortorder already exists" inside the same transaction.
PROJECT_SORT_ORDER_ENUM = postgresql.ENUM(
    "NEWEST_FIRST",
    "OLDEST_FIRST",
    "TITLE_ASC",
    "TITLE_DESC",
    name="projectsortorder",
    create_type=False,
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
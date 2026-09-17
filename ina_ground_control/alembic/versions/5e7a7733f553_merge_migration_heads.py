"""merge migration heads

Revision ID: 5e7a7733f553
Revises: 07fd69eda341, 14e6c3d87e03
Create Date: 2026-09-17 15:56:25.614811

Reconciles the two heads that both branch off ``c318404915cf``:

* ``07fd69eda341`` (add new display zones),
* ``14e6c3d87e03`` (seed local roles and default admin assignments).

They touch unrelated objects (an enum vs. seeded rows), so the order in which
they are applied does not matter.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '5e7a7733f553'
down_revision: Union[str, None] = ('07fd69eda341', '14e6c3d87e03')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # No-op: a merge revision only reconciles divergent branches in the Alembic
    # graph; it introduces no schema change of its own.
    pass


def downgrade() -> None:
    # No-op: reverting the merge simply restores the two independent heads; there
    # is no schema change to undo here.
    pass

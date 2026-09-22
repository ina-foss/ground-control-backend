"""merge migration heads

Revision ID: 8b5726ff2008
Revises: 4cd097ca849b, 5e7a7733f553
Create Date: 2026-09-22 10:58:49.766217

Reconciles the two merge revisions that ended up as parallel heads:

* ``5e7a7733f553`` (display zones + seeded roles, already applied on dev),
* ``4cd097ca849b`` (user preferences / project search + seeded roles).

Both are no-op merge points, so the order in which they are applied does not
matter.
"""

from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = "8b5726ff2008"
down_revision: Union[str, Sequence[str], None] = ("4cd097ca849b", "5e7a7733f553")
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

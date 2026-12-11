"""merge migration heads

Revision ID: 4cd097ca849b
Revises: 14e6c3d87e03, 1bf600fb24ac
Create Date: 2026-09-17 15:44:56.390395

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '4cd097ca849b'
down_revision: Union[str, None] = ('14e6c3d87e03', '1bf600fb24ac')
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

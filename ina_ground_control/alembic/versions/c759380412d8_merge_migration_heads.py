"""merge migration heads

Revision ID: c759380412d8
Revises: c15670a1b638, cd6162ca9570
Create Date: 2026-11-20 10:28:20.436017

"""
from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = 'c759380412d8'
down_revision: Union[str, None] = ('c15670a1b638', 'cd6162ca9570')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # No-op: a merge revision only reconciles divergent branches in the Alembic
    # graph; it introduces no schema change of its own.
    pass


def downgrade() -> None:
    # No-op: undoing a merge revision only splits the Alembic graph back into
    # its two parent heads; there is no schema change to revert.
    pass

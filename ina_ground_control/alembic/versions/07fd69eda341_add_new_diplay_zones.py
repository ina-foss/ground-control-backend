"""Add new diplay zones

Revision ID: 07fd69eda341
Revises: c318404915cf
Create Date: 2026-09-01 14:38:24.071046

Adds the SEGMENTATION_TOPIC / SPAN_WORD / SEGMENT / SPAN_GROUP display zones.

The legacy zones (BLOC, SPAN_MODAL_LEFT, SPAN_MODAL_LEFT_SEGMENT,
SPAN_MODAL_RIGHT, GROUP_MODAL) are all kept: plugins configured in the existing
environments still reference them, and dropping a value from the enum makes the
``ALTER TYPE`` fail on the rows using it.
"""
from typing import Sequence, Union

from alembic import op
from alembic_postgresql_enum import TableReference

# revision identifiers, used by Alembic.
revision: str = '07fd69eda341'
down_revision: Union[str, None] = 'c318404915cf'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Order kept identical to ``DisplayZone`` so a later autogenerate does not see a
# difference between the model and the database.
LEGACY_VALUES = [
    'BLOC',
    'SPAN_MODAL_LEFT',
    'SPAN_MODAL_LEFT_SEGMENT',
    'SPAN_MODAL_RIGHT',
    'GROUP_MODAL',
]
NEW_VALUES = ['SEGMENTATION_TOPIC', 'SPAN_WORD', 'SEGMENT', 'SPAN_GROUP']

# ``idx_task_step_id`` / ``idx_annotation_task_id`` (revision 1dbffb426a9b) are
# created in raw SQL, so autogenerate does not see them in the model metadata and
# proposed dropping them here. They are intentional performance indexes: this
# revision must leave them alone.


def upgrade() -> None:
    op.sync_enum_values(
        enum_schema='public',
        enum_name='displayzone',
        new_values=LEGACY_VALUES + NEW_VALUES,
        affected_columns=[TableReference(table_schema='public', table_name='plugin', column_name='display_zone')],
        enum_values_to_rename=[],
    )


def downgrade() -> None:
    op.sync_enum_values(
        enum_schema='public',
        enum_name='displayzone',
        new_values=LEGACY_VALUES,
        affected_columns=[TableReference(table_schema='public', table_name='plugin', column_name='display_zone')],
        enum_values_to_rename=[],
    )

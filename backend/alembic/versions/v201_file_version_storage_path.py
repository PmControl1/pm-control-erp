"""A file version records where its own bytes are.

A document revision points ``Document.file_path`` at a new file and keeps the
old one on disk, but ``oe_file_version`` had no column saying which file was
which version. Restoring v1 flipped ``is_current`` and the download kept
serving v2 (AUD-027). ``storage_path`` is written by the server's upload
paths. Rows from before it stay NULL: their bytes can't be found, and the
restore refuses them instead of pretending.

Revision ID: v201_file_version_storage_path
Revises: v200_workspace_ai_and_memory
"""

import sqlalchemy as sa
from alembic import op

revision = "v201_file_version_storage_path"
down_revision = "v200_workspace_ai_and_memory"
branch_labels = None
depends_on = None

_TABLE = "oe_file_version"
_COLUMN = "storage_path"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(_TABLE):
        return
    if _COLUMN not in {c["name"] for c in inspector.get_columns(_TABLE)}:
        op.add_column(_TABLE, sa.Column(_COLUMN, sa.String(1024), nullable=True))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(_TABLE):
        return
    if _COLUMN in {c["name"] for c in inspector.get_columns(_TABLE)}:
        op.drop_column(_TABLE, _COLUMN)

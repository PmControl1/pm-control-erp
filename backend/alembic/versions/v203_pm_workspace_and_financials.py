"""Add deployment workspace config and PM member financials permission tables.

Revision ID: v203_pm_workspace_and_financials
Revises: v202_boq_import_recipes
"""

import sqlalchemy as sa
from alembic import op

from app.database import GUID

revision = "v203_pm_workspace_and_financials"
down_revision = "v202_boq_import_recipes"
branch_labels = None
depends_on = None

WORKSPACE_TABLE = "oe_deployment_workspace_config"
FINANCIALS_TABLE = "pm_member_financials"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())

    if not inspector.has_table(WORKSPACE_TABLE):
        op.create_table(
            WORKSPACE_TABLE,
            sa.Column("id", GUID(), primary_key=True),
            sa.Column("active_profile", sa.String(64), nullable=True),
            sa.Column("enabled_extra_screens", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("updated_by", GUID(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )

    if not inspector.has_table(FINANCIALS_TABLE):
        op.create_table(
            FINANCIALS_TABLE,
            sa.Column("id", GUID(), primary_key=True),
            sa.Column(
                "project_id",
                GUID(),
                sa.ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "user_id",
                GUID(),
                sa.ForeignKey("oe_users_user.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "granted_by",
                GUID(),
                sa.ForeignKey("oe_users_user.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("granted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.UniqueConstraint("project_id", "user_id", name="uq_pm_member_financials_project_user"),
        )
        op.create_index(f"ix_{FINANCIALS_TABLE}_project_id", FINANCIALS_TABLE, ["project_id"])
        op.create_index(f"ix_{FINANCIALS_TABLE}_user_id", FINANCIALS_TABLE, ["user_id"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table(FINANCIALS_TABLE):
        op.drop_table(FINANCIALS_TABLE)
    if inspector.has_table(WORKSPACE_TABLE):
        op.drop_table(WORKSPACE_TABLE)

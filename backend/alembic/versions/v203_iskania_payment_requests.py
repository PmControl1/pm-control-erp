"""Payment requests (iskania): profiles, uploads, requests, number series, register revisions.

Revision ID: v203_iskania_payment_requests
Revises: v202_boq_import_recipes
"""

import sqlalchemy as sa
from alembic import op

from app.core.db_types import MoneyType
from app.database import GUID

revision = "v203_iskania_payment_requests"
down_revision = "v202_boq_import_recipes"
branch_labels = None
depends_on = None


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())

    if not inspector.has_table("oe_iskania_profile"):
        op.create_table(
            "oe_iskania_profile",
            sa.Column("id", GUID(), primary_key=True),
            sa.Column("project_id", GUID(), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("config", sa.JSON(), nullable=False),
            sa.Column("template_key", sa.String(500), nullable=True),
            sa.Column("template_sha256", sa.String(64), nullable=True),
            sa.Column("template_filename", sa.String(255), nullable=True),
            sa.Column("logo_key", sa.String(500), nullable=True),
            sa.Column("verification", sa.JSON(), nullable=False),
            sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("verified_by", GUID(), nullable=True),
            sa.Column("created_by", GUID(), nullable=True),
            *_timestamps(),
            sa.UniqueConstraint("project_id", "version", name="uq_iskania_profile_project_version"),
        )
        op.create_index("ix_oe_iskania_profile_project_id", "oe_iskania_profile", ["project_id"])
        op.create_index("ix_iskania_profile_current", "oe_iskania_profile", ["project_id", "is_current"])

    if not inspector.has_table("oe_iskania_batch"):
        op.create_table(
            "oe_iskania_batch",
            sa.Column("id", GUID(), primary_key=True),
            sa.Column("project_id", GUID(), nullable=False),
            sa.Column("profile_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("created_by", GUID(), nullable=True),
            sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
            sa.Column("stage", sa.String(20), nullable=False, server_default="received"),
            sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("progress", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("safe_error", sa.Text(), nullable=True),
            sa.Column("error_code", sa.String(60), nullable=True),
            sa.Column("upload_fingerprint", sa.String(64), nullable=False, server_default=""),
            sa.Column("files", sa.JSON(), nullable=False),
            sa.Column("pages", sa.JSON(), nullable=False),
            sa.Column("reading_a", sa.JSON(), nullable=False),
            sa.Column("reading_b", sa.JSON(), nullable=False),
            sa.Column("groups", sa.JSON(), nullable=False),
            sa.Column("usage", sa.JSON(), nullable=False),
            sa.Column("warnings", sa.JSON(), nullable=False),
            sa.Column("extraction", sa.String(40), nullable=False, server_default="pending"),
            sa.Column("model", sa.String(80), nullable=True),
            sa.Column("export", sa.JSON(), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
            *_timestamps(),
        )
        op.create_index("ix_oe_iskania_batch_project_id", "oe_iskania_batch", ["project_id"])
        op.create_index("ix_oe_iskania_batch_status", "oe_iskania_batch", ["status"])
        op.create_index("ix_iskania_batch_project_status", "oe_iskania_batch", ["project_id", "status"])
        op.create_index("ix_iskania_batch_fingerprint", "oe_iskania_batch", ["project_id", "upload_fingerprint"])

    if not inspector.has_table("oe_iskania_request"):
        op.create_table(
            "oe_iskania_request",
            sa.Column("id", GUID(), primary_key=True),
            sa.Column("project_id", GUID(), nullable=False),
            sa.Column("batch_id", GUID(), nullable=True),
            sa.Column("profile_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("packet_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
            sa.Column("review_flags", sa.JSON(), nullable=False),
            sa.Column("series", sa.String(40), nullable=False, server_default=""),
            sa.Column("number", sa.Integer(), nullable=True),
            sa.Column("number_display", sa.String(60), nullable=True),
            sa.Column("draft_reference", sa.String(60), nullable=False, server_default=""),
            sa.Column("supplier_name", sa.String(255), nullable=False, server_default=""),
            sa.Column("supplier_eik", sa.String(20), nullable=False, server_default=""),
            sa.Column("invoice_number", sa.String(40), nullable=False, server_default=""),
            sa.Column("invoice_date", sa.String(10), nullable=False, server_default=""),
            sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
            sa.Column("payable", MoneyType(), nullable=True),
            sa.Column("fields", sa.JSON(), nullable=False),
            sa.Column("disagreements", sa.JSON(), nullable=False),
            sa.Column("corrections", sa.JSON(), nullable=False),
            sa.Column("pages", sa.JSON(), nullable=False),
            sa.Column("notes", sa.Text(), nullable=False, server_default=""),
            sa.Column("row_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("idempotency_key", sa.String(80), nullable=True),
            sa.Column("issue_version", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("frozen", sa.JSON(), nullable=False),
            sa.Column("issued_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("issued_by", GUID(), nullable=True),
            sa.Column("outputs", sa.JSON(), nullable=False),
            sa.Column("signed_covers", sa.JSON(), nullable=False),
            sa.Column("register_row", sa.Integer(), nullable=True),
            sa.Column("register_revision", sa.Integer(), nullable=True),
            sa.Column("created_by", GUID(), nullable=True),
            *_timestamps(),
            sa.UniqueConstraint("project_id", "series", "number", name="uq_iskania_request_number"),
            sa.UniqueConstraint("idempotency_key", name="uq_iskania_request_idempotency"),
        )
        op.create_index("ix_oe_iskania_request_project_id", "oe_iskania_request", ["project_id"])
        op.create_index("ix_oe_iskania_request_status", "oe_iskania_request", ["status"])
        op.create_index("ix_iskania_request_project_status", "oe_iskania_request", ["project_id", "status"])
        op.create_index("ix_iskania_request_batch", "oe_iskania_request", ["batch_id"])
        op.create_index(
            "ix_iskania_request_invoice", "oe_iskania_request", ["project_id", "supplier_eik", "invoice_number"]
        )

    if not inspector.has_table("oe_iskania_number_series"):
        op.create_table(
            "oe_iskania_number_series",
            sa.Column("id", GUID(), primary_key=True),
            sa.Column("project_id", GUID(), nullable=False),
            sa.Column("series", sa.String(40), nullable=False, server_default=""),
            sa.Column("next_number", sa.Integer(), nullable=False, server_default="1"),
            *_timestamps(),
            sa.UniqueConstraint("project_id", "series", name="uq_iskania_number_series"),
        )
        op.create_index("ix_oe_iskania_number_series_project_id", "oe_iskania_number_series", ["project_id"])

    if not inspector.has_table("oe_iskania_register_revision"):
        op.create_table(
            "oe_iskania_register_revision",
            sa.Column("id", GUID(), primary_key=True),
            sa.Column("project_id", GUID(), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("base_revision", sa.Integer(), nullable=True),
            sa.Column("mode", sa.String(10), nullable=False, server_default="copy"),
            sa.Column("profile_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("storage_key", sa.String(500), nullable=False),
            sa.Column("sha256", sa.String(64), nullable=False),
            sa.Column("rows", sa.JSON(), nullable=False),
            sa.Column("published", sa.JSON(), nullable=False),
            sa.Column("created_by", GUID(), nullable=True),
            sa.Column("note", sa.Text(), nullable=False, server_default=""),
            *_timestamps(),
            sa.UniqueConstraint("project_id", "revision", name="uq_iskania_register_revision"),
        )
        op.create_index("ix_oe_iskania_register_revision_project_id", "oe_iskania_register_revision", ["project_id"])


def downgrade() -> None:
    for table in (
        "oe_iskania_register_revision",
        "oe_iskania_number_series",
        "oe_iskania_request",
        "oe_iskania_batch",
        "oe_iskania_profile",
    ):
        op.drop_table(table)

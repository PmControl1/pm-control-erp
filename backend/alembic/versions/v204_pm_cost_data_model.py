"""Add PM Cost data model tables (T04a).

Revision ID: v204_pm_cost_data_model
Revises: v203_pm_workspace_and_financials
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "v204_pm_cost_data_model"
down_revision = "v203_pm_workspace_and_financials"
branch_labels = None
depends_on = None

# Ordered parent-before-child for creation; downgrade drops in reverse order.
TABLES: tuple[str, ...] = (
    "pm_activity",
    "pm_area_kind",
    "pm_project_area",
    "pm_project_settings",
    "pm_reference_project",
    "pm_reference_area",
    "pm_reference_rate",
    "pm_budget_version",
    "pm_budget_line",
    "pm_contingency",
    "pm_commitment",
    "pm_variation",
    "pm_act",
    "pm_invoice",
    "pm_payment",
    "pm_settlement",
    "pm_allocation",
    "pm_estimate",
    "pm_code_note",
    "pm_contragent_eik",
)


def _base_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())

    # 1. pm_activity
    if not inspector.has_table("pm_activity"):
        op.create_table(
            "pm_activity",
            *_base_columns(),
            sa.Column("code", sa.String(50), nullable=False),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("parent_id", sa.String(36), sa.ForeignKey("pm_activity.id", ondelete="SET NULL"), nullable=True),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("replaced_by", sa.JSON(), nullable=True),
        )
        op.create_index("ix_pm_activity_code", "pm_activity", ["code"])
        op.create_index("ix_pm_activity_parent_id", "pm_activity", ["parent_id"])
        op.create_index(
            "uq_pm_activity_active_code",
            "pm_activity",
            ["code"],
            unique=True,
            postgresql_where=sa.text("is_active IS TRUE"),
        )

    # 2. pm_area_kind
    if not inspector.has_table("pm_area_kind"):
        op.create_table(
            "pm_area_kind",
            *_base_columns(),
            sa.Column("code", sa.String(64), nullable=False),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("name_en", sa.String(200), nullable=True),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("is_default_rzp", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.UniqueConstraint("code", name="uq_pm_area_kind_code"),
        )

    # 3. pm_project_area
    if not inspector.has_table("pm_project_area"):
        op.create_table(
            "pm_project_area",
            *_base_columns(),
            sa.Column(
                "project_id",
                sa.String(36),
                sa.ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "area_kind_id",
                sa.String(36),
                sa.ForeignKey("pm_area_kind.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column("label", sa.String(200), nullable=False, server_default=""),
            sa.Column("area_m2", sa.Numeric(18, 4), nullable=False),
            sa.UniqueConstraint(
                "project_id",
                "area_kind_id",
                "label",
                name="uq_pm_project_area_project_kind_label",
            ),
            sa.CheckConstraint("area_m2 >= 0", name="area_m2_non_negative"),
        )
        op.create_index("ix_pm_project_area_project_id", "pm_project_area", ["project_id"])
        op.create_index("ix_pm_project_area_area_kind_id", "pm_project_area", ["area_kind_id"])
        op.create_index("ix_pm_project_area_project_id_created_at", "pm_project_area", ["project_id", "created_at"])

    # 4. pm_project_settings
    if not inspector.has_table("pm_project_settings"):
        op.create_table(
            "pm_project_settings",
            *_base_columns(),
            sa.Column(
                "project_id",
                sa.String(36),
                sa.ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
            sa.Column(
                "rzp_area_kind_id",
                sa.String(36),
                sa.ForeignKey("pm_area_kind.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("building_type_tag", sa.String(100), nullable=True),
            sa.Column("start_date", sa.Date(), nullable=True),
            sa.Column("end_date", sa.Date(), nullable=True),
            sa.Column("is_complete", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.UniqueConstraint("project_id", name="uq_pm_project_settings_project"),
        )
        op.create_index("ix_pm_project_settings_rzp_area_kind_id", "pm_project_settings", ["rzp_area_kind_id"])
        op.create_index(
            "ix_pm_project_settings_project_id_created_at",
            "pm_project_settings",
            ["project_id", "created_at"],
        )

    # 5. pm_reference_project
    if not inspector.has_table("pm_reference_project"):
        op.create_table(
            "pm_reference_project",
            *_base_columns(),
            sa.Column("name", sa.String(255), nullable=False),
            sa.Column("year", sa.Integer(), nullable=True),
            sa.Column("building_type_tag", sa.String(100), nullable=True),
            sa.Column(
                "rzp_area_kind_id",
                sa.String(36),
                sa.ForeignKey("pm_area_kind.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
            sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        )
        op.create_index(
            "ix_pm_reference_project_building_type_tag",
            "pm_reference_project",
            ["building_type_tag"],
        )
        op.create_index(
            "ix_pm_reference_project_rzp_area_kind_id",
            "pm_reference_project",
            ["rzp_area_kind_id"],
        )

    # 6. pm_reference_area
    if not inspector.has_table("pm_reference_area"):
        op.create_table(
            "pm_reference_area",
            *_base_columns(),
            sa.Column(
                "reference_project_id",
                sa.String(36),
                sa.ForeignKey("pm_reference_project.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "area_kind_id",
                sa.String(36),
                sa.ForeignKey("pm_area_kind.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column("area_m2", sa.Numeric(18, 4), nullable=False),
            sa.UniqueConstraint(
                "reference_project_id",
                "area_kind_id",
                name="uq_pm_reference_area_project_kind",
            ),
            sa.CheckConstraint("area_m2 >= 0", name="area_m2_non_negative"),
        )
        op.create_index(
            "ix_pm_reference_area_reference_project_id",
            "pm_reference_area",
            ["reference_project_id"],
        )
        op.create_index("ix_pm_reference_area_area_kind_id", "pm_reference_area", ["area_kind_id"])

    # 7. pm_reference_rate
    if not inspector.has_table("pm_reference_rate"):
        op.create_table(
            "pm_reference_rate",
            *_base_columns(),
            sa.Column(
                "reference_project_id",
                sa.String(36),
                sa.ForeignKey("pm_reference_project.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "activity_id",
                sa.String(36),
                sa.ForeignKey("pm_activity.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column("label", sa.String(255), nullable=False, server_default=""),
            sa.Column("basis_type", sa.String(20), nullable=False, server_default="area_kinds"),
            sa.Column("basis_area_kind_ids", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("basis_unit", sa.String(40), nullable=True),
            sa.Column("rate", sa.Numeric(18, 4), nullable=True),
            sa.Column("amount", sa.Numeric(18, 4), nullable=True),
            sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
            sa.Column("note", sa.Text(), nullable=False, server_default=""),
            sa.CheckConstraint(
                "rate IS NOT NULL OR amount IS NOT NULL",
                name="rate_or_amount",
            ),
        )
        op.create_index(
            "ix_pm_reference_rate_reference_project_id",
            "pm_reference_rate",
            ["reference_project_id"],
        )
        op.create_index("ix_pm_reference_rate_activity_id", "pm_reference_rate", ["activity_id"])

    # 8. pm_budget_version
    if not inspector.has_table("pm_budget_version"):
        op.create_table(
            "pm_budget_version",
            *_base_columns(),
            sa.Column(
                "project_id",
                sa.String(36),
                sa.ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("name", sa.String(200), nullable=False),
            sa.Column("kind", sa.String(32), nullable=False, server_default="preliminary"),
            sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
            sa.Column(
                "approved_by",
                sa.String(36),
                sa.ForeignKey("oe_users_user.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("rzp_area_at_approval", sa.Numeric(18, 4), nullable=True),
            sa.Column(
                "created_from_version_id",
                sa.String(36),
                sa.ForeignKey("pm_budget_version.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "created_from_reference_project_id",
                sa.String(36),
                sa.ForeignKey("pm_reference_project.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.CheckConstraint(
                "NOT (created_from_version_id IS NOT NULL AND created_from_reference_project_id IS NOT NULL)",
                name="single_source",
            ),
        )
        op.create_index("ix_pm_budget_version_project_id", "pm_budget_version", ["project_id"])
        op.create_index("ix_pm_budget_version_status", "pm_budget_version", ["status"])
        op.create_index("ix_pm_budget_version_approved_by", "pm_budget_version", ["approved_by"])
        op.create_index(
            "ix_pm_budget_version_created_from_version_id",
            "pm_budget_version",
            ["created_from_version_id"],
        )
        op.create_index(
            "ix_pm_budget_version_created_from_reference_project_id",
            "pm_budget_version",
            ["created_from_reference_project_id"],
        )
        op.create_index(
            "ix_pm_budget_version_project_id_created_at",
            "pm_budget_version",
            ["project_id", "created_at"],
        )
        op.create_index(
            "ix_pm_budget_version_project_id_status",
            "pm_budget_version",
            ["project_id", "status"],
        )

    # 9. pm_budget_line
    if not inspector.has_table("pm_budget_line"):
        op.create_table(
            "pm_budget_line",
            *_base_columns(),
            sa.Column(
                "version_id",
                sa.String(36),
                sa.ForeignKey("pm_budget_version.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "activity_id",
                sa.String(36),
                sa.ForeignKey("pm_activity.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column("label", sa.String(255), nullable=False, server_default=""),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("basis_type", sa.String(20), nullable=False, server_default="area_kinds"),
            sa.Column("basis_area_kind_ids", sa.JSON(), nullable=False, server_default="[]"),
            sa.Column("basis_quantity", sa.Numeric(18, 4), nullable=True),
            sa.Column("basis_unit", sa.String(40), nullable=True),
            sa.Column("basis_quantity_at_approval", sa.Numeric(18, 4), nullable=True),
            sa.Column("rate", sa.Numeric(18, 4), nullable=True),
            sa.Column("typed_amount", sa.Numeric(18, 4), nullable=True),
            sa.Column("rate_source_type", sa.String(32), nullable=True),
            sa.Column("rate_source_id", sa.String(36), nullable=True),
            sa.Column("rate_source_label", sa.String(255), nullable=True),
            sa.Column("source_rate", sa.Numeric(18, 4), nullable=True),
            sa.Column("note", sa.Text(), nullable=False, server_default=""),
        )
        op.create_index("ix_pm_budget_line_version_id", "pm_budget_line", ["version_id"])
        op.create_index("ix_pm_budget_line_activity_id", "pm_budget_line", ["activity_id"])

    # 10. pm_contingency
    if not inspector.has_table("pm_contingency"):
        op.create_table(
            "pm_contingency",
            *_base_columns(),
            sa.Column(
                "version_id",
                sa.String(36),
                sa.ForeignKey("pm_budget_version.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("percentage", sa.Numeric(9, 4), nullable=False, server_default="0"),
            sa.UniqueConstraint("version_id", name="uq_pm_contingency_version"),
            sa.CheckConstraint("percentage >= 0", name="percentage_non_negative"),
        )

    # 11. pm_commitment
    if not inspector.has_table("pm_commitment"):
        op.create_table(
            "pm_commitment",
            *_base_columns(),
            sa.Column(
                "project_id",
                sa.String(36),
                sa.ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("kind", sa.String(20), nullable=False, server_default="contract"),
            sa.Column("certification_mode", sa.String(20), nullable=False, server_default="acts"),
            sa.Column("number", sa.String(100), nullable=False, server_default=""),
            sa.Column("commitment_date", sa.Date(), nullable=True),
            sa.Column(
                "contragent_id",
                sa.String(36),
                sa.ForeignKey("oe_contacts_contact.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("pm_role", sa.String(20), nullable=False, server_default="observer"),
            sa.Column("value", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
            sa.Column(
                "supersedes_id",
                sa.String(36),
                sa.ForeignKey("pm_commitment.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
            sa.Column(
                "document_id",
                sa.String(36),
                sa.ForeignKey("oe_documents_document.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("payment_term_days", sa.Integer(), nullable=False, server_default="30"),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
        )
        op.create_index("ix_pm_commitment_project_id", "pm_commitment", ["project_id"])
        op.create_index("ix_pm_commitment_kind", "pm_commitment", ["kind"])
        op.create_index("ix_pm_commitment_contragent_id", "pm_commitment", ["contragent_id"])
        op.create_index("ix_pm_commitment_supersedes_id", "pm_commitment", ["supersedes_id"])
        op.create_index("ix_pm_commitment_status", "pm_commitment", ["status"])
        op.create_index("ix_pm_commitment_document_id", "pm_commitment", ["document_id"])
        op.create_index("ix_pm_commitment_project_id_created_at", "pm_commitment", ["project_id", "created_at"])
        op.create_index("ix_pm_commitment_project_id_status", "pm_commitment", ["project_id", "status"])

    # 12. pm_variation
    if not inspector.has_table("pm_variation"):
        op.create_table(
            "pm_variation",
            *_base_columns(),
            sa.Column(
                "commitment_id",
                sa.String(36),
                sa.ForeignKey("pm_commitment.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("number", sa.String(100), nullable=False, server_default=""),
            sa.Column("amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
            sa.Column("include_in_forecast", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column(
                "document_id",
                sa.String(36),
                sa.ForeignKey("oe_documents_document.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
        op.create_index("ix_pm_variation_commitment_id", "pm_variation", ["commitment_id"])
        op.create_index("ix_pm_variation_status", "pm_variation", ["status"])
        op.create_index("ix_pm_variation_document_id", "pm_variation", ["document_id"])

    # 13. pm_act
    if not inspector.has_table("pm_act"):
        op.create_table(
            "pm_act",
            *_base_columns(),
            sa.Column(
                "commitment_id",
                sa.String(36),
                sa.ForeignKey("pm_commitment.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("number", sa.String(100), nullable=False, server_default=""),
            sa.Column("act_date", sa.Date(), nullable=False),
            sa.Column("period_start", sa.Date(), nullable=True),
            sa.Column("period_end", sa.Date(), nullable=True),
            sa.Column("period_label", sa.String(64), nullable=True),
            sa.Column("cumulative_value", sa.Numeric(18, 4), nullable=False),
            sa.Column("retention", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("advance_recovery", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("is_opening", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
            sa.Column(
                "document_id",
                sa.String(36),
                sa.ForeignKey("oe_documents_document.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
        op.create_index("ix_pm_act_commitment_id", "pm_act", ["commitment_id"])
        op.create_index("ix_pm_act_act_date", "pm_act", ["act_date"])
        op.create_index("ix_pm_act_status", "pm_act", ["status"])
        op.create_index("ix_pm_act_document_id", "pm_act", ["document_id"])

    # 14. pm_invoice
    if not inspector.has_table("pm_invoice"):
        op.create_table(
            "pm_invoice",
            *_base_columns(),
            sa.Column(
                "project_id",
                sa.String(36),
                sa.ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "commitment_id",
                sa.String(36),
                sa.ForeignKey("pm_commitment.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "act_id",
                sa.String(36),
                sa.ForeignKey("pm_act.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("number", sa.String(100), nullable=False, server_default=""),
            sa.Column("invoice_date", sa.Date(), nullable=False),
            sa.Column(
                "issuer_id",
                sa.String(36),
                sa.ForeignKey("oe_contacts_contact.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "recipient_id",
                sa.String(36),
                sa.ForeignKey("oe_contacts_contact.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("net", sa.Numeric(18, 4), nullable=False),
            sa.Column("vat", sa.Numeric(18, 4), nullable=False, server_default="0"),
            sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
            sa.Column("is_credit_note", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("is_opening", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
            sa.Column(
                "document_id",
                sa.String(36),
                sa.ForeignKey("oe_documents_document.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
        op.create_index("ix_pm_invoice_project_id", "pm_invoice", ["project_id"])
        op.create_index("ix_pm_invoice_commitment_id", "pm_invoice", ["commitment_id"])
        op.create_index("ix_pm_invoice_act_id", "pm_invoice", ["act_id"])
        op.create_index("ix_pm_invoice_invoice_date", "pm_invoice", ["invoice_date"])
        op.create_index("ix_pm_invoice_issuer_id", "pm_invoice", ["issuer_id"])
        op.create_index("ix_pm_invoice_recipient_id", "pm_invoice", ["recipient_id"])
        op.create_index("ix_pm_invoice_status", "pm_invoice", ["status"])
        op.create_index("ix_pm_invoice_document_id", "pm_invoice", ["document_id"])
        op.create_index("ix_pm_invoice_project_id_created_at", "pm_invoice", ["project_id", "created_at"])
        op.create_index("ix_pm_invoice_project_id_status", "pm_invoice", ["project_id", "status"])

    # 15. pm_payment
    if not inspector.has_table("pm_payment"):
        op.create_table(
            "pm_payment",
            *_base_columns(),
            sa.Column(
                "project_id",
                sa.String(36),
                sa.ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "commitment_id",
                sa.String(36),
                sa.ForeignKey("pm_commitment.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column(
                "contragent_id",
                sa.String(36),
                sa.ForeignKey("oe_contacts_contact.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("payment_date", sa.Date(), nullable=False),
            sa.Column("gross", sa.Numeric(18, 2), nullable=False),
            sa.Column("net", sa.Numeric(18, 2), nullable=True),
            sa.Column("vat", sa.Numeric(18, 2), nullable=True),
            sa.Column("vat_treatment", sa.String(32), nullable=True),
            sa.Column("typed_vat_rate", sa.Numeric(9, 4), nullable=True),
            sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
            sa.Column("is_advance", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("is_opening", sa.Boolean(), nullable=False, server_default=sa.text("false")),
            sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
            sa.Column(
                "document_id",
                sa.String(36),
                sa.ForeignKey("oe_documents_document.id", ondelete="SET NULL"),
                nullable=True,
            ),
        )
        op.create_index("ix_pm_payment_project_id", "pm_payment", ["project_id"])
        op.create_index("ix_pm_payment_commitment_id", "pm_payment", ["commitment_id"])
        op.create_index("ix_pm_payment_contragent_id", "pm_payment", ["contragent_id"])
        op.create_index("ix_pm_payment_payment_date", "pm_payment", ["payment_date"])
        op.create_index("ix_pm_payment_status", "pm_payment", ["status"])
        op.create_index("ix_pm_payment_document_id", "pm_payment", ["document_id"])
        op.create_index("ix_pm_payment_project_id_created_at", "pm_payment", ["project_id", "created_at"])
        op.create_index("ix_pm_payment_project_id_status", "pm_payment", ["project_id", "status"])

    # 16. pm_settlement
    if not inspector.has_table("pm_settlement"):
        op.create_table(
            "pm_settlement",
            *_base_columns(),
            sa.Column(
                "payment_id",
                sa.String(36),
                sa.ForeignKey("pm_payment.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "act_id",
                sa.String(36),
                sa.ForeignKey("pm_act.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column(
                "invoice_id",
                sa.String(36),
                sa.ForeignKey("pm_invoice.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column("amount", sa.Numeric(18, 2), nullable=False),
            sa.CheckConstraint(
                "(act_id IS NOT NULL AND invoice_id IS NULL) OR (act_id IS NULL AND invoice_id IS NOT NULL)",
                name="act_or_invoice",
            ),
        )
        op.create_index("ix_pm_settlement_payment_id", "pm_settlement", ["payment_id"])
        op.create_index("ix_pm_settlement_act_id", "pm_settlement", ["act_id"])
        op.create_index("ix_pm_settlement_invoice_id", "pm_settlement", ["invoice_id"])

    # 17. pm_allocation
    if not inspector.has_table("pm_allocation"):
        op.create_table(
            "pm_allocation",
            *_base_columns(),
            sa.Column(
                "commitment_id",
                sa.String(36),
                sa.ForeignKey("pm_commitment.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column(
                "act_id",
                sa.String(36),
                sa.ForeignKey("pm_act.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column(
                "invoice_id",
                sa.String(36),
                sa.ForeignKey("pm_invoice.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column(
                "payment_id",
                sa.String(36),
                sa.ForeignKey("pm_payment.id", ondelete="CASCADE"),
                nullable=True,
            ),
            sa.Column(
                "activity_id",
                sa.String(36),
                sa.ForeignKey("pm_activity.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column(
                "budget_line_id",
                sa.String(36),
                sa.ForeignKey("pm_budget_line.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("amount", sa.Numeric(18, 4), nullable=True),
            sa.Column("percentage", sa.Numeric(9, 4), nullable=True),
            sa.CheckConstraint(
                "(CASE WHEN commitment_id IS NOT NULL THEN 1 ELSE 0 END "
                "+ CASE WHEN act_id IS NOT NULL THEN 1 ELSE 0 END "
                "+ CASE WHEN invoice_id IS NOT NULL THEN 1 ELSE 0 END "
                "+ CASE WHEN payment_id IS NOT NULL THEN 1 ELSE 0 END) = 1",
                name="single_target",
            ),
            sa.CheckConstraint(
                "(amount IS NOT NULL AND percentage IS NULL) OR (amount IS NULL AND percentage IS NOT NULL)",
                name="amount_or_percentage",
            ),
        )
        op.create_index("ix_pm_allocation_commitment_id", "pm_allocation", ["commitment_id"])
        op.create_index("ix_pm_allocation_act_id", "pm_allocation", ["act_id"])
        op.create_index("ix_pm_allocation_invoice_id", "pm_allocation", ["invoice_id"])
        op.create_index("ix_pm_allocation_payment_id", "pm_allocation", ["payment_id"])
        op.create_index("ix_pm_allocation_activity_id", "pm_allocation", ["activity_id"])
        op.create_index("ix_pm_allocation_budget_line_id", "pm_allocation", ["budget_line_id"])

    # 18. pm_estimate
    if not inspector.has_table("pm_estimate"):
        op.create_table(
            "pm_estimate",
            *_base_columns(),
            sa.Column(
                "project_id",
                sa.String(36),
                sa.ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "activity_id",
                sa.String(36),
                sa.ForeignKey("pm_activity.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column("amount", sa.Numeric(18, 4), nullable=False),
            sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
            sa.Column("note", sa.Text(), nullable=False, server_default=""),
        )
        op.create_index("ix_pm_estimate_project_id", "pm_estimate", ["project_id"])
        op.create_index("ix_pm_estimate_activity_id", "pm_estimate", ["activity_id"])
        op.create_index("ix_pm_estimate_project_id_created_at", "pm_estimate", ["project_id", "created_at"])

    # 19. pm_code_note
    if not inspector.has_table("pm_code_note"):
        op.create_table(
            "pm_code_note",
            *_base_columns(),
            sa.Column(
                "project_id",
                sa.String(36),
                sa.ForeignKey("oe_projects_project.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "activity_id",
                sa.String(36),
                sa.ForeignKey("pm_activity.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column(
                "author_id",
                sa.String(36),
                sa.ForeignKey("oe_users_user.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("noted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_pm_code_note_project_id", "pm_code_note", ["project_id"])
        op.create_index("ix_pm_code_note_activity_id", "pm_code_note", ["activity_id"])
        op.create_index("ix_pm_code_note_author_id", "pm_code_note", ["author_id"])
        op.create_index("ix_pm_code_note_project_id_created_at", "pm_code_note", ["project_id", "created_at"])

    # 20. pm_contragent_eik
    if not inspector.has_table("pm_contragent_eik"):
        op.create_table(
            "pm_contragent_eik",
            *_base_columns(),
            sa.Column("eik", sa.String(13), nullable=False),
            sa.Column(
                "contact_id",
                sa.String(36),
                sa.ForeignKey("oe_contacts_contact.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.UniqueConstraint("eik", name="uq_pm_contragent_eik_eik"),
        )
        op.create_index("ix_pm_contragent_eik_contact_id", "pm_contragent_eik", ["contact_id"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    for table in reversed(TABLES):
        if inspector.has_table(table):
            op.drop_table(table)

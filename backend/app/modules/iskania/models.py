"""ORM models of the payment-request module.

Tables:
    oe_iskania_profile            - versioned per-project configuration
    oe_iskania_batch              - one upload: original files, pages, readings, status
    oe_iskania_request            - one proposed / reviewed / issued payment request
    oe_iskania_number_series      - per-project number reservation (one row per series)
    oe_iskania_register_revision  - every revision of a project's register workbook copy

Page evidence, review history and output states are structured JSON on the
rows that own them. They are read and written whole with their row, never
queried across rows, and keeping them there keeps the first version to five
tables. Money that the register list sorts and filters on is denormalised into
a NUMERIC column (``payable``); the authoritative values, with their state and
source, live in ``fields``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_types import MoneyType
from app.database import GUID, Base


class IskaniaProfile(Base):
    """One version of a project's payment-request configuration.

    A new version is written on every change, so a request records exactly the
    configuration it was reviewed and issued under. ``is_current`` marks the
    version in force. A changed configuration is not verified: an administrator
    has to look at a sample cover and workbook copy again before engineers can
    use it, which is what ``verified_at`` records.
    """

    __tablename__ = "oe_iskania_profile"
    __table_args__ = (
        UniqueConstraint("project_id", "version", name="uq_iskania_profile_project_version"),
        Index("ix_iskania_profile_current", "project_id", "is_current"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    template_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    template_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    template_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    logo_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    verification: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)


class IskaniaBatch(Base):
    """One upload of signed scans for one project.

    ``status`` is what the engineer sees (queued, processing, review, failed,
    cancelled); ``stage`` is how far processing got, and is what a resumed job
    starts from, so a restart never repeats a model call whose result is
    already stored. ``attempt`` bounds retries.
    """

    __tablename__ = "oe_iskania_batch"
    __table_args__ = (
        Index("ix_iskania_batch_project_status", "project_id", "status"),
        Index("ix_iskania_batch_fingerprint", "project_id", "upload_fingerprint"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    profile_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    stage: Mapped[str] = mapped_column(String(20), nullable=False, default="received")
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    progress: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    safe_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    upload_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    files: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    pages: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    reading_a: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    reading_b: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    groups: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    usage: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    extraction: Mapped[str] = mapped_column(String(40), nullable=False, default="pending")
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    export: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class IskaniaRequest(Base):
    """One payment request: proposed by processing, corrected and confirmed by a person.

    ``row_version`` is the optimistic-concurrency token every edit must quote.
    ``idempotency_key`` is the key of the confirmation that issued it: a second
    confirmation finds the issued row and re-runs only outputs that did not
    finish, so it can never create a second record or take a second number.
    ``frozen`` is the reviewed record exactly as issued; the cover, the PDF and
    the register row are all built from it and from nothing else.
    """

    __tablename__ = "oe_iskania_request"
    __table_args__ = (
        UniqueConstraint("project_id", "series", "number", name="uq_iskania_request_number"),
        UniqueConstraint("idempotency_key", name="uq_iskania_request_idempotency"),
        Index("ix_iskania_request_project_status", "project_id", "status"),
        Index("ix_iskania_request_batch", "batch_id"),
        Index("ix_iskania_request_invoice", "project_id", "supplier_eik", "invoice_number"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    batch_id: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    profile_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    packet_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    review_flags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    series: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    number_display: Mapped[str | None] = mapped_column(String(60), nullable=True)
    draft_reference: Mapped[str] = mapped_column(String(60), nullable=False, default="")

    supplier_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    supplier_eik: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    invoice_number: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    invoice_date: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR")
    payable: Mapped[Decimal | None] = mapped_column(MoneyType(), nullable=True)

    fields: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    disagreements: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    corrections: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    pages: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")

    row_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    idempotency_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    issue_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    frozen: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    issued_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    outputs: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    signed_covers: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    register_row: Mapped[int | None] = mapped_column(Integer, nullable=True)
    register_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)


class IskaniaNumberSeries(Base):
    """The next number of one series on one project.

    Reserved with ``SELECT ... FOR UPDATE`` inside the transaction that issues
    the request, so two simultaneous confirmations serialise here and the
    unique constraint on the request row is a second, independent guard.
    """

    __tablename__ = "oe_iskania_number_series"
    __table_args__ = (UniqueConstraint("project_id", "series", name="uq_iskania_number_series"),)

    project_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    series: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    next_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


class IskaniaRegisterRevision(Base):
    """One saved revision of a project's register workbook.

    In copy mode the chain starts from the administrator's uploaded template
    and every confirmation appends a row into a new revision, so the official
    register never changes. In live mode ``published`` records the revision of
    the official file the change was written against, so a newer file is never
    replaced by a stale copy.
    """

    __tablename__ = "oe_iskania_register_revision"
    __table_args__ = (UniqueConstraint("project_id", "revision", name="uq_iskania_register_revision"),)

    project_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False, index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    base_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="copy")
    profile_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    storage_key: Mapped[str] = mapped_column(String(500), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    rows: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    published: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[uuid.UUID | None] = mapped_column(GUID(), nullable=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")

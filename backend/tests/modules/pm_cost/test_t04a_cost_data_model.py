"""Acceptance and repository tests for T04a: ``pm_cost`` data model.

Covers every requirement in ``docs/pm-control/tasks/T04a-cost-data-model.md``:
1. Repository tests for each of the 20 new tables (positive + negative controls).
2. Activity rename preserves permanent ID; activity split creates new activities
   and records ``replaced_by`` on the deactivated source.
3. Bulgarian EIK validated with ``party_identifiers/bg.py``: written with and
   without ``BG`` prefix or spaces resolves to the same contragent; wrong
   checksum or shape is rejected.
4. Payment net and VAT derived per budget rules 6.1 and stored on confirmation;
   a payment without settlement or VAT treatment cannot be confirmed.
5. Approving a budget version freezes each line's basis quantity and the
   project's RZP area; subsequent area changes leave the approved version
   unchanged while draft versions follow live areas and recalculate creates
   a new draft.
6. Creating and confirming records across all 20 tables creates zero ``finance``
   journal entries or other ``finance`` rows (hard rule R2).
7. Module boundary enforcement: ``pm_cost`` never imports ``pm_archive``,
   ``pm_intake``, ``finance``, ``contracts``, or ``costmodel``.
8. API endpoints enforce authentication, admin role on catalogue writes, and
   project financials permission (R7).
"""

from __future__ import annotations

import ast
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.core.party_identifiers.bg import branch_check_digit, eik_check_digit
from app.modules.contacts.models import Contact
from app.modules.documents.models import Document
from app.modules.finance.invoice_capture_models import CapturedInvoice
from app.modules.finance.models import (
    EVMSnapshot,
    LedgerEntry,
)
from app.modules.finance.models import (
    Invoice as FinanceInvoice,
)
from app.modules.finance.models import (
    InvoiceLineItem as FinanceInvoiceLineItem,
)
from app.modules.finance.models import (
    Payment as FinancePayment,
)
from app.modules.finance.models import (
    ProjectBudget as FinanceProjectBudget,
)
from app.modules.pm_cost.models import (
    DEFAULT_AREA_KINDS,
    PMAct,
    PMActivity,
    PMAllocation,
    PMAreaKind,
    PMBudgetLine,
    PMBudgetVersion,
    PMCodeNote,
    PMCommitment,
    PMContingency,
    PMContragentEIK,
    PMEstimate,
    PMInvoice,
    PMPayment,
    PMProjectArea,
    PMProjectSettings,
    PMReferenceArea,
    PMReferenceProject,
    PMReferenceRate,
    PMSettlement,
    PMVariation,
)
from app.modules.pm_cost.repository import (
    ActivityRepository,
    AreaKindRepository,
    BudgetRepository,
    CommercialRepository,
    ContragentEIKRepository,
    ProjectAreaRepository,
    ProjectSettingsRepository,
    ReferenceProjectRepository,
)
from app.modules.pm_cost.service import (
    BudgetVersionService,
    CommercialRecordsService,
    InvoiceSettlementShare,
    PaymentDerivationError,
    derive_payment_net_and_vat,
    resolve_line_basis_quantity,
    resolve_version_rzp_area,
)
from app.modules.projects.models import Project
from app.modules.users.models import User


def _make_synthetic_eik(first_eight: str) -> str:
    """Build a valid synthetic 9-digit Bulgarian EIK from 8 digits (R1)."""
    return f"{first_eight}{eik_check_digit(first_eight)}"


def _make_synthetic_branch_eik(first_eight: str, branch_three: str) -> str:
    """Build a valid synthetic 13-digit Bulgarian branch EIK (R1)."""
    nine = _make_synthetic_eik(first_eight)
    twelve = f"{nine}{branch_three}"
    return f"{twelve}{branch_check_digit(twelve[8:12])}"


def _wrong_checksum_eik(valid_eik: str) -> str:
    """Flip the last check digit of a valid EIK so it fails checksum validation."""
    last = (int(valid_eik[-1]) + 1) % 10
    return f"{valid_eik[:-1]}{last}"


@pytest_asyncio.fixture(scope="module")
async def app_instance():
    """Boot the FastAPI app once per module against PostgreSQL."""
    from app.config import get_settings

    get_settings.cache_clear()

    from app.main import create_app

    fastapi_app = create_app()
    async with fastapi_app.router.lifespan_context(fastapi_app):
        from app.database import Base, engine

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        yield fastapi_app


@pytest_asyncio.fixture(scope="module")
async def client(app_instance):
    transport = ASGITransport(app=app_instance)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest_asyncio.fixture
async def db_session(app_instance):
    """Per-test async session rolled back on teardown so tests stay isolated."""
    from app.database import async_session_factory

    async with async_session_factory() as session:
        try:
            yield session
        finally:
            await session.rollback()


async def _seed_user(session, tag: str, *, role: str = "admin") -> User:
    user = User(
        email=f"t04a-{tag}-{uuid.uuid4().hex[:8]}@t04a-cost.io",
        hashed_password="x" * 60,
        full_name=f"T04a {tag}",
        role=role,
        is_active=True,
    )
    session.add(user)
    await session.flush()
    return user


async def _seed_project(session, owner: User, name: str = "Synthetic Project") -> Project:
    proj = Project(
        name=f"{name} {uuid.uuid4().hex[:6]}",
        owner_id=owner.id,
        currency="EUR",
        region="BG",
    )
    session.add(proj)
    await session.flush()
    return proj


async def _seed_contact(session, name: str = "Synthetic Contractor OOD") -> Contact:
    contact = Contact(
        contact_type="subcontractor",
        company_name=f"{name} {uuid.uuid4().hex[:6]}",
        country_code="BG",
    )
    session.add(contact)
    await session.flush()
    return contact


async def _seed_document(session, project: Project, name: str = "synthetic-doc.pdf") -> Document:
    doc = Document(
        project_id=project.id,
        name=name,
        category="other",
        file_size=128,
        mime_type="application/pdf",
        file_path=f"synthetic/{uuid.uuid4().hex}.pdf",
    )
    session.add(doc)
    await session.flush()
    return doc


async def _register_login(client: AsyncClient, tag: str, *, role: str) -> tuple[str, dict[str, str]]:
    from app.database import async_session_factory

    email = f"t04a-api-{tag}-{uuid.uuid4().hex[:8]}@t04a-cost.io"
    password = f"T04aPass{uuid.uuid4().hex[:6]}9!"
    reg = await client.post(
        "/api/v1/users/auth/register",
        json={"email": email, "password": password, "full_name": f"T04a {tag}"},
    )
    assert reg.status_code in (200, 201), reg.text
    async with async_session_factory() as s:
        await s.execute(update(User).where(User.email == email.lower()).values(is_active=True, role=role))
        await s.commit()
    login = await client.post("/api/v1/users/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    return reg.json()["id"], {"Authorization": f"Bearer {login.json()['access_token']}"}


async def _finance_table_counts(session) -> dict[str, int]:
    """Return current row counts across all accounting/finance tables (R2 check)."""
    models = {
        "oe_finance_ledger": LedgerEntry,
        "oe_finance_invoice": FinanceInvoice,
        "oe_finance_invoice_item": FinanceInvoiceLineItem,
        "oe_finance_payment": FinancePayment,
        "oe_finance_budget": FinanceProjectBudget,
        "oe_finance_evm_snapshot": EVMSnapshot,
        "oe_finance_captured_invoice": CapturedInvoice,
    }
    counts: dict[str, int] = {}
    for table_name, model in models.items():
        val = (await session.execute(select(func.count()).select_from(model))).scalar_one()
        counts[table_name] = int(val)
    return counts


# ── 1. Module boundaries (CORE.md section 5) ────────────────────────────────


def test_pm_cost_module_boundaries_respected() -> None:
    """pm_cost must never import pm_archive, pm_intake, finance, contracts or costmodel."""
    pm_cost_dir = Path(__file__).resolve().parents[3] / "app" / "modules" / "pm_cost"
    forbidden = ("pm_archive", "pm_intake", "finance", "contracts", "costmodel")
    violations: list[str] = []

    for py_file in sorted(pm_cost_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    for bad in forbidden:
                        if f".{bad}" in alias.name or alias.name == bad:
                            violations.append(f"{py_file.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                for bad in forbidden:
                    if f".{bad}" in node.module or node.module == bad:
                        violations.append(f"{py_file.name}:{node.lineno} imports from {node.module}")

    assert not violations, f"Module boundary violation(s) in pm_cost: {violations}"


# ── 2. Pure payment net/VAT derivation rules (budget rules 6.1) ─────────────


def test_derive_payment_net_and_vat_rules() -> None:
    """Exercise all four VAT treatments, half-up rounding, and negative controls."""
    # Case 21: invoice net 10,000, VAT 2,000; gross payment 6,000 settles 6,000
    net, vat, treatment = derive_payment_net_and_vat(
        gross=Decimal("6000"),
        vat_treatment=None,
        invoice_settlements=[
            InvoiceSettlementShare(
                settled_gross=Decimal("6000"),
                invoice_net=Decimal("10000"),
                invoice_vat=Decimal("2000"),
            )
        ],
    )
    assert net == Decimal("5000.00")
    assert vat == Decimal("1000.00")
    assert net + vat == Decimal("6000.00")
    assert treatment == "from_settlements"

    # Multi-invoice settlement: mixed 20% VAT and 0% VAT invoices
    net_m, vat_m, tr_m = derive_payment_net_and_vat(
        gross=Decimal("12000.00"),
        vat_treatment="from_settlements",
        invoice_settlements=[
            InvoiceSettlementShare(Decimal("6000.00"), Decimal("10000"), Decimal("2000")),
            InvoiceSettlementShare(Decimal("6000.00"), Decimal("6000"), Decimal("0")),
        ],
    )
    assert net_m == Decimal("11000.00")
    assert vat_m == Decimal("1000.00")
    assert tr_m == "from_settlements"

    # Case 22(a): no_vat and reverse_charge
    assert derive_payment_net_and_vat(gross=Decimal("5000"), vat_treatment="no_vat") == (
        Decimal("5000.00"),
        Decimal("0.00"),
        "no_vat",
    )
    assert derive_payment_net_and_vat(gross=Decimal("5000"), vat_treatment="reverse_charge") == (
        Decimal("5000.00"),
        Decimal("0.00"),
        "reverse_charge",
    )

    # typed_rate with rounding half-up: 100 / 1.20 = 83.3333 -> 83.33, VAT = 16.67
    net_r, vat_r, tr_r = derive_payment_net_and_vat(
        gross=Decimal("100.00"),
        vat_treatment="typed_rate",
        typed_vat_rate=Decimal("20"),
    )
    assert net_r == Decimal("83.33")
    assert vat_r == Decimal("16.67")
    assert net_r + vat_r == Decimal("100.00")
    assert tr_r == "typed_rate"

    # Half-up midpoint check: 0.03 / 1.20 = 0.025 -> rounds half-up to 0.03
    net_half, vat_half, _ = derive_payment_net_and_vat(
        gross=Decimal("0.03"),
        vat_treatment="typed_rate",
        typed_vat_rate=Decimal("20"),
    )
    assert net_half == Decimal("0.03")
    assert vat_half == Decimal("0.00")

    # Negative controls: Case 22(b) no settlement and no VAT treatment
    with pytest.raises(PaymentDerivationError):
        derive_payment_net_and_vat(gross=Decimal("5000"), vat_treatment=None)

    with pytest.raises(PaymentDerivationError):
        derive_payment_net_and_vat(gross=Decimal("5000"), vat_treatment="from_settlements")

    # typed_rate without rate or negative rate
    with pytest.raises(PaymentDerivationError):
        derive_payment_net_and_vat(gross=Decimal("5000"), vat_treatment="typed_rate", typed_vat_rate=None)

    with pytest.raises(PaymentDerivationError):
        derive_payment_net_and_vat(gross=Decimal("5000"), vat_treatment="typed_rate", typed_vat_rate=Decimal("-5"))

    # Partial settlement total != gross
    with pytest.raises(PaymentDerivationError):
        derive_payment_net_and_vat(
            gross=Decimal("6000"),
            vat_treatment="from_settlements",
            invoice_settlements=[InvoiceSettlementShare(Decimal("4000"), Decimal("10000"), Decimal("2000"))],
        )

    # Zero-gross invoice
    with pytest.raises(PaymentDerivationError):
        derive_payment_net_and_vat(
            gross=Decimal("100"),
            vat_treatment="from_settlements",
            invoice_settlements=[InvoiceSettlementShare(Decimal("100"), Decimal("0"), Decimal("0"))],
        )


# ── 3. Activity rename (keeps ID) & split (records replaced_by) ─────────────


@pytest.mark.asyncio
async def test_activity_rename_keeps_id_and_split_records_replaced_by(db_session) -> None:
    """Renaming keeps permanent ID; splitting deactivates source and sets replaced_by."""
    repo = ActivityRepository(db_session)
    suffix = uuid.uuid4().hex[:6]

    root = await repo.create(code=f"T-{suffix}-10", name="Rough structure", sort_order=10)
    child = await repo.create(
        code=f"T-{suffix}-1010",
        name="Excavation works",
        parent_id=root.id,
        sort_order=20,
    )
    permanent_id = child.id

    # Attach a downstream record (pm_estimate) to verify permanent ID link survives rename
    owner = await _seed_user(db_session, "act-rename")
    project = await _seed_project(db_session, owner)
    comm_repo = CommercialRepository(db_session)
    est = await comm_repo.create_estimate(project_id=project.id, activity_id=permanent_id, amount=Decimal("1000"))

    # Rename code and name in place
    renamed = await repo.rename(
        permanent_id,
        code=f"T-{suffix}-1015",
        name="Earthworks and shoring",
        sort_order=25,
    )
    assert renamed.id == permanent_id
    assert renamed.code == f"T-{suffix}-1015"
    assert renamed.name == "Earthworks and shoring"
    assert renamed.is_active is True
    assert renamed.replaced_by is None
    assert (await comm_repo.get_estimate(est.id)).activity_id == permanent_id  # type: ignore[union-attr]

    # Negative control: cannot make an activity its own descendant
    with pytest.raises(ValueError, match="cycle"):
        await repo.rename(root.id, parent_id=permanent_id)

    # Split into two new activities (reusing the old code in one target is allowed because old becomes inactive)
    replaced, created = await repo.split(
        permanent_id,
        [
            {"code": f"T-{suffix}-1015", "name": "Bulk excavation"},
            {"code": f"T-{suffix}-1016", "name": "Retaining shoring"},
        ],
    )
    assert replaced.id == permanent_id
    assert replaced.is_active is False
    assert len(created) == 2
    assert replaced.replaced_by == [str(created[0].id), str(created[1].id)]
    assert all(c.id != permanent_id for c in created)
    assert all(c.parent_id == root.id for c in created)
    assert all(c.is_active is True for c in created)

    resolved_replacements = await repo.get_replacements(permanent_id)
    assert {r.id for r in resolved_replacements} == {created[0].id, created[1].id}

    # Negative controls: cannot split with <2 targets or split an already-inactive activity
    with pytest.raises(ValueError, match="at least two"):
        await repo.split(created[0].id, [{"code": f"T-{suffix}-9999", "name": "Only one"}])

    with pytest.raises(ValueError, match="inactive"):
        await repo.split(
            permanent_id,
            [
                {"code": f"T-{suffix}-1017", "name": "Again A"},
                {"code": f"T-{suffix}-1018", "name": "Again B"},
            ],
        )


# ── 4. Contragent EIK validation & normalisation ────────────────────────────


@pytest.mark.asyncio
async def test_contragent_eik_normalisation_and_checksum_rejection(db_session) -> None:
    """Valid EIK with/without BG prefix or spaces resolves to the same contragent; bad checksum rejected."""
    repo = ContragentEIKRepository(db_session)
    contact = await _seed_contact(db_session, "Synthetic Builder AD")
    other_contact = await _seed_contact(db_session, "Synthetic Other EOOD")

    # Synthetic 9-digit EIK (never real firm data, R1)
    digits_9 = _make_synthetic_eik("91827364")
    spaced_9 = f"{digits_9[:3]} {digits_9[3:6]} {digits_9[6:]}"
    bg_prefixed_9 = f"BG {spaced_9}"
    lower_bg_9 = f"bg{digits_9}"

    registered = await repo.register(raw_eik=bg_prefixed_9, contact_id=contact.id)
    assert registered.eik == digits_9
    assert registered.contact_id == contact.id

    # Resolves identically across every valid formatting variant
    for variant in (digits_9, spaced_9, bg_prefixed_9, lower_bg_9, f"BG-{digits_9}"):
        resolved = await repo.resolve_by_eik(variant)
        assert resolved is not None
        assert resolved.id == registered.id
        assert resolved.contact_id == contact.id

    # Idempotent re-register for same contact; conflict for a different contact
    same = await repo.register(raw_eik=digits_9, contact_id=contact.id)
    assert same.id == registered.id
    with pytest.raises(ValueError, match="already registered"):
        await repo.register(raw_eik=digits_9, contact_id=other_contact.id)

    # Synthetic 13-digit branch EIK
    digits_13 = _make_synthetic_branch_eik("81726354", "001")
    reg_branch = await repo.register(raw_eik=f"BG {digits_13}", contact_id=other_contact.id)
    assert reg_branch.eik == digits_13
    assert (await repo.resolve_by_eik(digits_13)).contact_id == other_contact.id  # type: ignore[union-attr]

    # Negative controls: wrong check digit, all zeros, wrong length
    bad_9 = _wrong_checksum_eik(digits_9)
    bad_13 = _wrong_checksum_eik(digits_13)
    for invalid in (bad_9, f"BG{bad_9}", bad_13, "000000000", "12345", "1234567890", "BGABC"):
        with pytest.raises(ValueError):
            await repo.register(raw_eik=invalid, contact_id=contact.id)
        with pytest.raises(ValueError):
            await repo.resolve_by_eik(invalid)


# ── 5. Payment confirmation in DB (Case 21 & Case 22) ───────────────────────


@pytest.mark.asyncio
async def test_payment_confirmation_requires_settlement_or_vat_treatment(db_session) -> None:
    """Unconfirmed payment without settlement or VAT treatment cannot be confirmed; valid ones store net & VAT."""
    owner = await _seed_user(db_session, "pay-confirm")
    project = await _seed_project(db_session, owner)
    comm_repo = CommercialRepository(db_session)
    svc = CommercialRecordsService(db_session)

    # Negative control (Case 22b): payment with no settlement and no VAT treatment
    bare_payment = await svc.create_payment(
        project_id=project.id,
        payment_date=date(2026, 3, 15),
        gross=Decimal("5000.00"),
        vat_treatment=None,
    )
    assert bare_payment.status == "draft"
    assert bare_payment.net is None
    assert bare_payment.vat is None

    with pytest.raises(HTTPException) as exc_info:
        await svc.confirm_payment(bare_payment.id)
    assert exc_info.value.status_code == 422

    # Must remain draft with NULL net/vat
    refreshed = await comm_repo.get_payment(bare_payment.id)
    assert refreshed is not None
    assert refreshed.status == "draft"
    assert refreshed.net is None
    assert refreshed.vat is None

    # Negative control: payment settling ONLY an Act 19 (no invoice, no VAT treatment) cannot be confirmed
    commitment = await comm_repo.create_commitment(
        project_id=project.id,
        kind="contract",
        value=Decimal("80000"),
        status="confirmed",
    )
    act = await comm_repo.create_act(
        commitment_id=commitment.id,
        act_date=date(2026, 3, 10),
        cumulative_value=Decimal("30000"),
        status="confirmed",
    )
    act_only_pay = await svc.create_payment(
        project_id=project.id,
        commitment_id=commitment.id,
        payment_date=date(2026, 3, 12),
        gross=Decimal("10000.00"),
        vat_treatment=None,
    )
    await comm_repo.create_settlement(payment_id=act_only_pay.id, act_id=act.id, amount=Decimal("10000.00"))
    with pytest.raises(HTTPException) as exc_act:
        await svc.confirm_payment(act_only_pay.id)
    assert exc_act.value.status_code == 422
    assert act_only_pay.status == "draft"

    # Positive control (Case 21): invoice net 10,000, VAT 2,000 -> payment 6,000 gross settles it -> net 5,000, VAT 1,000
    inv = await comm_repo.create_invoice(
        project_id=project.id,
        commitment_id=commitment.id,
        act_id=act.id,
        number="INV-001",
        invoice_date=date(2026, 3, 11),
        net=Decimal("10000.00"),
        vat=Decimal("2000.00"),
        status="confirmed",
    )
    pay_settled = await svc.create_payment(
        project_id=project.id,
        commitment_id=commitment.id,
        payment_date=date(2026, 3, 16),
        gross=Decimal("6000.00"),
        vat_treatment=None,
    )
    await comm_repo.create_settlement(payment_id=pay_settled.id, invoice_id=inv.id, amount=Decimal("6000.00"))
    confirmed_settled = await svc.confirm_payment(pay_settled.id)
    assert confirmed_settled.status == "confirmed"
    assert confirmed_settled.vat_treatment == "from_settlements"
    assert confirmed_settled.net == Decimal("5000.00")
    assert confirmed_settled.vat == Decimal("1000.00")

    # Positive control (Case 22a): explicit no_vat
    pay_no_vat = await svc.create_payment(
        project_id=project.id,
        payment_date=date(2026, 3, 17),
        gross=Decimal("5000.00"),
        vat_treatment="no_vat",
    )
    confirmed_no_vat = await svc.confirm_payment(pay_no_vat.id)
    assert confirmed_no_vat.status == "confirmed"
    assert confirmed_no_vat.net == Decimal("5000.00")
    assert confirmed_no_vat.vat == Decimal("0.00")

    # Positive control: typed_rate 20%
    pay_typed = await svc.create_payment(
        project_id=project.id,
        payment_date=date(2026, 3, 18),
        gross=Decimal("100.00"),
        vat_treatment="typed_rate",
        typed_vat_rate=Decimal("20"),
    )
    confirmed_typed = await svc.confirm_payment(pay_typed.id)
    assert confirmed_typed.status == "confirmed"
    assert confirmed_typed.net == Decimal("83.33")
    assert confirmed_typed.vat == Decimal("16.67")
    assert confirmed_typed.net + confirmed_typed.vat == Decimal("100.00")


# ── 6. Budget approval snapshot vs live draft areas (Cases 12, 13, 25) ──────


@pytest.mark.asyncio
async def test_budget_approval_freezes_quantities_while_draft_follows_live_areas(db_session) -> None:
    """Approving snapshots basis quantities and RZP area; later area edits leave approved version untouched."""
    owner = await _seed_user(db_session, "budget-approve")
    project = await _seed_project(db_session, owner)

    act_repo = ActivityRepository(db_session)
    kind_repo = AreaKindRepository(db_session)
    area_repo = ProjectAreaRepository(db_session)
    budget_repo = BudgetRepository(db_session)
    budget_svc = BudgetVersionService(db_session)

    await kind_repo.ensure_defaults()
    rzp_kind = await kind_repo.get_by_code("rzp_with_basement")
    offices_kind = await kind_repo.get_by_code("offices")
    garage_kind = await kind_repo.get_by_code("garage")
    assert rzp_kind is not None and offices_kind is not None and garage_kind is not None

    await budget_svc.upsert_settings(project.id, currency="EUR", rzp_area_kind_id=rzp_kind.id)

    rzp_area = await area_repo.create(project_id=project.id, area_kind_id=rzp_kind.id, area_m2=Decimal("12500"))
    await area_repo.create(project_id=project.id, area_kind_id=offices_kind.id, area_m2=Decimal("9000"))
    garage_area = await area_repo.create(project_id=project.id, area_kind_id=garage_kind.id, area_m2=Decimal("2000"))

    suffix = uuid.uuid4().hex[:6]
    act = await act_repo.create(code=f"B-{suffix}-01", name="Finishes")

    draft = await budget_svc.create_version(project_id=project.id, name="Original v1", kind="original")
    line_offices = await budget_svc.add_line(
        project.id,
        draft.id,
        activity_id=act.id,
        label="Offices",
        basis_type="area_kinds",
        basis_area_kind_ids=[offices_kind.id],
        rate=Decimal("60"),
    )
    line_garage = await budget_svc.add_line(
        project.id,
        draft.id,
        activity_id=act.id,
        label="Garage",
        basis_type="area_kinds",
        basis_area_kind_ids=[garage_kind.id],
        rate=Decimal("40"),
    )
    line_combined = await budget_svc.add_line(
        project.id,
        draft.id,
        activity_id=act.id,
        label="Offices + Garage",
        basis_type="area_kinds",
        basis_area_kind_ids=[offices_kind.id, garage_kind.id],
        rate=Decimal("10"),
    )
    line_qty = await budget_svc.add_line(
        project.id,
        draft.id,
        activity_id=act.id,
        label="Fixed items",
        basis_type="quantity",
        basis_quantity=Decimal("50"),
        basis_unit="pcs",
        rate=Decimal("100"),
    )
    await budget_svc.set_contingency(project.id, draft.id, Decimal("7"))

    # Case 13: while draft, live area edit immediately updates effective basis quantity
    await area_repo.update(garage_area.id, area_m2=Decimal("2200"))
    live_totals = await area_repo.totals_by_kind(project.id)
    assert resolve_line_basis_quantity(line_garage, draft, live_totals) == Decimal("2200")
    assert resolve_line_basis_quantity(line_combined, draft, live_totals) == Decimal("11200")

    # Restore garage to 2,000 before approval (Case 12 -> Case 25)
    await area_repo.update(garage_area.id, area_m2=Decimal("2000"))

    approved = await budget_svc.approve_version(draft.id, approved_by=owner.id, project_id=project.id)
    assert approved.status == "approved"
    assert approved.approved_by == owner.id
    assert approved.approved_at is not None
    assert approved.rzp_area_at_approval == Decimal("12500")
    assert line_offices.basis_quantity_at_approval == Decimal("9000")
    assert line_garage.basis_quantity_at_approval == Decimal("2000")
    assert line_combined.basis_quantity_at_approval == Decimal("11000")
    assert line_qty.basis_quantity_at_approval == Decimal("50")

    # Case 25: change garage to 2,200 and RZP to 13,000 AFTER approval
    await area_repo.update(garage_area.id, area_m2=Decimal("2200"))
    await area_repo.update(rzp_area.id, area_m2=Decimal("13000"))
    new_totals = await area_repo.totals_by_kind(project.id)

    reloaded_ver = await budget_repo.get_version(approved.id)
    reloaded_garage = await budget_repo.get_line(line_garage.id)
    assert reloaded_ver is not None and reloaded_garage is not None
    assert reloaded_ver.rzp_area_at_approval == Decimal("12500")
    assert reloaded_garage.basis_quantity_at_approval == Decimal("2000")
    assert resolve_line_basis_quantity(reloaded_garage, reloaded_ver, new_totals) == Decimal("2000")
    assert resolve_version_rzp_area(
        reloaded_ver, rzp_area_kind_id=rzp_kind.id, live_area_totals_by_kind=new_totals
    ) == Decimal("12500")

    # Negative controls: cannot mutate or re-approve an approved version
    with pytest.raises(HTTPException) as exc_line:
        await budget_svc.add_line(
            project.id,
            approved.id,
            activity_id=act.id,
            basis_type="quantity",
            basis_quantity=Decimal("1"),
            basis_unit="ls",
        )
    assert exc_line.value.status_code == 409

    with pytest.raises(HTTPException) as exc_cont:
        await budget_svc.set_contingency(project.id, approved.id, Decimal("10"))
    assert exc_cont.value.status_code == 409

    with pytest.raises(HTTPException) as exc_reapprove:
        await budget_svc.approve_version(approved.id, approved_by=owner.id, project_id=project.id)
    assert exc_reapprove.value.status_code == 409

    # "Recalculate from current areas" creates a new draft that follows the updated areas
    recalc = await budget_svc.recalculate_from_current_areas(approved.id, project_id=project.id)
    assert recalc.id != approved.id
    assert recalc.status == "draft"
    assert recalc.created_from_version_id == approved.id
    assert recalc.rzp_area_at_approval is None
    assert resolve_version_rzp_area(
        recalc, rzp_area_kind_id=rzp_kind.id, live_area_totals_by_kind=new_totals
    ) == Decimal("13000")
    recalc_lines = await budget_repo.list_lines(recalc.id)
    assert len(recalc_lines) == 4
    garage_copy = next(ln for ln in recalc_lines if ln.label == "Garage")
    assert garage_copy.basis_quantity_at_approval is None
    assert resolve_line_basis_quantity(garage_copy, recalc, new_totals) == Decimal("2200")
    recalc_cont = await budget_repo.get_contingency(recalc.id)
    assert recalc_cont is not None and recalc_cont.percentage == Decimal("7")


# ── 7. Repository coverage for ALL 20 tables + R2 zero-finance proof ────────


@pytest.mark.asyncio
async def test_all_20_tables_repository_roundtrip_and_zero_finance_side_effects(db_session) -> None:
    """Exercise every repository (all 20 tables) and prove zero finance rows are created (R2)."""
    finance_before = await _finance_table_counts(db_session)

    owner = await _seed_user(db_session, "all-20")
    project = await _seed_project(db_session, owner)
    investor = await _seed_contact(db_session, "Synthetic Investor EAD")
    contractor = await _seed_contact(db_session, "Synthetic Contractor OOD")
    doc_contract = await _seed_document(db_session, project, "contract.pdf")
    doc_act = await _seed_document(db_session, project, "act19.pdf")
    doc_invoice = await _seed_document(db_session, project, "invoice.pdf")
    doc_payment = await _seed_document(db_session, project, "payment-order.pdf")

    act_repo = ActivityRepository(db_session)
    kind_repo = AreaKindRepository(db_session)
    area_repo = ProjectAreaRepository(db_session)
    settings_repo = ProjectSettingsRepository(db_session)
    ref_repo = ReferenceProjectRepository(db_session)
    budget_repo = BudgetRepository(db_session)
    comm_repo = CommercialRepository(db_session)
    eik_repo = ContragentEIKRepository(db_session)
    budget_svc = BudgetVersionService(db_session)
    comm_svc = CommercialRecordsService(db_session)

    suffix = uuid.uuid4().hex[:6]

    # 1. pm_activity
    activity = await act_repo.create(code=f"R2-{suffix}-01", name="Structural concrete")
    assert (await act_repo.get(activity.id)).id == activity.id  # type: ignore[union-attr]

    # 2. pm_area_kind (ensure_defaults seeds all 8 canonical kinds idempotently)
    seeded_kinds = await kind_repo.ensure_defaults()
    seeded_codes = {k.code for k in seeded_kinds}
    for default_kind in DEFAULT_AREA_KINDS:
        assert str(default_kind["code"]) in seeded_codes
    # Idempotent second call
    seeded_again = await kind_repo.ensure_defaults()
    assert len(seeded_again) == len(seeded_kinds)
    custom_kind = await kind_repo.create(code=f"custom_{suffix}", name="Тераса", name_en="Terrace", sort_order=90)
    assert (await kind_repo.get(custom_kind.id)).code == f"custom_{suffix}"  # type: ignore[union-attr]
    rzp_kind = await kind_repo.get_default_rzp()
    assert rzp_kind is not None

    # 3. pm_project_area
    proj_area = await area_repo.create(
        project_id=project.id,
        area_kind_id=rzp_kind.id,
        label="Main building",
        area_m2=Decimal("10000"),
    )
    assert await area_repo.sum_for_kinds(project.id, [rzp_kind.id]) == Decimal("10000")
    assert len(await area_repo.list_for_project(project.id)) == 1

    # 4. pm_project_settings
    proj_settings = await settings_repo.upsert(
        project.id,
        currency="EUR",
        rzp_area_kind_id=rzp_kind.id,
        building_type_tag="office",
        start_date=date(2026, 1, 15),
        end_date=date(2027, 6, 30),
        is_complete=False,
    )
    assert (await settings_repo.get_for_project(project.id)).id == proj_settings.id  # type: ignore[union-attr]

    # 5. pm_reference_project
    ref_proj = await ref_repo.create_project(
        name=f"Synthetic Ref Tower {suffix}",
        year=2025,
        building_type_tag="office",
        rzp_area_kind_id=rzp_kind.id,
        currency="EUR",
        notes="Benchmark project",
    )
    assert (await ref_repo.get_project(ref_proj.id)).name == f"Synthetic Ref Tower {suffix}"  # type: ignore[union-attr]

    # 6. pm_reference_area
    ref_area = await ref_repo.upsert_area(
        reference_project_id=ref_proj.id,
        area_kind_id=rzp_kind.id,
        area_m2=Decimal("8500"),
    )
    assert ref_area.area_m2 == Decimal("8500")
    assert len(await ref_repo.list_areas(ref_proj.id)) == 1

    # 7. pm_reference_rate
    ref_rate = await ref_repo.create_rate(
        reference_project_id=ref_proj.id,
        activity_id=activity.id,
        label="Structure per RZP",
        basis_type="area_kinds",
        basis_area_kind_ids=[rzp_kind.id],
        rate=Decimal("120"),
        currency="EUR",
        note="Copied benchmark",
    )
    assert (await ref_repo.get_rate(ref_rate.id)).rate == Decimal("120")  # type: ignore[union-attr]

    # 8. pm_budget_version
    version = await budget_repo.create_version(
        project_id=project.id,
        name="Working design",
        kind="working_design",
        created_from_reference_project_id=ref_proj.id,
    )
    assert (await budget_repo.get_version(version.id)).created_from_reference_project_id == ref_proj.id  # type: ignore[union-attr]

    # 9. pm_budget_line
    bline = await budget_repo.create_line(
        version_id=version.id,
        activity_id=activity.id,
        label="Structure",
        basis_type="area_kinds",
        basis_area_kind_ids=[rzp_kind.id],
        rate=Decimal("125"),
        rate_source_type="reference_project",
        rate_source_id=ref_rate.id,
        rate_source_label=ref_proj.name,
        source_rate=Decimal("120"),
        note="Adjusted +5 EUR/m2",
    )
    assert (await budget_repo.get_line(bline.id)).source_rate == Decimal("120")  # type: ignore[union-attr]

    # 10. pm_contingency
    contingency = await budget_repo.upsert_contingency(version.id, Decimal("5"))
    assert contingency.percentage == Decimal("5")

    # Approve version to exercise approval write path too
    await budget_svc.approve_version(version.id, approved_by=owner.id)

    # 11. pm_commitment (award + superseding contract between two third parties, pm_role="observer")
    award = await comm_repo.create_commitment(
        project_id=project.id,
        kind="award",
        certification_mode="acts",
        number="AWD-01",
        commitment_date=date(2026, 2, 1),
        contragent_id=contractor.id,
        pm_role="observer",
        value=Decimal("90000"),
        currency="EUR",
        status="confirmed",
    )
    contract = await comm_repo.create_commitment(
        project_id=project.id,
        kind="contract",
        certification_mode="acts",
        number="CTR-01",
        commitment_date=date(2026, 2, 10),
        contragent_id=contractor.id,
        pm_role="observer",
        value=Decimal("85000"),
        currency="EUR",
        supersedes_id=award.id,
        status="confirmed",
        document_id=doc_contract.id,
    )
    assert (await comm_repo.get_commitment(contract.id)).supersedes_id == award.id  # type: ignore[union-attr]
    assert (await comm_repo.get_commitment(contract.id)).document_id == doc_contract.id  # type: ignore[union-attr]

    # 12. pm_variation
    variation = await comm_repo.create_variation(
        commitment_id=contract.id,
        number="VO-01",
        amount=Decimal("6000"),
        status="approved",
        include_in_forecast=True,
    )
    assert (await comm_repo.get_variation(variation.id)).amount == Decimal("6000")  # type: ignore[union-attr]

    # 13. pm_act
    act = await comm_repo.create_act(
        commitment_id=contract.id,
        number="Act 19 #1",
        act_date=date(2026, 3, 25),
        period_start=date(2026, 3, 1),
        period_end=date(2026, 3, 25),
        period_label="2026-03",
        cumulative_value=Decimal("50000"),
        retention=Decimal("2500"),
        advance_recovery=Decimal("0"),
        is_opening=False,
        status="confirmed",
        document_id=doc_act.id,
    )
    assert (await comm_repo.get_act(act.id)).cumulative_value == Decimal("50000")  # type: ignore[union-attr]

    # 14. pm_invoice
    invoice = await comm_repo.create_invoice(
        project_id=project.id,
        commitment_id=contract.id,
        act_id=act.id,
        number="INV-2026-01",
        invoice_date=date(2026, 3, 26),
        issuer_id=contractor.id,
        recipient_id=investor.id,
        net=Decimal("50000"),
        vat=Decimal("10000"),
        currency="EUR",
        is_credit_note=False,
        is_opening=False,
        status="confirmed",
        document_id=doc_invoice.id,
    )
    assert (await comm_repo.get_invoice(invoice.id)).recipient_id == investor.id  # type: ignore[union-attr]

    # 15. pm_payment
    payment = await comm_svc.create_payment(
        project_id=project.id,
        commitment_id=contract.id,
        contragent_id=contractor.id,
        payment_date=date(2026, 3, 28),
        gross=Decimal("24000.00"),
        vat_treatment="from_settlements",
        currency="EUR",
        is_advance=False,
        is_opening=False,
        document_id=doc_payment.id,
    )

    # 16. pm_settlement
    settlement = await comm_repo.create_settlement(
        payment_id=payment.id,
        invoice_id=invoice.id,
        amount=Decimal("24000.00"),
    )
    assert (await comm_repo.get_settlement(settlement.id)).amount == Decimal("24000.00")  # type: ignore[union-attr]

    confirmed_pay = await comm_svc.confirm_payment(payment.id)
    assert confirmed_pay.net == Decimal("20000.00")
    assert confirmed_pay.vat == Decimal("4000.00")

    # 17. pm_allocation (all four target types + optional budget_line_id)
    alloc_c = await comm_repo.create_allocation(
        commitment_id=contract.id,
        activity_id=activity.id,
        budget_line_id=bline.id,
        percentage=Decimal("100"),
    )
    alloc_a = await comm_repo.create_allocation(act_id=act.id, activity_id=activity.id, amount=Decimal("50000"))
    alloc_i = await comm_repo.create_allocation(invoice_id=invoice.id, activity_id=activity.id, amount=Decimal("50000"))
    alloc_p = await comm_repo.create_allocation(payment_id=payment.id, activity_id=activity.id, amount=Decimal("20000"))
    assert len(await comm_repo.list_allocations(activity_id=activity.id)) == 4
    assert alloc_c.budget_line_id == bline.id and alloc_a.id and alloc_i.id and alloc_p.id

    # 18. pm_estimate
    estimate = await comm_repo.create_estimate(
        project_id=project.id,
        activity_id=activity.id,
        amount=Decimal("5000"),
        note="Remaining uncontracted scope",
    )
    assert (await comm_repo.get_estimate(estimate.id)).amount == Decimal("5000")  # type: ignore[union-attr]

    # 19. pm_code_note
    note = await comm_repo.create_code_note(
        project_id=project.id,
        activity_id=activity.id,
        text="Tender round 2 closed.",
        author_id=owner.id,
        noted_at=datetime(2026, 3, 29, 10, 0, tzinfo=UTC),
    )
    assert (await comm_repo.get_code_note(note.id)).text == "Tender round 2 closed."  # type: ignore[union-attr]

    # 20. pm_contragent_eik
    eik_row = await eik_repo.register(raw_eik=f"BG {_make_synthetic_eik('71625344')}", contact_id=contractor.id)
    assert (await eik_repo.get(eik_row.id)).contact_id == contractor.id  # type: ignore[union-attr]

    # Confirm all 20 model classes have rows in DB
    all_20_models = (
        PMActivity,
        PMAreaKind,
        PMProjectArea,
        PMProjectSettings,
        PMReferenceProject,
        PMReferenceArea,
        PMReferenceRate,
        PMBudgetVersion,
        PMBudgetLine,
        PMContingency,
        PMCommitment,
        PMVariation,
        PMAct,
        PMInvoice,
        PMPayment,
        PMSettlement,
        PMAllocation,
        PMEstimate,
        PMCodeNote,
        PMContragentEIK,
    )
    assert len(all_20_models) == 20
    for model in all_20_models:
        row_count = (await db_session.execute(select(func.count()).select_from(model))).scalar_one()
        assert row_count >= 1, f"Expected at least 1 row in {model.__tablename__}"

    # Hard rule R2: ZERO finance journal entries or other finance rows created!
    finance_after = await _finance_table_counts(db_session)
    assert finance_after == finance_before, (
        f"R2 violation: finance tables changed from {finance_before} to {finance_after}"
    )

    # Verify DB-level CheckConstraint negative control on pm_settlement (both act_id and invoice_id)
    async with db_session.begin_nested():
        db_session.add(
            PMSettlement(
                payment_id=payment.id,
                act_id=act.id,
                invoice_id=invoice.id,
                amount=Decimal("10.00"),
            )
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()

    # Verify DB-level CheckConstraint negative control on pm_allocation (two targets)
    async with db_session.begin_nested():
        db_session.add(
            PMAllocation(
                commitment_id=contract.id,
                act_id=act.id,
                activity_id=activity.id,
                amount=Decimal("100"),
            )
        )
        with pytest.raises(IntegrityError):
            await db_session.flush()

    # Clean up unused variable lint check
    assert proj_area.id is not None


# ── 8. API router end-to-end & permission controls (R7) ─────────────────────


@pytest.mark.asyncio
async def test_api_routes_permissions_and_end_to_end_flows(client: AsyncClient) -> None:
    """Verify API permissions (R7) and end-to-end rename/split, EIK, budget approval, and payment confirm."""
    _admin_id, admin_headers = await _register_login(client, "admin", role="admin")
    member_id, member_headers = await _register_login(client, "member", role="member")

    # Create project and add member (without financials grant initially)
    proj_resp = await client.post(
        "/api/v1/projects/",
        json={"name": f"T04a API Project {uuid.uuid4().hex[:6]}", "currency": "EUR", "region": "BG"},
        headers=admin_headers,
    )
    assert proj_resp.status_code == 201, proj_resp.text
    project_id = proj_resp.json()["id"]

    add_mem = await client.post(
        f"/api/v1/projects/{project_id}/members/",
        json={"user_id": member_id, "role": "member"},
        headers=admin_headers,
    )
    assert add_mem.status_code in (200, 201), add_mem.text

    # Negative control (R7): non-admin cannot mutate firm catalogues
    suffix = uuid.uuid4().hex[:6]
    denied_act = await client.post(
        "/api/v1/pm-cost/activities/",
        json={"code": f"API-{suffix}-01", "name": "Unauthorized"},
        headers=member_headers,
    )
    assert denied_act.status_code == 403

    # Negative control (R7): member without financials grant gets 403 on project financial endpoints
    for path in (
        f"/api/v1/pm-cost/projects/{project_id}/areas/",
        f"/api/v1/pm-cost/projects/{project_id}/budget-versions/",
        f"/api/v1/pm-cost/projects/{project_id}/payments/",
    ):
        resp = await client.get(path, headers=member_headers)
        assert resp.status_code == 403, f"Expected 403 for {path}, got {resp.status_code}"

    # Grant financials permission to member -> now allowed
    grant = await client.put(
        f"/api/v1/pm-cost/projects/{project_id}/financials/{member_id}",
        headers=admin_headers,
    )
    assert grant.status_code == 200, grant.text

    allowed_vers = await client.get(
        f"/api/v1/pm-cost/projects/{project_id}/budget-versions/",
        headers=member_headers,
    )
    assert allowed_vers.status_code == 200
    assert allowed_vers.json() == {"items": [], "total": 0}

    # Admin creates, renames (keeping ID), and splits an activity
    act_create = await client.post(
        "/api/v1/pm-cost/activities/",
        json={"code": f"API-{suffix}-10", "name": "MEP Works"},
        headers=admin_headers,
    )
    assert act_create.status_code == 201, act_create.text
    act_id = act_create.json()["id"]

    act_rename = await client.patch(
        f"/api/v1/pm-cost/activities/{act_id}",
        json={"code": f"API-{suffix}-11", "name": "MEP Installations"},
        headers=admin_headers,
    )
    assert act_rename.status_code == 200
    assert act_rename.json()["id"] == act_id
    assert act_rename.json()["name"] == "MEP Installations"

    act_split = await client.post(
        f"/api/v1/pm-cost/activities/{act_id}/split",
        json={
            "targets": [
                {"code": f"API-{suffix}-11A", "name": "HVAC"},
                {"code": f"API-{suffix}-11B", "name": "Electrical"},
            ]
        },
        headers=admin_headers,
    )
    assert act_split.status_code == 200, act_split.text
    split_body = act_split.json()
    assert split_body["replaced"]["is_active"] is False
    assert split_body["replaced"]["replaced_by"] == [
        split_body["created"][0]["id"],
        split_body["created"][1]["id"],
    ]

    # Contragent EIK registration and resolution via API
    contact_resp = await client.post(
        "/api/v1/contacts/",
        json={
            "contact_type": "subcontractor",
            "company_name": f"Synthetic API Firm {suffix}",
            "country_code": "BG",
        },
        headers=admin_headers,
    )
    assert contact_resp.status_code in (200, 201), contact_resp.text
    contact_id = contact_resp.json()["id"]

    syn_eik = _make_synthetic_eik("61524334")
    reg_eik = await client.post(
        "/api/v1/pm-cost/contragent-eiks/",
        json={"eik": f"BG {syn_eik[:3]} {syn_eik[3:]}", "contact_id": contact_id},
        headers=admin_headers,
    )
    assert reg_eik.status_code == 201, reg_eik.text
    assert reg_eik.json()["eik"] == syn_eik

    res_plain = await client.get(
        "/api/v1/pm-cost/contragent-eiks/resolve", params={"eik": syn_eik}, headers=member_headers
    )
    res_bg = await client.get(
        "/api/v1/pm-cost/contragent-eiks/resolve",
        params={"eik": f"bg {syn_eik}"},
        headers=member_headers,
    )
    assert res_plain.status_code == 200 and res_bg.status_code == 200
    assert res_plain.json()["contact_id"] == contact_id
    assert res_bg.json()["contact_id"] == contact_id

    # Bad checksum returns 422
    res_bad = await client.get(
        "/api/v1/pm-cost/contragent-eiks/resolve",
        params={"eik": _wrong_checksum_eik(syn_eik)},
        headers=member_headers,
    )
    assert res_bad.status_code == 422

    # Payment confirm API: 422 without VAT treatment / settlements, 200 with no_vat
    pay_bad = await client.post(
        f"/api/v1/pm-cost/projects/{project_id}/payments/",
        json={"payment_date": "2026-04-01", "gross": "5000.00"},
        headers=member_headers,
    )
    assert pay_bad.status_code == 201, pay_bad.text
    bad_confirm = await client.post(
        f"/api/v1/pm-cost/projects/{project_id}/payments/{pay_bad.json()['id']}/confirm",
        headers=member_headers,
    )
    assert bad_confirm.status_code == 422

    pay_ok = await client.post(
        f"/api/v1/pm-cost/projects/{project_id}/payments/",
        json={"payment_date": "2026-04-02", "gross": "5000.00", "vat_treatment": "no_vat"},
        headers=member_headers,
    )
    assert pay_ok.status_code == 201, pay_ok.text
    ok_confirm = await client.post(
        f"/api/v1/pm-cost/projects/{project_id}/payments/{pay_ok.json()['id']}/confirm",
        headers=member_headers,
    )
    assert ok_confirm.status_code == 200, ok_confirm.text
    assert Decimal(ok_confirm.json()["net"]) == Decimal("5000.00")
    assert Decimal(ok_confirm.json()["vat"]) == Decimal("0.00")
    assert ok_confirm.json()["status"] == "confirmed"

    # End-to-end budget approval freeze via HTTP API
    kind_resp = await client.post(
        "/api/v1/pm-cost/area-kinds/",
        json={"code": f"rzp_{suffix}", "name": "РЗП тест", "sort_order": 1, "is_default_rzp": False},
        headers=admin_headers,
    )
    assert kind_resp.status_code == 201, kind_resp.text
    kind_id = kind_resp.json()["id"]

    settings_resp = await client.put(
        f"/api/v1/pm-cost/projects/{project_id}/settings",
        json={"currency": "EUR", "rzp_area_kind_id": kind_id},
        headers=member_headers,
    )
    assert settings_resp.status_code == 200, settings_resp.text

    area_resp = await client.post(
        f"/api/v1/pm-cost/projects/{project_id}/areas/",
        json={"area_kind_id": kind_id, "label": "RZP", "area_m2": "10000"},
        headers=member_headers,
    )
    assert area_resp.status_code == 201, area_resp.text
    area_id = area_resp.json()["id"]

    ver_resp = await client.post(
        f"/api/v1/pm-cost/projects/{project_id}/budget-versions/",
        json={"name": "Original", "kind": "original"},
        headers=member_headers,
    )
    assert ver_resp.status_code == 201, ver_resp.text
    ver_id = ver_resp.json()["id"]

    line_resp = await client.post(
        f"/api/v1/pm-cost/projects/{project_id}/budget-versions/{ver_id}/lines/",
        json={
            "activity_id": split_body["created"][0]["id"],
            "label": "HVAC per RZP",
            "basis_type": "area_kinds",
            "basis_area_kind_ids": [kind_id],
            "rate": "50",
        },
        headers=member_headers,
    )
    assert line_resp.status_code == 201, line_resp.text

    approve_resp = await client.post(
        f"/api/v1/pm-cost/projects/{project_id}/budget-versions/{ver_id}/approve",
        headers=member_headers,
    )
    assert approve_resp.status_code == 200, approve_resp.text
    assert Decimal(approve_resp.json()["rzp_area_at_approval"]) == Decimal("10000")

    # Change area after approval -> approved version's stored snapshot stays 10,000
    patch_area = await client.patch(
        f"/api/v1/pm-cost/projects/{project_id}/areas/{area_id}",
        json={"area_m2": "11500"},
        headers=member_headers,
    )
    assert patch_area.status_code == 200, patch_area.text

    lines_after = await client.get(
        f"/api/v1/pm-cost/projects/{project_id}/budget-versions/{ver_id}/lines/",
        headers=member_headers,
    )
    assert lines_after.status_code == 200
    assert Decimal(lines_after.json()["items"][0]["basis_quantity_at_approval"]) == Decimal("10000")

    recalc_resp = await client.post(
        f"/api/v1/pm-cost/projects/{project_id}/budget-versions/{ver_id}/recalculate",
        json={"name": "Working design draft", "kind": "working_design"},
        headers=member_headers,
    )
    assert recalc_resp.status_code == 201, recalc_resp.text
    assert recalc_resp.json()["status"] == "draft"
    assert recalc_resp.json()["created_from_version_id"] == ver_id

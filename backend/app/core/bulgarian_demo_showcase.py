"""Example records for the complete Bulgarian walkthrough, one group per module.

The complete template (``template.module_showcase``) builds on the same base
project as the other Bulgarian examples (bill, schedule, tender, invoices, site
records and files) and then adds a small, coherent set of records to most of
the project modules, so every screen in the sidebar opens on something to look
at instead of an empty state.

Rules every group follows:

* Project-scoped rows only. Firm-wide registers (contacts, the equipment fleet,
  subcontractor and vendor directories, cost catalogues) are never touched, so
  opening a demo cannot leave fictional firms or people in a firm's real lists.
* No e-mail addresses, credentials, outbound messages or real people. Every
  person is a role ("Технически ръководител") or a fictional firm ("ДЕМО ...").
* Every row carries the demo markers where the table has a metadata column.
* Each group runs in its own savepoint. If one module's tables ever drift from
  what a group writes, that group is rolled back and recorded as skipped in the
  project's metadata, and the rest of the walkthrough still opens. The tests
  assert that nothing is skipped.
* Nothing here commits: the install request owns the transaction.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import Date, DateTime, Numeric, String, Text
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import GUID

logger = logging.getLogger(__name__)

NOTE = "Демонстрационен запис: участниците, количествата и сумите са измислени."


@dataclass
class ShowcaseContext:
    session: AsyncSession
    project: Any
    owner_id: uuid.UUID
    today: date
    template: Any
    boq: Any
    positions: list[list[Any]]
    schedule: Any
    activities: list[Any]
    upload_base: Path | None = None
    refs: dict[str, Any] = field(default_factory=dict)

    # ── dates ────────────────────────────────────────────────────────────
    def date(self, offset: int) -> date:
        return self.today + timedelta(days=offset)

    def day(self, offset: int) -> str:
        return self.date(offset).isoformat()

    def dt(self, offset: int, hour: int = 9, minute: int = 0) -> datetime:
        return datetime.combine(self.date(offset), time(hour, minute), UTC)

    def period(self, months_back: int) -> str:
        """``YYYY-MM`` for the month ``months_back`` months before today."""
        year, month = self.today.year, self.today.month - months_back
        while month <= 0:
            month += 12
            year -= 1
        return f"{year:04d}-{month:02d}"

    # ── rows ─────────────────────────────────────────────────────────────
    def meta(self, **extra: Any) -> dict:
        return {
            "demo_id": self.template.demo_id,
            "demo_template": self.template.key,
            "is_demo": True,
            **extra,
        }

    @property
    def tag(self) -> str:
        """Short per-project suffix for codes a module keeps unique firm-wide."""
        return self.project.id.hex[:6].upper()

    @property
    def section_totals(self) -> list[Decimal]:
        return [sum((Decimal(p.total) for p in rows), Decimal(0)) for rows in self.positions]

    @property
    def net_total(self) -> Decimal:
        return sum(self.section_totals, Decimal(0))

    def add(self, model: type, **values: Any) -> Any:
        """Add one row, filling project, author and demo markers it can take.

        Values are coerced to what each column stores, so a group can pass a
        ``date`` to a text date column, a UUID to a plain string column, or a
        decimal string to a numeric one, without knowing how every module
        happened to declare its columns.
        """
        mapper = sa_inspect(model)
        attrs = {prop.key: prop for prop in mapper.column_attrs}
        if "id" in attrs and "id" not in values:
            values["id"] = uuid.uuid4()
        if "project_id" in attrs and "project_id" not in values:
            values["project_id"] = self.project.id
        if "created_by" in attrs and "created_by" not in values:
            values["created_by"] = self.owner_id
        if "metadata_" in attrs and "metadata_" not in values:
            values["metadata_"] = self.meta()
        for key, value in list(values.items()):
            prop = attrs.get(key)
            if prop is None:
                raise AttributeError(f"{model.__name__} has no column attribute {key!r}")
            values[key] = _coerce(prop.columns[0].type, value)
        row = model(**values)
        self.session.add(row)
        return row


def _coerce(column_type: Any, value: Any) -> Any:
    if value is None:
        return None
    if isinstance(column_type, GUID):
        return value
    if isinstance(column_type, DateTime):
        if isinstance(value, datetime):
            return value
        if isinstance(value, date):
            return datetime.combine(value, time(9), UTC)
        if isinstance(value, str):
            return datetime.fromisoformat(value)
        return value
    if isinstance(column_type, Date):
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, str):
            return date.fromisoformat(value)
        return value
    if isinstance(column_type, Numeric):
        if isinstance(value, (str, int, float)):
            return Decimal(str(value))
        return value
    if isinstance(column_type, (String, Text)):
        if isinstance(value, uuid.UUID):
            return str(value)
        if isinstance(value, datetime):
            return value.isoformat()
        if isinstance(value, date):
            return value.isoformat()
        if isinstance(value, Decimal):
            return format(value, "f")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return str(value)
    return value


def _money(value: Decimal | str | int) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"))


# ══ Project, team and communication ═══════════════════════════════════════


async def _project_frame(ctx: ShowcaseContext) -> None:
    from app.modules.projects.models import ProjectMilestone, ProjectWBS

    milestones = (
        ("Разрешение за строеж", "permit", -270, -268, "completed", None),
        ("Акт обр. 2а — откриване на строителна площадка", "start", -262, -262, "completed", None),
        ("Завършен подземен паркинг", "payment", -150, -152, "completed", "15"),
        ("Груб строеж на блок А и блок Б (Акт 14)", "payment", 30, None, "pending", "35"),
        ("Завършени фасади и покриви", "payment", 160, None, "pending", "20"),
        ("Протокол обр. 15 — установяване годността за приемане", "handover", 255, None, "pending", "20"),
        ("Удостоверение за въвеждане в експлоатация (Акт 16)", "handover", 285, None, "pending", "10"),
    )
    for name, kind, planned, actual, status, pct in milestones:
        ctx.add(
            ProjectMilestone,
            name=f"ДЕМО — {name}",
            milestone_type=kind,
            planned_date=ctx.day(planned),
            actual_date=ctx.day(actual) if actual is not None else None,
            status=status,
            linked_payment_pct=pct,
        )
    root = ctx.add(ProjectWBS, code="1", name="ЖК „Витоша“", level=0, sort_order=0, wbs_type="cost")
    for index, ((title, _), total) in enumerate(zip(ctx.template.sections, ctx.section_totals, strict=True), 1):
        ctx.add(
            ProjectWBS,
            parent_id=root.id,
            code=f"1.{index}",
            name=title,
            level=1,
            sort_order=index,
            wbs_type="cost",
            planned_cost=format(_money(total), "f"),
        )


async def _team_roster(ctx: ShowcaseContext) -> None:
    from sqlalchemy import select

    from app.modules.teams.models import RosterMember, Team

    team = await ctx.session.scalar(select(Team).where(Team.project_id == ctx.project.id, Team.is_default.is_(True)))
    people = (
        ("Ръководител проект", "ДЕМО Проектен мениджмънт", "management", "project_manager", 100),
        ("Технически ръководител — блок А", "ДЕМО Строител", "general", "site_manager", 100),
        ("Технически ръководител — блок Б", "ДЕМО Строител", "general", "site_manager", 100),
        ("Координатор по безопасност и здраве", "ДЕМО Строител", "safety", "hse_officer", 50),
        ("Строителен надзор — конструкции", "ДЕМО Надзор", "structural", "inspector", 40),
        ("Отговорник по качеството", "ДЕМО Строител", "quality", "qa_manager", 60),
        ("Бригадир кофраж и армировка", "ДЕМО Конструкции", "concrete", "foreman", 100),
        ("Електротехник", "ДЕМО Инсталации", "electrical", "worker", 100),
    )
    for index, (name, company, trade, role, allocation) in enumerate(people):
        ctx.add(
            RosterMember,
            team_id=team.id if team else None,
            display_name=f"ДЕМО — {name}",
            company_name=company,
            trade=trade,
            site_role=role,
            starts_on=ctx.date(-260 + index * 10),
            allocation_percent=allocation,
            notes=NOTE,
        )


async def _meetings(ctx: ShowcaseContext) -> None:
    from sqlalchemy import select

    from app.modules.meetings.models import Meeting, MeetingActionItem

    first = await ctx.session.scalar(select(Meeting).where(Meeting.project_id == ctx.project.id))
    extra = (
        ("DEMO-02", "progress", "ДЕМО — месечен преглед с инвеститора", -30, "completed"),
        ("DEMO-03", "safety", "ДЕМО — инструктаж и проверка по безопасност", -9, "completed"),
        ("DEMO-04", "design", "ДЕМО — координация ВиК / ОВК / Електро, блок Б", 5, "scheduled"),
    )
    meetings = [first] if first else []
    for number, kind, title, offset, status in extra:
        meetings.append(
            ctx.add(
                Meeting,
                meeting_number=number,
                meeting_type=kind,
                title=title,
                meeting_date=ctx.day(offset),
                location="София — офис на обекта",
                chairperson_id=ctx.owner_id,
                status=status,
                minutes=NOTE if status == "completed" else None,
            )
        )
    await ctx.session.flush()
    origin = meetings[0]
    actions = (
        ("Предаване на актуализиран график за фасадата", 6, "open", "Технически ръководител"),
        ("Протокол за повторна проверка на защитния слой", 2, "open", "Отговорник по качеството"),
        ("Оферта за допълнителна хидроизолация на рампата", -3, "closed", "ДЕМО Строител"),
    )
    for description, offset, status, owner in actions:
        ctx.add(
            MeetingActionItem,
            origin_meeting_id=origin.id,
            description=description,
            owner_name=owner,
            due_date=ctx.day(offset),
            status=status,
        )
    # The meeting screen and its "open actions" list read the action items,
    # attendees and agenda stored on the meeting itself.
    attendees = [
        {"name": "Ръководител проект", "company": "ДЕМО Проектен мениджмънт", "status": "present"},
        {"name": "Технически ръководител", "company": "ДЕМО Строител", "status": "present"},
        {"name": "Строителен надзор", "company": "ДЕМО Надзор", "status": "present"},
        {"name": "Проектант ОВК", "company": "ДЕМО Проектанти", "status": "excused"},
    ]
    agenda = [
        {"number": "1", "topic": "Напредък на конструкцията", "presenter": "Технически ръководител"},
        {"number": "2", "topic": "Качество: защитен слой на плоча +9.00", "presenter": "Строителен надзор"},
        {"number": "3", "topic": "Фасада: сравнение на офертите", "presenter": "Ръководител проект"},
    ]
    for meeting in meetings:
        meeting.attendees = attendees
        meeting.agenda_items = agenda
        meeting.action_items = (
            [
                {
                    "description": description,
                    "owner_id": str(ctx.owner_id),
                    "due_date": ctx.day(offset),
                    "status": "completed" if status == "closed" else "open",
                }
                for description, offset, status, _owner in actions
            ]
            if meeting is origin
            else []
        )


async def _rfi(ctx: ShowcaseContext) -> None:
    from app.modules.rfi.models import RFI

    rfis = (
        ("DEMO-RFI-02", "Детайл на фугата между блок А и блок Б", "Конструкции", "answered", -18, -11),
        ("DEMO-RFI-03", "Тип на противопожарните врати към паркинга", "Архитектура / ПБ", "open", -4, 6),
        ("DEMO-RFI-04", "Разположение на табла в общите части", "Електро", "closed", -40, -33),
    )
    for number, subject, discipline, status, raised, due in rfis:
        ctx.add(
            RFI,
            rfi_number=number,
            subject=subject,
            question=f"{NOTE} Моля за потвърждение на проектното решение: {subject.lower()}.",
            raised_by=ctx.owner_id,
            assigned_to=ctx.owner_id,
            status=status,
            priority="normal",
            discipline=discipline,
            date_required=ctx.day(due),
            response_due_date=ctx.day(due),
            official_response="Потвърждава се решението по проекта; виж приложения детайл."
            if status != "open"
            else None,
        )


async def _interfaces(ctx: ShowcaseContext) -> None:
    from app.modules.interface_management.models import InterfaceAction, InterfaceRecord

    rows = (
        ("IF-001", "Отвори в плочата за шахтите на ОВК", "physical", "Конструкции", "ОВК", "agreed", "high"),
        (
            "IF-002",
            "Захранване на асансьорите — табло и кабелни трасета",
            "functional",
            "Електро",
            "Асансьори",
            "in_progress",
            "high",
        ),
        ("IF-003", "Връзка на фасадната система с дограмата", "physical", "Фасада", "Дограма", "open", "medium"),
        ("IF-004", "Предаване на сутерена за ВиК монтаж", "schedule", "Груб строеж", "ВиК", "closed", "medium"),
    )
    for index, (ref, title, kind, d_from, d_to, status, priority) in enumerate(rows):
        record = ctx.add(
            InterfaceRecord,
            reference=f"DEMO-{ref}",
            title=title,
            description=NOTE,
            owner_party=f"ДЕМО {d_from}",
            accepter_party=f"ДЕМО {d_to}",
            discipline_from=d_from,
            discipline_to=d_to,
            interface_type=kind,
            status=status,
            priority=priority,
            need_by_date=ctx.date(-20 + index * 15),
            agreed_date=ctx.date(-25 + index * 15) if status in ("agreed", "closed") else None,
            closed_date=ctx.date(-10) if status == "closed" else None,
            location="Блок Б" if index % 2 else "Блок А",
            sort_order=index,
        )
        await ctx.session.flush()
        ctx.add(
            InterfaceAction,
            interface_id=record.id,
            description=f"Съгласуване на детайла: {title.lower()}",
            action_party=f"ДЕМО {d_to}",
            due_date=ctx.date(-15 + index * 15),
            status="done" if status in ("agreed", "closed") else "open",
        )


async def _correspondence(ctx: ShowcaseContext) -> None:
    from app.modules.correspondence.models import Correspondence

    rows = (
        ("DEMO-OUT-001", "outgoing", "letter", "Уведомление за започване на фасадните работи", -12, "closed"),
        ("DEMO-IN-001", "incoming", "letter", "Становище на електроразпределителното дружество", -20, "open"),
        ("DEMO-OUT-002", "outgoing", "notice", "Уведомление за забавяне на доставката на асансьорите", -6, "open"),
        (
            "DEMO-IN-002",
            "incoming",
            "memo",
            "Бележки на строителния надзор след проверка на плоча +6.00",
            -15,
            "closed",
        ),
        ("DEMO-OUT-003", "outgoing", "report", "Месечен доклад за напредъка до инвеститора", -2, "open"),
    )
    for ref, direction, kind, subject, offset, status in rows:
        ctx.add(
            Correspondence,
            reference_number=ref,
            direction=direction,
            subject=subject,
            correspondence_type=kind,
            date_sent=ctx.day(offset) if direction == "outgoing" else None,
            date_received=ctx.day(offset) if direction == "incoming" else None,
            status=status,
            response_required_by=ctx.day(offset + 14) if status == "open" else None,
            notes=NOTE,
        )


async def _phone_log(ctx: ShowcaseContext) -> None:
    from app.modules.phonelog.models import PhoneLog

    calls = (
        ("outbound", "Доставчикът на бетон потвърди смяна в 7:00 за плоча +9.00.", 240, -1),
        ("inbound", "Надзорът иска протокол от повторната проверка на защитния слой.", 180, -2),
        ("inbound", "Купувач от блок А пита за промяна на разпределението на ап. 7.", 420, -5),
    )
    for direction, summary, seconds, offset in calls:
        ctx.add(
            PhoneLog,
            direction=direction,
            channel="phone",
            parties=["Технически ръководител", "Външна страна (ДЕМО)"],
            occurred_at=ctx.dt(offset, 10).isoformat(),
            duration_seconds=seconds,
            transcript=f"{NOTE} {summary}",
            summary=summary,
            instructions=[],
            word_count=len(summary.split()),
            status="logged",
        )


# ══ Documents ═════════════════════════════════════════════════════════════


async def _cde(ctx: ShowcaseContext) -> None:
    from app.modules.cde.models import DocumentContainer, DocumentRevision

    rows = (
        ("ARC", "DR", "A-101", "Архитектура — разпределение типов етаж, блок А", "published", "A1", 3),
        ("STR", "DR", "S-201", "Конструкции — кофражен план плоча +9.00, блок Б", "shared", "S2", 2),
        ("MEP", "DR", "M-301", "ОВК — вентилация на подземния паркинг", "shared", "S2", 2),
        ("ELE", "SP", "E-401", "Електро — спецификация на табла", "wip", "S0", 1),
        ("ARC", "RP", "A-901", "Паспорт на сградата — чернова", "wip", "S0", 1),
    )
    for index, (discipline, form, number, title, state, suitability, revisions) in enumerate(rows, 1):
        code = f"VIT-DEMO-ZZ-{form}-{discipline}-{number}"
        container = ctx.add(
            DocumentContainer,
            container_code=code,
            originator_code="DEMO",
            functional_breakdown="VIT",
            spatial_breakdown="ZZ",
            form_code=form,
            discipline_code=discipline,
            sequence_number=f"{index:04d}",
            cde_state=state,
            suitability_code=suitability,
            title=title,
            description=NOTE,
        )
        await ctx.session.flush()
        last = None
        for number_ in range(1, revisions + 1):
            preliminary = state != "published" or number_ < revisions
            last = ctx.add(
                DocumentRevision,
                container_id=container.id,
                revision_code=f"P{number_:02d}" if preliminary else f"C{number_:02d}",
                revision_number=number_,
                is_preliminary=preliminary,
                file_name=f"{code}_P{number_:02d}.pdf",
                file_size="0",
                mime_type="application/pdf",
                status="approved" if not preliminary else "draft",
                change_summary="Първоначално издаване" if number_ == 1 else "Отразени бележки от координацията",
            )
        await ctx.session.flush()
        container.current_revision_id = last.id


async def _submittals(ctx: ShowcaseContext) -> None:
    from app.modules.submittals.models import Submittal

    rows = (
        ("SUB-001", "Фасадна топлоизолационна система — технически лист", "product_data", "approved", "Фасада"),
        ("SUB-002", "PVC дограма — мостра на профила и стъклопакета", "sample", "under_review", "Дограма"),
        ("SUB-003", "Армировъчни детайли на плоча +9.00", "shop_drawing", "approved_as_noted", "Конструкции"),
        ("SUB-004", "Асансьори — технически параметри", "product_data", "submitted", "Асансьори"),
        ("SUB-005", "Протокол от изпитване на бетонови кубчета", "test_report", "approved", "Конструкции"),
    )
    for index, (number, title, kind, status, discipline) in enumerate(rows):
        ctx.add(
            Submittal,
            submittal_number=f"DEMO-{number}",
            title=title,
            spec_section=f"0{index + 3} 00 00",
            submittal_type=kind,
            status=status,
            submitted_by_org="ДЕМО Строител",
            date_submitted=ctx.day(-30 + index * 5),
            date_required=ctx.day(-16 + index * 5),
            date_returned=ctx.day(-20 + index * 5) if status.startswith("approved") else None,
            discipline=discipline,
            supplier="ДЕМО доставчик",
            long_lead=kind == "product_data" and index == 3,
            lead_time_weeks=16 if index == 3 else None,
        )


async def _transmittals(ctx: ShowcaseContext) -> None:
    from app.modules.transmittals.models import Transmittal, TransmittalItem, TransmittalRecipient

    rows = (
        ("TR-001", "Работни чертежи — конструкции блок Б", "for_construction", "issued", -14),
        ("TR-002", "Чертежи на фасадата за ценова оферта", "for_tender", "issued", -25),
        ("TR-003", "Проект за ОВК на паркинга за одобрение", "for_approval", "draft", 0),
    )
    for number, subject, purpose, status, offset in rows:
        transmittal = ctx.add(
            Transmittal,
            transmittal_number=f"DEMO-{number}",
            subject=subject,
            purpose_code=purpose,
            issued_date=ctx.day(offset) if status == "issued" else None,
            response_due_date=ctx.day(offset + 10),
            status=status,
            cover_note=NOTE,
            is_locked=status == "issued",
        )
        await ctx.session.flush()
        ctx.add(
            TransmittalRecipient,
            transmittal_id=transmittal.id,
            recipient_name="ДЕМО Строител — технически ръководител",
            action_required="Запознаване и изпълнение",
        )
        for item in range(1, 3):
            ctx.add(
                TransmittalItem,
                transmittal_id=transmittal.id,
                item_number=item,
                description=f"{subject} — лист {item}",
            )


async def _source_data(ctx: ShowcaseContext) -> None:
    from app.modules.source_data.models import SourceChecklistItem, SourceDocument

    docs = (
        ("Разрешение за строеж", "permit", "Район „Витоша“ — ДЕМО", -280, None, "verified"),
        ("Геоложки доклад", "geotech", "ДЕМО Геотехника", -330, None, "verified"),
        ("Геодезическо заснемане", "survey", "ДЕМО Геодезия", -340, None, "received"),
        ("Становище за присъединяване към ЕРМ", "tech_conditions", "ДЕМО Електроразпределение", -300, 60, "received"),
        ("Нотариален акт за собственост на имота", "title_deed", "ДЕМО Възложител", -400, None, "verified"),
        ("Становище на пожарната безопасност", "approval", "ДЕМО ПБЗН", None, None, "requested"),
    )
    created = {}
    for name, kind, authority, issued, valid, status in docs:
        created[kind] = ctx.add(
            SourceDocument,
            name=f"ДЕМО — {name}",
            doc_type=kind,
            owner="ДЕМО Възложител",
            authority=authority,
            identifier=f"DEMO-{kind.upper()[:4]}-001",
            issued_at=ctx.date(issued) if issued is not None else None,
            valid_until=ctx.date(valid) if valid is not None else None,
            blocks_schedule=kind in ("permit", "tech_conditions"),
            status=status,
            notes=NOTE,
        )
    await ctx.session.flush()
    for label, kind, status in (
        ("Разрешение за строеж", "permit", "satisfied"),
        ("Геоложки доклад", "geotech", "satisfied"),
        ("Становище по пожарна безопасност", "approval", "pending"),
        ("Технически условия за ВиК", "tech_conditions", "pending"),
    ):
        ctx.add(
            SourceChecklistItem,
            label=label,
            required=True,
            doc_type=kind,
            satisfied_by_id=created[kind].id if status == "satisfied" else None,
            status=status,
        )


async def _review_authority(ctx: ShowcaseContext) -> None:
    from app.modules.review_authority.models import Remark, ReviewCycle

    cycle = ctx.add(
        ReviewCycle,
        authority_name="ДЕМО — Направление „Архитектура и градоустройство“",
        authority_kind="technical_review",
        submission_ref="DEMO-ОВС-2026-01",
        current_document_version="Ревизия 2",
        status="under_review",
        opened_at=ctx.dt(-21),
        due_at=ctx.dt(21),
        sla_days=42,
        jurisdiction="BG",
        notes=NOTE,
    )
    await ctx.session.flush()
    remarks = (
        ("Част Архитектура", "Да се покаже достъпна среда към входа на блок Б.", "has_norm_ref", "major", "open"),
        (
            "Част ПБ",
            "Да се уточни класът по реакция на огън на фасадната изолация.",
            "has_norm_ref",
            "blocking",
            "responded",
        ),
        (
            "Част Паркоустройство",
            "Да се добави схема на дървесната растителност.",
            "clarification",
            "minor",
            "accepted",
        ),
    )
    for ordinal, (section, text, classification, severity, status) in enumerate(remarks, 1):
        ctx.add(
            Remark,
            cycle_id=cycle.id,
            ordinal=ordinal,
            section=section,
            text=text,
            classification=classification,
            severity=severity,
            status=status,
            response_text="Отразено в ревизия 2 на проекта." if status != "open" else None,
            responded_at=ctx.dt(-5) if status != "open" else None,
        )


# ══ Quality ═══════════════════════════════════════════════════════════════


async def _inspections(ctx: ShowcaseContext) -> None:
    from app.modules.inspections.models import QualityInspection

    rows = (
        ("concrete_pour", "Приемане на армировката преди бетониране — плоча +6.00, блок А", "completed", "pass", -16),
        ("concrete_pour", "Приемане на армировката — плоча +9.00, блок Б", "failed", "fail", -1),
        ("waterproofing", "Хидроизолация на подземните стени — участък 2", "completed", "pass", -140),
        ("structural", "Геометрия на колони и стени — етаж 3, блок А", "completed", "partial", -8),
        ("mep", "Скрити ВиК инсталации — сутерен", "scheduled", None, 4),
        ("fire_safety", "Противопожарни уплътнения при шахтите", "scheduled", None, 12),
    )
    for index, (kind, title, status, result, offset) in enumerate(rows, 1):
        ctx.add(
            QualityInspection,
            inspection_number=f"DEMO-INS-{index:03d}",
            inspection_type=kind,
            title=title,
            description=NOTE,
            location="Блок Б" if "Б" in title else "Блок А",
            inspector_id=ctx.owner_id,
            inspection_date=ctx.day(offset),
            status=status,
            result=result,
            checklist_data=[
                {"item": "Съответствие с одобрения проект", "status": "pass" if result != "fail" else "fail"},
                {"item": "Протоколи и сертификати за материалите", "status": "pass"},
            ],
        )


async def _ncr(ctx: ShowcaseContext) -> None:
    from app.modules.ncr.models import NCR

    rows = (
        (
            "Недостатъчен защитен бетонен слой — плоча +9.00, блок Б",
            "workmanship",
            "major",
            "corrective_action",
            "1200",
            2,
        ),
        ("Бетон с отклонение по консистенция при доставка", "material", "minor", "closed", "0", 0),
        ("Липсващ сертификат за партида армировка", "documentation", "minor", "under_review", None, 0),
    )
    for index, (title, kind, severity, status, cost, delay) in enumerate(rows, 1):
        ctx.add(
            NCR,
            ncr_number=f"DEMO-NCR-{index:03d}",
            title=title,
            description=f"{NOTE} {title}.",
            ncr_type=kind,
            severity=severity,
            root_cause="Недостатъчен брой дистанционери при монтажа." if index == 1 else None,
            root_cause_category="workmanship" if index == 1 else None,
            corrective_action="Поставяне на дистанционери и повторна проверка." if index == 1 else None,
            status=status,
            cost_impact=cost,
            schedule_impact_days=delay,
            location_description="Блок Б, кота +9.00" if index == 1 else "Обект",
        )


async def _construction_control(ctx: ShowcaseContext) -> None:
    from app.modules.construction_control.models import (
        AcceptanceCriterion,
        AsBuiltRecord,
        HandoverPackage,
        HoldGate,
        Inspection,
        MaterialRecord,
        TestResult,
    )

    cover = ctx.add(
        AcceptanceCriterion,
        code="DEMO-AC-01",
        title="Защитен бетонен слой на плочи",
        standard_ref="БДС EN 1992-1-1 (учебно)",
        discipline="structural",
        category="Армировка",
        characteristic="Бетонно покритие",
        method="Измерване с покритомер в 10 точки на участък",
        unit="mm",
        acceptance_rule="min",
        nominal_value="35",
        tolerance_lower="30",
    )
    strength = ctx.add(
        AcceptanceCriterion,
        code="DEMO-AC-02",
        title="Якост на натиск на бетон C25/30",
        standard_ref="БДС EN 206 (учебно)",
        discipline="structural",
        category="Бетон",
        characteristic="Якост на 28 дни",
        method="Изпитване на кубчета 150 mm",
        unit="MPa",
        acceptance_rule="min",
        nominal_value="30",
    )
    await ctx.session.flush()
    material = ctx.add(
        MaterialRecord,
        record_number="DEMO-MAT-001",
        name="Армировъчна стомана B500B, Ø12–Ø20",
        material_type="rebar",
        spec_grade="B500B",
        manufacturer="ДЕМО Стоманодобив",
        supplier="ДЕМО Метали",
        cert_type="3.1",
        cert_number="DEMO-31-4471",
        cert_issuer="ДЕМО Стоманодобив",
        ce_marking=True,
        batch_number="DEMO-B-2026-118",
        quantity="86",
        unit="т",
        status="submitted",
        received_at=ctx.day(-12),
    )
    ctx.add(
        MaterialRecord,
        record_number="DEMO-MAT-002",
        name="Бетон C25/30 XC1 S3",
        material_type="concrete",
        spec_grade="C25/30",
        supplier="ДЕМО Бетонов възел",
        cert_type="dop",
        dop_number="DEMO-DoP-C2530",
        ce_marking=True,
        quantity="2900",
        unit="м³",
        status="draft",
    )
    first = ctx.add(
        Inspection,
        inspection_number="DEMO-CC-001",
        inspection_type="hidden_works",
        party_role="qc",
        intervention_point="hold",
        title="Скрити работи — армировка плоча +9.00, блок Б",
        location_description="Блок Б, кота +9.00",
        activity_id=ctx.activities[2].id,
        criterion_id=cover.id,
        status="failed",
        result="fail",
        measured_value="25",
        result_notes="Измерен защитен слой 25 mm при изискване 35 mm.",
        scheduled_at=ctx.day(-1),
        performed_at=ctx.day(-1),
        performed_by=ctx.owner_id,
    )
    ctx.add(
        Inspection,
        inspection_number="DEMO-CC-002",
        inspection_type="mir",
        party_role="qa",
        intervention_point="review",
        title="Приемане на материали — армировка партида DEMO-B-2026-118",
        status="scheduled",
        scheduled_at=ctx.day(2),
    )
    await ctx.session.flush()
    ctx.add(
        TestResult,
        result_number="DEMO-TR-001",
        title="Кубчета от плоча +6.00, блок А — 28 дни",
        material_record_id=material.id,
        criterion_id=strength.id,
        sample_id="DEMO-K-118/1-3",
        test_method="БДС EN 12390-3",
        lab_name="ДЕМО Лаборатория",
        is_accredited=True,
        measured_value="34.8",
        unit="MPa",
        specimen_age_days=28,
        status="recorded",
        result="pass",
        sampled_at=ctx.day(-44),
        tested_at=ctx.day(-16),
    )
    ctx.add(
        HoldGate,
        gate_number="DEMO-HP-001",
        point_type="hold",
        title="Бетониране на плоча +9.00 само след прието армиране",
        required_party_role="qa",
        inspection_id=first.id,
        criterion_id=cover.id,
        attached_kind="activity",
        attached_id=ctx.activities[2].id,
        blocks_progress=True,
        status="pending",
    )
    ctx.add(
        AsBuiltRecord,
        record_number="DEMO-AB-001",
        title="Екзекутивно заснемане — кота плоча +6.00, блок А",
        discipline="structural",
        location_description="Блок А, кота +6.00",
        capture_method="total_station",
        instrument="Тотална станция (ДЕМО)",
        accuracy_class="survey",
        accuracy_value="3",
        accuracy_unit="mm",
        coordinate_system="BGS2005",
        survey_date=ctx.day(-14),
        surveyed_by="ДЕМО Геодезия",
        measured_value="6.004",
        deviation_value="0.004",
        tolerance_result="pass",
        status="surveyed",
    )
    ctx.add(
        HandoverPackage,
        package_number="DEMO-HO-001",
        title="Предаване на подземния паркинг за инсталации",
        completion_regime="practical",
        completion_type="sectional",
        section_ref="Сутерен",
        status="draft",
        gating_state="blocked",
        open_ncr_count=1,
        unreleased_hold_count=1,
        completeness_pct=60,
    )


async def _punch_extra(ctx: ShowcaseContext) -> None:
    from app.modules.punchlist.models import PunchItem

    rows = (
        ("Пукнатина в мазилката на стълбището, блок А", "Довършителни работи", "Мазилки", "medium", "open", 10),
        ("Липсваща противопожарна маншета при шахта ВК-3", "Пожарна безопасност", "ВиК", "high", "in_progress", 3),
        ("Неуплътнена фуга при прозорец, ап. А-12", "Фасада и дограма", "Дограма", "low", "resolved", -2),
        ("Повредена хидроизолация при рампата на паркинга", "Хидроизолация", "Хидроизолация", "high", "verified", -12),
    )
    for title, category, trade, priority, status, due in rows:
        ctx.add(
            PunchItem,
            title=f"ДЕМО — {title}",
            description=NOTE,
            priority=priority,
            status=status,
            due_date=ctx.dt(due),
            category=category,
            trade=trade,
            assigned_to=str(ctx.owner_id),
            rework_cost_currency="EUR",
        )


async def _forms(ctx: ShowcaseContext) -> None:
    from app.modules.forms.models import FormSubmission, FormTemplate

    fields = [
        {"key": "s1", "type": "section", "label": "Общи данни"},
        {"key": "location", "type": "short_text", "label": "Участък / етаж", "required": True},
        {"key": "cover", "type": "number", "label": "Измерен защитен слой", "unit": "mm"},
        {"key": "spacers", "type": "pass_fail_na", "label": "Дистанционери по проект"},
        {"key": "laps", "type": "pass_fail_na", "label": "Снаждания и анкериране"},
        {"key": "notes", "type": "long_text", "label": "Бележки"},
        {"key": "sign", "type": "signature", "label": "Подпис на проверяващия"},
    ]
    template = ctx.add(
        FormTemplate,
        name="ДЕМО — Чеклист за приемане на армировка",
        description=NOTE,
        category="quality",
        status="published",
        version=1,
        fields_data=fields,
        tags=["ДЕМО", "армировка"],
    )
    await ctx.session.flush()
    for index, (location, cover, result, status) in enumerate(
        (
            ("Блок А, плоча +6.00", 37, "pass", "completed"),
            ("Блок Б, плоча +9.00", 25, "fail", "completed"),
            ("Блок Б, стени етаж 3", None, None, "draft"),
        ),
        1,
    ):
        ctx.add(
            FormSubmission,
            template_id=template.id,
            submission_number=f"DEMO-F-{index:03d}",
            template_name=template.name,
            template_category="quality",
            template_version=1,
            template_snapshot={"fields": fields},
            title=f"Армировка — {location}",
            location=location,
            answers_data={"location": location, "cover": cover, "spacers": result, "laps": "pass" if result else None},
            status=status,
            result=result,
            completed_at=ctx.dt(-index * 3).isoformat() if status == "completed" else None,
            completed_by=ctx.owner_id if status == "completed" else None,
        )


# ══ Safety ════════════════════════════════════════════════════════════════


async def _safety(ctx: ShowcaseContext) -> None:
    from app.modules.safety.models import SafetyIncident, SafetyObservation

    ctx.add(
        SafetyIncident,
        incident_number="DEMO-INC-001",
        title="Почти инцидент — падащ предмет от скеле",
        incident_date=ctx.day(-11),
        location="Блок А, източна фасада",
        incident_type="near_miss",
        severity="moderate",
        description=f"{NOTE} Скоба падна от второ ниво на скелето в оградена зона; няма пострадали.",
        root_cause="Липсваща бордова дъска на работната площадка.",
        corrective_actions=[{"description": "Монтаж на бордови дъски по цялото скеле", "status": "completed"}],
        status="closed",
    )
    ctx.add(
        SafetyIncident,
        incident_number="DEMO-INC-002",
        title="Порезна рана при рязане на армировка",
        incident_date=ctx.day(-4),
        location="Площадка за армировка",
        incident_type="injury",
        severity="minor",
        description=f"{NOTE} Повърхностна порезна рана на ръката; оказана първа помощ на място.",
        treatment_type="first_aid",
        status="investigating",
    )
    observations = (
        ("unsafe_condition", "Незащитен отвор в плочата на кота +9.00", 4, 3, "open"),
        ("unsafe_act", "Работа на височина без закачен предпазен колан", 5, 2, "closed"),
        ("positive", "Подредена и обозначена площадка за складиране", 1, 1, "closed"),
        ("near_miss", "Кран с товар над пешеходна пътека", 4, 2, "in_progress"),
    )
    for index, (kind, description, severity, likelihood, status) in enumerate(observations, 1):
        ctx.add(
            SafetyObservation,
            observation_number=f"DEMO-OBS-{index:03d}",
            observation_type=kind,
            description=description,
            location="Блок Б" if index % 2 else "Блок А",
            severity=severity,
            likelihood=likelihood,
            risk_score=severity * likelihood,
            immediate_action="Оградена зона и инструктаж на бригадата." if kind != "positive" else None,
            status=status,
        )


async def _hse_advanced(ctx: ShowcaseContext) -> None:
    from app.modules.hse_advanced.models import (
        CorrectiveAction,
        JobSafetyAnalysis,
        PermitToWork,
        SafetyAudit,
        SafetyAuditFinding,
        ToolboxAttendance,
        ToolboxTalk,
    )

    jsa = ctx.add(
        JobSafetyAnalysis,
        task_description="ДЕМО — Монтаж на фасадно скеле, блок Б",
        location="Блок Б, северна фасада",
        work_date=ctx.day(3),
        prepared_by=ctx.owner_id,
        status="approved",
        approved_by=ctx.owner_id,
        approved_at=ctx.dt(-1),
        hazards=[
            {
                "step": "Доставка и разтоварване",
                "hazard": "Прищипване при разтоварване",
                "severity": 3,
                "likelihood": 2,
                "controls": "Сигналист и ръкавици",
            },
            {
                "step": "Монтаж на нива 2–5",
                "hazard": "Падане от височина",
                "severity": 5,
                "likelihood": 2,
                "controls": "Колани, парапети, бордови дъски",
            },
        ],
        required_ppe=["каска", "предпазен колан", "ръкавици", "обувки S3"],
        risk_score=10,
    )
    ctx.add(
        JobSafetyAnalysis,
        task_description="ДЕМО — Бетониране на плоча с бетонпомпа",
        location="Блок Б, кота +9.00",
        work_date=ctx.day(2),
        prepared_by=ctx.owner_id,
        status="draft",
        hazards=[
            {
                "step": "Подаване на бетон",
                "hazard": "Удар от стрелата на помпата",
                "severity": 4,
                "likelihood": 2,
                "controls": "Зона за изключване",
            }
        ],
        required_ppe=["каска", "очила", "гумени ботуши"],
        risk_score=8,
    )
    await ctx.session.flush()
    ctx.add(
        PermitToWork,
        permit_number="DEMO-PTW-001",
        permit_type="work_at_height",
        description="Монтаж на фасадно скеле, нива 2–5",
        location="Блок Б, северна фасада",
        work_start=ctx.dt(3, 7),
        work_end=ctx.dt(7, 18),
        applicant_id=ctx.owner_id,
        supervisor_id=ctx.owner_id,
        jsa_id=jsa.id,
        status="approved",
        approved_at=ctx.dt(-1, 15),
        approved_by=ctx.owner_id,
        prereq_jsa_approved=True,
        prereq_supervisor_present=True,
    )
    ctx.add(
        PermitToWork,
        permit_number="DEMO-PTW-002",
        permit_type="hot_work",
        description="Заваряване на анкерни пластини за парапети",
        location="Блок А, тераси етаж 4",
        work_start=ctx.dt(1, 8),
        work_end=ctx.dt(1, 16),
        applicant_id=ctx.owner_id,
        status="requested",
        prereq_fire_watch_assigned=True,
        prereq_extinguisher_present=True,
    )
    talk = ctx.add(
        ToolboxTalk,
        topic_code="DEMO-TT-01",
        topic_title="Работа на височина и използване на предпазни колани",
        conducted_at=ctx.dt(-2, 7, 30),
        conducted_by=ctx.owner_id,
        language="bg",
        attendance_count=4,
        notes=NOTE,
    )
    audit = ctx.add(
        SafetyAudit,
        audit_type="site_walk",
        conducted_at=ctx.dt(-6, 10),
        conducted_by=ctx.owner_id,
        score_total="82",
        max_score="100",
        status="completed",
        summary="Обиколка на обекта: добър ред на площадката, забележки по скелето и отворите в плочите.",
    )
    await ctx.session.flush()
    for name, role in (
        ("Бригадир кофраж", "foreman"),
        ("Работник 1", "worker"),
        ("Работник 2", "worker"),
        ("Работник 3", "worker"),
    ):
        ctx.add(
            ToolboxAttendance,
            toolbox_talk_id=talk.id,
            attendee_name=f"ДЕМО — {name}",
            attendee_company="ДЕМО Конструкции",
            attendee_role=role,
            attendance_status="present",
        )
    capa = ctx.add(
        CorrectiveAction,
        source_type="audit",
        source_ref=audit.id,
        title="Обезопасяване на отворите в плочите с капаци и парапети",
        description=NOTE,
        owner_user_id=ctx.owner_id,
        target_date=ctx.date(3),
        status="in_progress",
        root_cause_category="procedure",
    )
    await ctx.session.flush()
    for description, category, severity, passed in (
        ("Отвори в плочите са обезопасени", "fall_protection", "high", False),
        ("Скелето е с бордови дъски по всички нива", "scaffolding", "med", False),
        ("Пожарогасители на видно място", "fire", "low", True),
        ("Аптечка и номера за спешни случаи", "welfare", "low", True),
    ):
        ctx.add(
            SafetyAuditFinding,
            audit_id=audit.id,
            item_description=description,
            category=category,
            severity=severity,
            is_passed=passed,
            corrective_action_ref=capa.id if not passed and severity == "high" else None,
        )


async def _temporary_works(ctx: ShowcaseContext) -> None:
    from app.modules.temporary_works.models import TemporaryWorksItem, TemporaryWorksPermit

    rows = (
        ("TW-001", "Подпорно скеле за плоча +9.00, блок Б", "falsework", "2", "approved_to_load", -3, 18),
        ("TW-002", "Фасадно скеле, блок Б", "scaffold", "1", "design_checked", 3, 160),
        ("TW-003", "Укрепване на изкопа — анкерирана стена", "excavation_support", "3", "removed", -250, -150),
        ("TW-004", "Временна ограда и портал", "hoarding", "0", "in_use", -262, 280),
    )
    items = []
    for index, (ref, title, kind, category, status, load, strike) in enumerate(rows):
        items.append(
            ctx.add(
                TemporaryWorksItem,
                reference=f"DEMO-{ref}",
                title=title,
                description=NOTE,
                tw_type=kind,
                design_check_category=category,
                designer_name="ДЕМО Проектант временни конструкции",
                checker_name="ДЕМО Независим проверител" if category in ("2", "3") else None,
                twc_name="ДЕМО Координатор временни конструкции",
                status=status,
                required_load_date=ctx.date(load),
                required_strike_date=ctx.date(strike),
                design_due_date=ctx.date(load - 10),
                location="Блок Б" if "Б" in title else "Обект",
                sort_order=index,
            )
        )
    await ctx.session.flush()
    ctx.add(
        TemporaryWorksPermit,
        item_id=items[0].id,
        permit_number="DEMO-PTL-001",
        permit_type="permit_to_load",
        status="issued",
        issued_by="ДЕМО Координатор временни конструкции",
        issued_at=ctx.date(-2),
        valid_from=ctx.date(-2),
        valid_to=ctx.date(20),
        prereq_design_check_accepted=True,
        prereq_inspection_passed=True,
        conditions="Натоварване само след приемане на армировката.",
    )
    ctx.add(
        TemporaryWorksPermit,
        item_id=items[2].id,
        permit_number="DEMO-PTD-001",
        permit_type="permit_to_dismantle",
        status="closed",
        issued_by="ДЕМО Координатор временни конструкции",
        issued_at=ctx.date(-155),
        valid_from=ctx.date(-155),
        valid_to=ctx.date(-150),
        closed_at=ctx.date(-150),
        prereq_design_check_accepted=True,
        prereq_inspection_passed=True,
    )


# ══ Handover ══════════════════════════════════════════════════════════════


async def _commissioning(ctx: ShowcaseContext) -> None:
    from app.modules.commissioning.models import CxChecklist, CxChecklistItem, CxIssue, CxSystem

    systems = (
        ("Вентилация на подземния паркинг", "hvac", "VNT-P", "in_progress"),
        ("Пожароизвестителна система", "fire", "FAS-01", "not_started"),
        ("Асансьори — блок А и блок Б", "elevator", "ELV-AB", "not_started"),
        ("Главно разпределително табло", "electrical", "GRT-01", "tests_complete"),
    )
    for index, (name, kind, tag, status) in enumerate(systems):
        system = ctx.add(
            CxSystem,
            name=f"ДЕМО — {name}",
            system_type=kind,
            tag=tag,
            location="Сутерен" if index in (0, 3) else "Блок А и Б",
            description=NOTE,
            status=status,
        )
        await ctx.session.flush()
        checklist = ctx.add(CxChecklist, system_id=system.id, kind="prefunctional", title="Предпускови проверки")
        await ctx.session.flush()
        checks = ("Монтаж по проект", "Етикети и маркировка", "Изолационни измервания", "Документация от доставчика")
        for sequence, description in enumerate(checks):
            done = status == "tests_complete" or (status == "in_progress" and sequence < 2)
            ctx.add(
                CxChecklistItem,
                checklist_id=checklist.id,
                sequence=sequence,
                description=description,
                status="pass" if done else "pending",
                verified_by=ctx.owner_id if done else None,
                verified_at=ctx.day(-3) if done else None,
            )
        if index == 0:
            ctx.add(
                CxIssue,
                system_id=system.id,
                description="Шум над допустимото при вентилатор В-2 — нужна балансировка.",
                severity="medium",
                status="open",
                raised_by=ctx.owner_id,
            )


async def _closeout(ctx: ShowcaseContext) -> None:
    from app.modules.closeout.models import CloseoutPackage, CloseoutSlot

    package = ctx.add(
        CloseoutPackage,
        title="ДЕМО — Пакет за предаване и въвеждане в експлоатация",
        project_type="residential",
        status="draft",
        checklist_template="residential",
        required_slot_count=6,
        delivered_slot_count=0,
        completeness_pct=0,
    )
    await ctx.session.flush()
    slots = (
        ("as_built_drawings", "Екзекутивна документация", "as_built", "architecture"),
        ("om_manuals", "Инструкции за експлоатация и поддръжка", "om_manual", "mep"),
        ("warranties", "Гаранционни карти и срокове", "warranty", None),
        ("building_passport", "Технически паспорт на сградата", "other", None),
        ("energy_certificate", "Сертификат за енергийни характеристики", "other", "mep"),
        ("act_15", "Констативен протокол обр. 15", "other", None),
    )
    for ordinal, (key, title, category, discipline) in enumerate(slots):
        ctx.add(
            CloseoutSlot,
            package_id=package.id,
            slot_key=key,
            title=title,
            category=category,
            discipline=discipline,
            is_required=True,
            source_kind="cde_document",
            ordinal=ordinal,
        )


async def _defects_liability(ctx: ShowcaseContext) -> None:
    from app.modules.defects_liability.models import DlpDefect, DlpWarranty

    warranties = (
        ("Хидроизолация на подземния паркинг", "workmanship", "Хидроизолация", 120),
        ("Асансьори — блок А и блок Б", "manufacturer", "Асансьори", 24),
        ("Фасадна топлоизолационна система", "workmanship", "Фасада", 120),
    )
    created = []
    for index, (title, kind, package, months) in enumerate(warranties, 1):
        start = ctx.date(-140 if index == 1 else 250)
        created.append(
            ctx.add(
                DlpWarranty,
                reference=f"DEMO-W-{index:03d}",
                title=title,
                element_description=NOTE,
                subcontractor_name=f"ДЕМО {package}",
                work_package=package,
                warranty_type=kind,
                handover_date=start,
                warranty_start_date=start,
                warranty_months=months,
                warranty_end_date=start + timedelta(days=months * 30),
                dlp_end_date=start + timedelta(days=365),
                status="in_dlp",
                sort_order=index,
            )
        )
    await ctx.session.flush()
    ctx.add(
        DlpDefect,
        warranty_id=created[0].id,
        reference="DEMO-D-001",
        description="Влага по стената при рампата на паркинга след силен дъжд.",
        severity="major",
        raised_date=ctx.date(-12),
        due_date=ctx.date(10),
        status="rectifying",
        responsible_party="ДЕМО Хидроизолация",
    )


# ══ Field ═════════════════════════════════════════════════════════════════


async def _daily_diary(ctx: ShowcaseContext) -> None:
    from app.modules.daily_diary.models import DailyDiary, DiaryEntry, WeatherRecord

    days = (
        (-3, 9, "Слънчево", 31, 4, "signed"),
        (-2, 7, "Облачно", 29, 4, "closed"),
        (-1, 12, "Ясно", 33, 5, "open"),
    )
    for offset, temperature, condition, labour, equipment, status in days:
        diary = ctx.add(
            DailyDiary,
            diary_date=ctx.day(offset),
            site_supervisor_id=ctx.owner_id,
            weather_summary={"temperature_c": temperature, "conditions": condition, "wind_kmh": 12},
            labour_count=labour,
            equipment_count=equipment,
            status=status,
            notes=NOTE,
            closed_at=ctx.dt(offset, 18) if status != "open" else None,
            closed_by=ctx.owner_id if status != "open" else None,
        )
        ctx.add(
            WeatherRecord,
            captured_at=ctx.dt(offset, 8),
            source="manual",
            temperature_c=str(temperature),
            humidity_pct="55",
            wind_speed_kmh="12",
            precipitation_mm="0",
            conditions_code="clear" if condition != "Облачно" else "cloudy",
            conditions_text=condition,
            location_lat=42.66,
            location_lng=23.29,
        )
        await ctx.session.flush()
        entries = (
            ("delivery", 7, "Доставка на 42 m³ бетон C25/30"),
            ("event", 10, "Армиране на плоча +9.00, блок Б"),
            ("inspection_summary", 14, "Проверка на защитния слой — установено отклонение"),
            ("visitor", 15, "Посещение на строителния надзор"),
        )
        for entry_type, hour, title in entries:
            ctx.add(
                DiaryEntry,
                diary_id=diary.id,
                entry_type=entry_type,
                entry_time=ctx.dt(offset, hour),
                title=title,
                description=NOTE,
                author_id=ctx.owner_id,
            )


async def _field_reports_extra(ctx: ShowcaseContext) -> None:
    from app.modules.fieldreports.models import FieldReport, SiteEquipmentLog, SiteWorkforceLog

    for offset, status, work in (
        (-3, "approved", "ДЕМО — кофраж на стени етаж 3, блок А; монтаж на шахти в сутерена."),
        (-2, "submitted", "ДЕМО — армиране на плоча +9.00, блок Б; доставка на армировка."),
    ):
        report = ctx.add(
            FieldReport,
            report_date=ctx.date(offset),
            status=status,
            weather_condition="clear",
            temperature_c=10,
            created_by=ctx.owner_id,
            work_performed=work,
            notes=NOTE,
        )
        await ctx.session.flush()
        for worker, count, hours in (("Кофражисти", 8, 8), ("Арматуристи", 10, 8), ("Общи работници", 6, 8)):
            ctx.add(
                SiteWorkforceLog,
                field_report_id=report.id,
                worker_type=worker,
                company="ДЕМО Конструкции",
                headcount=count,
                hours_worked=str(hours),
            )
        ctx.add(
            SiteEquipmentLog,
            field_report_id=report.id,
            equipment_description="Кулокран 8 t",
            equipment_type="crane",
            hours_operational=str(8),
        )


async def _field_time(ctx: ShowcaseContext) -> None:
    from app.modules.field_time.models import FieldTimesheet

    for index, (offset, status) in enumerate(((-3, "approved"), (-2, "submitted"), (-1, "draft")), 1):
        sheet = ctx.add(
            FieldTimesheet,
            reference=f"DEMO-TS-{index:03d}",
            date=ctx.date(offset),
            status=status,
            submitted_by=ctx.owner_id if status != "draft" else None,
            submitted_at=ctx.dt(offset, 18) if status != "draft" else None,
            approved_by=ctx.owner_id if status == "approved" else None,
            approved_at=ctx.dt(offset + 1, 9) if status == "approved" else None,
            note=NOTE,
        )
        # Lines need a person or a machine from the firm-wide registers, which
        # the walkthrough never writes to; the sheets still show the workflow.


# ══ Commercial and procurement ════════════════════════════════════════════


async def _contracts(ctx: ShowcaseContext) -> None:
    from app.modules.contracts.models import Contract, ContractLine, ContractMilestone, ContractParty, ContractSecurity

    net = _money(ctx.net_total)
    main = ctx.add(
        Contract,
        code=f"DEMO-K-001-{ctx.tag}",
        title="ДЕМО — Договор за строителство (главен изпълнител), ЖК „Витоша“",
        contract_type="unit_price",
        counterparty_type="subcontractor",
        start_date=ctx.day(-262),
        end_date=ctx.day(280),
        total_value=net,
        original_contract_value=net,
        currency="EUR",
        retention_percent="5",
        status="active",
        signed_at=ctx.day(-270),
        terms={"payment_terms_days": 30, "price_basis": "КСС, единични цени без ДДС", "note": NOTE},
    )
    supervision = ctx.add(
        Contract,
        code=f"DEMO-K-002-{ctx.tag}",
        title="ДЕМО — Договор за строителен надзор",
        contract_type="lump_sum",
        counterparty_type="subcontractor",
        start_date=ctx.day(-270),
        end_date=ctx.day(290),
        total_value="85000",
        original_contract_value="85000",
        currency="EUR",
        retention_percent="0",
        status="active",
        signed_at=ctx.day(-275),
    )
    facade = ctx.add(
        Contract,
        code=f"DEMO-K-003-{ctx.tag}",
        title="ДЕМО — Договор за фасада и дограма (в процедура)",
        contract_type="lump_sum",
        counterparty_type="subcontractor",
        start_date=ctx.day(45),
        end_date=ctx.day(160),
        total_value=_money(ctx.section_totals[4] * Decimal("0.96")),
        currency="EUR",
        retention_percent="5",
        status="draft",
    )
    await ctx.session.flush()
    for index, ((title, _), total) in enumerate(zip(ctx.template.sections, ctx.section_totals, strict=True), 1):
        ctx.add(
            ContractLine,
            contract_id=main.id,
            code=f"{index:02d}",
            description=title,
            scope_section=title,
            line_type="work",
            unit="комплект",
            quantity="1",
            unit_rate=_money(total),
            total_value=_money(total),
            order_index=index,
            origin="original",
            original_value=_money(total),
        )
    ctx.add(
        ContractLine,
        contract_id=supervision.id,
        code="01",
        description="Строителен надзор по време на строителството",
        line_type="fee",
        unit="месец",
        quantity="17",
        unit_rate="5000",
        total_value="85000",
        order_index=1,
    )
    payments = (
        ("M1", "Аванс", -255, "10", "paid", "deposit"),
        ("M2", "Завършен подземен паркинг", -150, "15", "paid", "progress"),
        ("M3", "Груб строеж (Акт 14)", 30, "35", "pending", "progress"),
        ("M4", "Завършени фасади и покриви", 160, "20", "pending", "progress"),
        ("M5", "Акт 16 и окончателно плащане", 285, "20", "pending", "final"),
    )
    for code, name, offset, pct, status, kind in payments:
        ctx.add(
            ContractMilestone,
            contract_id=main.id,
            code=code,
            name=name,
            planned_date=ctx.day(offset),
            value=_money(net * Decimal(pct) / 100),
            percent_of_contract=pct,
            trigger="completion" if kind != "deposit" else "date",
            status=status,
            kind=kind,
            payment_terms_days=30,
            reached_at=ctx.day(offset) if status == "paid" else None,
        )
    for contract in (main, supervision, facade):
        ctx.add(
            ContractParty,
            contract_id=contract.id,
            party_role="employer",
            party_type="external",
            display_name="ДЕМО Възложител ЕООД",
            is_primary=True,
        )
    ctx.add(
        ContractParty,
        contract_id=main.id,
        party_role="contractor",
        party_type="external",
        display_name="ДЕМО Строител ООД",
    )
    ctx.add(
        ContractParty,
        contract_id=supervision.id,
        party_role="consultant",
        party_type="external",
        display_name="ДЕМО Надзор ЕООД",
    )
    ctx.add(
        ContractParty,
        contract_id=facade.id,
        party_role="contractor",
        party_type="external",
        display_name="ДЕМО Фасада Б",
    )
    ctx.add(
        ContractSecurity,
        contract_id=main.id,
        security_type="performance_bond",
        reference="DEMO-BG-GAR-001",
        provider_name="ДЕМО Банка",
        amount=_money(net * Decimal("0.05")),
        currency="EUR",
        percent_of_contract="5",
        valid_from=ctx.day(-270),
        valid_to=ctx.day(310),
        status="active",
    )
    ctx.refs["main_contract"] = main
    # The example invoices bill the main contract. Naming it lets finance net
    # what was settled against the contract instead of counting it twice.
    from sqlalchemy import select

    from app.modules.finance.models import Invoice

    for invoice in (await ctx.session.scalars(select(Invoice).where(Invoice.project_id == ctx.project.id))).all():
        invoice.metadata_ = {**(invoice.metadata_ or {}), "contract_id": str(main.id)}


async def _procurement(ctx: ShowcaseContext) -> None:
    from app.modules.procurement.models import (
        GoodsReceipt,
        GoodsReceiptItem,
        MaterialRequisition,
        MaterialRequisitionItem,
        PurchaseOrder,
        PurchaseOrderItem,
    )

    security = ctx.add(
        PurchaseOrder,
        po_number="DEMO-PO-001",
        po_type="standard",
        issue_date=ctx.day(-45),
        delivery_date=ctx.day(120),
        currency_code="EUR",
        amount_subtotal="24600.00",
        tax_amount="4920.00",
        amount_total="29520.00",
        tax_rate_pct="20",
        status="issued",
        supplier_reference="ДЕМО Сигурност — оферта 118",
        payment_terms="30% аванс, 70% след пускане в експлоатация",
        notes=f"{NOTE} Директна доставка от възложителя, извън договора за строителство.",
    )
    lights = ctx.add(
        PurchaseOrder,
        po_number="DEMO-PO-002",
        po_type="standard",
        issue_date=ctx.day(-20),
        delivery_date=ctx.day(-5),
        currency_code="EUR",
        amount_subtotal="9360.00",
        tax_amount="1872.00",
        amount_total="11232.00",
        tax_rate_pct="20",
        status="partially_received",
        notes=NOTE,
    )
    await ctx.session.flush()
    ctx.add(
        PurchaseOrderItem,
        po_id=security.id,
        description="Видеонаблюдение — камери, записващо устройство и монтаж",
        quantity="1",
        unit="комплект",
        unit_rate="15800",
        amount="15800.00",
        cost_category="Доставки от възложителя",
        requires_inspection=True,
    )
    ctx.add(
        PurchaseOrderItem,
        po_id=security.id,
        description="Контрол на достъпа до входовете и паркинга",
        quantity="1",
        unit="комплект",
        unit_rate="8800",
        amount="8800.00",
        cost_category="Доставки от възложителя",
        sort_order=1,
    )
    led = ctx.add(
        PurchaseOrderItem,
        po_id=lights.id,
        description="LED осветител за общите части",
        quantity="120",
        unit="бр.",
        unit_rate="68",
        amount="8160.00",
        cost_category="Доставки от възложителя",
    )
    ctx.add(
        PurchaseOrderItem,
        po_id=lights.id,
        description="Аварийно осветление с батерия",
        quantity="24",
        unit="бр.",
        unit_rate="50",
        amount="1200.00",
        cost_category="Доставки от възложителя",
        sort_order=1,
    )
    await ctx.session.flush()
    receipt = ctx.add(
        GoodsReceipt,
        po_id=lights.id,
        receipt_date=ctx.day(-5),
        received_by_id=ctx.owner_id,
        delivery_note_number="DEMO-ПП-5521",
        status="draft",
        notes="Частична доставка — 80 от 120 осветителя.",
    )
    await ctx.session.flush()
    ctx.add(
        GoodsReceiptItem,
        receipt_id=receipt.id,
        po_item_id=led.id,
        quantity_ordered="120",
        quantity_received="80",
        quantity_rejected="0",
    )
    requisition = ctx.add(
        MaterialRequisition,
        req_number="DEMO-MR-001",
        requester_id=ctx.owner_id,
        status="submitted",
        title="Пощенски кутии и табели за входовете",
        required_date=ctx.day(200),
        lead_time_days=30,
        notes=NOTE,
    )
    await ctx.session.flush()
    for index, (description, unit, quantity, cost) in enumerate(
        (("Пощенска кутия — модул от 12", "бр.", "4", "380"), ("Табела с номерата на апартаментите", "бр.", "2", "220"))
    ):
        ctx.add(
            MaterialRequisitionItem,
            requisition_id=requisition.id,
            description=description,
            unit=unit,
            quantity_requested=quantity,
            unit_cost=cost,
            extended_cost=Decimal(quantity) * Decimal(cost),
            currency_code="EUR",
            sort_order=index,
        )


async def _rfq(ctx: ShowcaseContext) -> None:
    from app.modules.rfq_bidding.models import RFQ, RFQLine

    rfq = ctx.add(
        RFQ,
        rfq_number="DEMO-RFQ-001",
        title="ДЕМО — Абонаментна поддръжка на асансьорите (24 месеца)",
        description=NOTE,
        scope_of_work="Месечни прегледи, аварийно обслужване 24/7, годишен технически преглед.",
        submission_deadline=ctx.day(14),
        currency_code="EUR",
        status="draft",
        evaluation_method="best_value",
        technical_weight="30",
    )
    await ctx.session.flush()
    for line_no, (description, unit, quantity) in enumerate(
        (
            ("Месечна поддръжка — асансьор", "месец", "48"),
            ("Годишен технически преглед", "бр.", "4"),
            ("Аварийно повикване извън абонамента", "бр.", "6"),
        ),
        1,
    ):
        ctx.add(
            RFQLine,
            rfq_id=rfq.id,
            line_no=line_no,
            code=f"{line_no:02d}",
            description=description,
            unit=unit,
            quantity=quantity,
            is_optional=line_no == 3,
        )


async def _bid_management(ctx: ShowcaseContext) -> None:
    from app.modules.bid_management.models import Bidder, BidInvitation, BidPackage, BidPackageLineItem

    section = 7
    package = ctx.add(
        BidPackage,
        code=f"DEMO-BP-001-{ctx.tag}",
        title=f"ДЕМО — {ctx.template.sections[section][0]}",
        scope_description=NOTE,
        instructions_to_bidders="Цени без ДДС; срок за изпълнение и гаранционен срок се посочват отделно.",
        submission_deadline=ctx.day(21),
        decision_due_by=ctx.day(35),
        currency="EUR",
        total_budget_estimate=_money(ctx.section_totals[section]),
        status="open",
        published_at=ctx.day(-7),
    )
    await ctx.session.flush()
    for index, position in enumerate(ctx.positions[section]):
        ctx.add(
            BidPackageLineItem,
            package_id=package.id,
            code=position.ordinal,
            description=position.description,
            unit=position.unit,
            quantity=position.quantity,
            order_index=index,
            boq_position_id=position.id,
        )
    for letter, status in (("А", "sent"), ("Б", "opened"), ("В", "declined")):
        bidder = ctx.add(
            Bidder,
            package_id=package.id,
            company_name=f"ДЕМО Озеленяване {letter}",
            contact_name="Отдел оферти",
            country="BG",
            status="active",
            notes=NOTE,
        )
        await ctx.session.flush()
        ctx.add(
            BidInvitation,
            package_id=package.id,
            bidder_ref_id=bidder.id,
            invitee_company_name=bidder.company_name,
            sent_at=ctx.day(-7),
            opened_at=ctx.day(-5) if status != "sent" else None,
            declined_at=ctx.day(-3) if status == "declined" else None,
            decline_reason="Капацитетът е зает до края на сезона." if status == "declined" else None,
            status=status,
        )


# ══ Change ════════════════════════════════════════════════════════════════


async def _variations(ctx: ShowcaseContext) -> None:
    from app.modules.variations.models import (
        DayworkSheet,
        DayworkSheetLine,
        ExtensionOfTimeClaim,
        Notice,
        VariationCostImpact,
        VariationOrder,
        VariationRequest,
    )

    notice = ctx.add(
        Notice,
        code="DEMO-N-001",
        title="Подземни води при изкопа за асансьорната шахта",
        description=f"{NOTE} Установено ниво на подземните води над проектното.",
        raised_at=ctx.day(-200),
        raised_by=ctx.owner_id,
        recipient_type="owner",
        recipient_name="ДЕМО Възложител",
        target_response_date=ctx.day(-193),
        response_received_at=ctx.day(-195),
        response_summary="Възложителят потвърждава допълнително водопонижение.",
        status="responded",
    )
    await ctx.session.flush()
    approved = ctx.add(
        VariationRequest,
        notice_id=notice.id,
        code="DEMO-VR-001",
        title="Допълнително водопонижение и хидроизолация на асансьорната шахта",
        description=NOTE,
        requested_by=ctx.owner_id,
        requested_at=ctx.day(-198),
        classification="unforeseen_condition",
        urgency="high",
        estimated_cost_impact="18400",
        estimated_schedule_days=6,
        currency="EUR",
        status="converted_to_vo",
        submitted_at=ctx.day(-197),
        decision_at=ctx.day(-190),
        decided_by=ctx.owner_id,
        agreed_cost_impact="17250",
    )
    ctx.add(
        VariationRequest,
        code="DEMO-VR-002",
        title="Промяна на разпределението на ап. А-7 по желание на купувача",
        description=NOTE,
        requested_by=ctx.owner_id,
        requested_at=ctx.day(-6),
        classification="scope_change",
        urgency="med",
        estimated_cost_impact="3200",
        estimated_schedule_days=0,
        currency="EUR",
        status="submitted",
        submitted_at=ctx.day(-5),
    )
    ctx.add(
        VariationRequest,
        code="DEMO-VR-003",
        title="Соларни панели на покрива на блок А",
        description=NOTE,
        requested_by=ctx.owner_id,
        requested_at=ctx.day(-2),
        classification="scope_change",
        urgency="low",
        estimated_cost_impact="46000",
        estimated_schedule_days=10,
        currency="EUR",
        status="draft",
    )
    await ctx.session.flush()
    order = ctx.add(
        VariationOrder,
        variation_request_id=approved.id,
        code="DEMO-VO-001",
        title=approved.title,
        final_cost_impact="17250",
        final_schedule_days=5,
        currency="EUR",
        agreed_at=ctx.day(-190),
        signed_by=ctx.owner_id,
        status="in_progress",
        implementation_started_at=ctx.day(-188),
    )
    await ctx.session.flush()
    for category, description, quantity, unit, rate in (
        ("labor", "Водопонижение — денонощна смяна", "12", "ден", "650"),
        ("equipment", "Помпи и иглофилтри — наем", "12", "ден", "420"),
        ("material", "Допълнителна хидроизолационна мембрана", "160", "м²", "27.5"),
    ):
        ctx.add(
            VariationCostImpact,
            variation_order_id=order.id,
            category=category,
            description=description,
            quantity=quantity,
            unit=unit,
            unit_rate=rate,
            total=_money(Decimal(quantity) * Decimal(rate)),
            currency="EUR",
        )
    sheet = ctx.add(
        DayworkSheet,
        sheet_number="DEMO-DW-001",
        work_date=ctx.day(-9),
        description="Почистване на площадката след буря — по нареждане на възложителя.",
        subtotal_amount="1480",
        markup_percent="10",
        total_amount="1628",
        currency="EUR",
        status="signed",
        signed_by=ctx.owner_id,
        signed_at=ctx.day(-8),
    )
    await ctx.session.flush()
    for line_type, description, quantity, unit, rate in (
        ("labor", "Общи работници", "24", "ч", "25"),
        ("equipment", "Мини товарач с оператор", "8", "ч", "65"),
        ("material", "Чували и консумативи", "1", "компл.", "360"),
    ):
        ctx.add(
            DayworkSheetLine,
            sheet_id=sheet.id,
            line_type=line_type,
            description=description,
            quantity=quantity,
            unit=unit,
            unit_rate=rate,
            total=_money(Decimal(quantity) * Decimal(rate)),
        )
    ctx.add(
        ExtensionOfTimeClaim,
        raised_at=ctx.day(-4),
        raised_by=ctx.owner_id,
        claim_period_start=ctx.day(-30),
        claim_period_end=ctx.day(-10),
        description="Удължаване поради забавено становище за присъединяване към електроразпределителната мрежа.",
        root_cause_category="employer",
        requested_days=12,
        critical_path_impact=True,
        status="submitted",
        affected_activity_ref=ctx.template.sections[5][0],
    )


async def _moc(ctx: ShowcaseContext) -> None:
    from app.modules.moc.models import MoCEntry, MoCImpact

    rows = (
        (
            "DEMO-MOC-001",
            "Замяна на керамичните блокове с блокове с по-добра топлоизолация",
            "engineering",
            "medium",
            "accepted",
            "12400",
            0,
        ),
        ("DEMO-MOC-002", "Промяна на доставчика на бетон поради капацитет", "procurement", "low", "proposed", "0", 0),
        ("DEMO-MOC-003", "Преместване на трафопоста по искане на ЕРМ", "design", "high", "reviewed", "28500", 15),
    )
    for code, title, category, risk, status, cost, days in rows:
        entry = ctx.add(
            MoCEntry,
            code=code,
            title=title,
            description=NOTE,
            change_category=category,
            risk_level=risk,
            proposed_by=ctx.owner_id,
            proposed_at=ctx.day(-25),
            reviewed_by=ctx.owner_id if status in ("reviewed", "accepted") else None,
            reviewed_at=ctx.day(-18) if status in ("reviewed", "accepted") else None,
            decided_by=ctx.owner_id if status == "accepted" else None,
            decided_at=ctx.day(-12) if status == "accepted" else None,
            cost_impact=cost,
            schedule_delta_days=days,
            currency="EUR",
            status=status,
        )
        await ctx.session.flush()
        ctx.add(
            MoCImpact,
            moc_entry_id=entry.id,
            impact_area="cost",
            description="Влияние върху бюджета",
            severity=risk,
            cost_impact=cost,
            currency="EUR",
        )
        if days:
            ctx.add(
                MoCImpact,
                moc_entry_id=entry.id,
                impact_area="schedule",
                description="Влияние върху графика",
                severity=risk,
                schedule_delta_days=days,
            )


async def _change_orders(ctx: ShowcaseContext) -> None:
    from app.modules.changeorders.models import ChangeOrder, ChangeOrderItem

    rows = (
        ("DEMO-CO-001", "Допълнителни дренажни шахти в двора", "unforeseen", "submitted", "6800", 4),
        ("DEMO-CO-002", "Подобрени входни врати на блоковете", "client_request", "draft", "9400", 0),
        ("DEMO-CO-003", "Промяна на типа на парапетите", "value_engineering", "rejected", "-3100", 0),
    )
    for code, title, reason, status, cost, days in rows:
        order = ctx.add(
            ChangeOrder,
            code=code,
            title=title,
            description=NOTE,
            reason_category=reason,
            status=status,
            submitted_by=ctx.owner_id if status != "draft" else None,
            submitted_at=ctx.day(-10) if status != "draft" else None,
            rejected_by=ctx.owner_id if status == "rejected" else None,
            rejected_at=ctx.day(-3) if status == "rejected" else None,
            cost_impact=cost,
            schedule_impact_days=days,
            currency="EUR",
        )
        await ctx.session.flush()
        delta = Decimal(cost)
        ctx.add(
            ChangeOrderItem,
            change_order_id=order.id,
            description=title,
            change_type="added" if delta > 0 else "modified",
            original_quantity="0" if delta > 0 else "1",
            new_quantity="1",
            new_rate=str(abs(delta)),
            cost_delta=cost,
            unit="комплект",
        )


# ══ Estimating detail ═════════════════════════════════════════════════════


async def _estimate_basis(ctx: ShowcaseContext) -> None:
    from app.modules.estimate_basis.models import EstimateBasis

    def item(index: int, category: str, text: str) -> dict:
        return {
            "id": f"demo-{category}-{index}",
            "category": category,
            "text": text,
            "basis": "standard",
            "source": "manual",
            "enabled": True,
        }

    ctx.add(
        EstimateBasis,
        boq_id=ctx.boq.id,
        title="ДЕМО — Основа на сметната стойност",
        status="final",
        inclusions=[
            item(i, "inclusion", t)
            for i, t in enumerate(
                (
                    "Всички СМР по КСС за блок А и блок Б",
                    "Подземен паркинг с вентилация и пожароизвестяване",
                    "Благоустрояване и озеленяване на двора",
                )
            )
        ],
        exclusions=[
            item(i, "exclusion", t)
            for i, t in enumerate(("Обзавеждане и кухни в апартаментите", "Такси за присъединяване към мрежите", "ДДС"))
        ],
        assumptions=[
            item(i, "assumption", t)
            for i, t in enumerate(
                (
                    "Цени към датата на КСС, без индексация",
                    "Нормални геоложки условия според доклада",
                    "Работа в една смяна, без зимно бетониране",
                )
            )
        ],
        coverage={"present_trades": [], "absent_trades": [], "total_positions": sum(map(len, ctx.positions))},
        generated_at=ctx.dt(-30).isoformat(),
        notes=NOTE,
        currency="EUR",
        pricing_date=ctx.day(-280),
        estimate_class=2,
        accuracy_low_pct="-10",
        accuracy_high_pct="15",
        market_conditions="Стабилни цени на труда; риск от поскъпване на стоманата.",
        contingency_rationale="5% резерв за непредвидени работи, отделно от КСС.",
    )


async def _preliminaries(ctx: ShowcaseContext) -> None:
    from app.modules.preliminaries.models import PrelimItem

    rows = (
        ("Ръководство на обекта", "management", "time_related", "9500", "18", "0"),
        ("Временни съоръжения и офис контейнери", "site_facilities", "time_related", "1800", "18", "0"),
        ("Кулокран — наем и обслужване", "plant", "time_related", "6200", "12", "0"),
        ("Охрана на обекта", "security", "time_related", "2400", "18", "0"),
        ("Временно ел. и водоснабдяване — присъединяване", "utilities", "fixed", "0", "0", "7500"),
        ("Застраховка на строителния обект", "insurance", "fixed", "0", "0", "14800"),
    )
    for index, (label, category, kind, rate, periods, fixed) in enumerate(rows):
        ctx.add(
            PrelimItem,
            label=label,
            category=category,
            item_type=kind,
            rate_per_period=rate,
            periods=periods,
            fixed_amount=fixed,
            sort_order=index,
        )


async def _allowances(ctx: ShowcaseContext) -> None:
    from app.modules.allowances.models import Allowance, AllowanceDrawdown

    rows = (
        (
            "Резерв за непредвидени работи (5%)",
            "contingency",
            _money(ctx.net_total * Decimal("0.05")),
            ("17250", "1628"),
        ),
        ("Осветителни тела в общите части", "pc_sum", Decimal("12000"), ("9360",)),
        ("Детска площадка — съоръжения", "provisional_sum", Decimal("18000"), ()),
    )
    for label, kind, held, drawdowns in rows:
        allowance = ctx.add(Allowance, label=label, allowance_type=kind, held_amount=held, currency="EUR", notes=NOTE)
        await ctx.session.flush()
        for amount in drawdowns:
            ctx.add(AllowanceDrawdown, allowance_id=allowance.id, amount=amount, note="Усвояване по одобрена промяна")


async def _design_options(ctx: ShowcaseContext) -> None:
    from app.modules.design_options.models import DesignOption, DesignOptionSet

    option_set = ctx.add(
        DesignOptionSet,
        name="ДЕМО — Варианти за фасадата",
        status="ready",
        comparison_currency="EUR",
        decision_criteria={"cost": 50, "energy": 30, "maintenance": 20},
    )
    await ctx.session.flush()
    base = ctx.section_totals[4]
    options = (
        ("Вариант А — EPS 10 cm и тънкослойна мазилка", "1.00", 115),
        ("Вариант Б — каменна вата 12 cm", "1.12", 120),
        ("Вариант В — вентилирана фасада с HPL панели", "1.46", 140),
    )
    created = []
    for index, (name, factor, duration) in enumerate(options):
        total = _money(base * Decimal(factor))
        created.append(
            ctx.add(
                DesignOption,
                set_id=option_set.id,
                name=name,
                sort_order=index,
                boq_id=ctx.boq.id if index == 0 else None,
                boq_source="manual",
                status="ready",
                direct_cost=format(total, "f"),
                markups_total="0",
                grand_total=format(total, "f"),
                cost_per_m2=format(_money(total / Decimal("5600")), "f"),
                gfa="5600",
                currency="EUR",
                duration_days=str(duration),
                position_count=3,
                validation_status="passed",
            )
        )
    await ctx.session.flush()
    option_set.baseline_option_id = created[0].id


async def _rom_estimate(ctx: ShowcaseContext) -> None:
    from app.modules.rom_estimate.models import RomEstimate
    from app.modules.rom_estimate.schemas import RomEstimateRequest
    from app.modules.rom_estimate.service import build_rom_estimate, rom_result_to_row_kwargs

    for name, quality in (
        ("ДЕМО — Концептуална оценка (стандарт)", "standard"),
        ("ДЕМО — Концептуална оценка (премиум)", "premium"),
    ):
        result = build_rom_estimate(
            RomEstimateRequest(
                building_type="residential_multi",
                gross_floor_area=Decimal("7000"),
                quality=quality,
                region="eastern_europe",
                currency="EUR",
                name=name,
            )
        )
        ctx.add(
            RomEstimate,
            **rom_result_to_row_kwargs(result, project_id=ctx.project.id, name=name, created_by=ctx.owner_id),
        )


# ══ Planning and cost control ═════════════════════════════════════════════


async def _schedule_advanced(ctx: ShowcaseContext) -> None:
    from app.modules.schedule_advanced.models import (
        Calendar,
        Constraint,
        DelayAnalysis,
        DelayEvent,
        LookAheadPlan,
        MasterSchedule,
        WeeklyWorkPlan,
    )

    year = ctx.today.year
    holidays = [
        f"{y}-{md}"
        for y in (year, year + 1)
        for md in ("01-01", "03-03", "05-01", "05-06", "05-24", "09-06", "09-22", "12-24", "12-25", "12-26")
    ]
    ctx.add(
        Calendar,
        name="ДЕМО — Работен календар България (5 дни)",
        work_days=[1, 2, 3, 4, 5],
        work_hours_per_day="8",
        holidays=holidays,
        special_shifts={},
        is_default=True,
    )
    master = ctx.add(
        MasterSchedule,
        name="ДЕМО — Генерален график ЖК „Витоша“",
        baseline_date=ctx.date(-262),
        planned_start=ctx.date(-260),
        planned_finish=ctx.date(285),
        status="active",
        notes=NOTE,
    )
    await ctx.session.flush()
    monday = ctx.today - timedelta(days=ctx.today.weekday())
    look = ctx.add(
        LookAheadPlan,
        master_schedule_id=master.id,
        period_start=monday,
        period_end=monday + timedelta(days=41),
        window_weeks=6,
        generated_at=ctx.dt(-1),
        status="published",
    )
    for week, ppc, status in ((-2, "78", "closed"), (-1, "85", "closed"), (0, None, "committed")):
        start = monday + timedelta(weeks=week)
        ctx.add(
            WeeklyWorkPlan,
            master_schedule_id=master.id,
            week_start_date=start,
            week_end_date=start + timedelta(days=4),
            generated_at=datetime.combine(start, time(7), UTC),
            facilitator_id=ctx.owner_id,
            status=status,
            ppc_percent=ppc,
            notes=NOTE,
        )
    await ctx.session.flush()
    for activity, kind, description, status, offset in (
        (ctx.activities[2], "info", "Отговор на RFI за отворите на вентилацията", "open", 4),
        (ctx.activities[4], "material", "Избор на изпълнител и мостра на дограмата", "in_progress", 20),
        (ctx.activities[5], "permit", "Становище за присъединяване към ЕРМ", "escalated", 10),
        (ctx.activities[3], "predecessor", "Завършване на плоча +9.00 в блок Б", "open", 6),
    ):
        ctx.add(
            Constraint,
            look_ahead_id=look.id,
            task_ref=str(activity.id),
            constraint_type=kind,
            description=description,
            owner_user_id=ctx.owner_id,
            target_clear_date=ctx.date(offset),
            status=status,
        )
    analysis = ctx.add(
        DelayAnalysis,
        schedule_id=ctx.schedule.id,
        method="tia",
        name="ДЕМО — Анализ на забавянето от присъединяването към ЕРМ",
        description=NOTE,
        data_date=ctx.day(0),
        status="draft",
        window_count=1,
        total_entitlement_days=12,
    )
    await ctx.session.flush()
    ctx.add(
        DelayEvent,
        analysis_id=analysis.id,
        code="DE-01",
        title="Забавено становище на електроразпределителното дружество",
        description=NOTE,
        root_cause="Външна институция",
        responsibility="employer",
        insert_at_activity_ref=str(ctx.activities[5].id),
        event_start=ctx.day(-30),
        event_end=ctx.day(-18),
    )


async def _cost_model(ctx: ShowcaseContext) -> None:
    from sqlalchemy import select

    from app.modules.contracts.models import Contract, ContractLine
    from app.modules.costmodel.models import BudgetLine, CashFlow, CostLine, CostSnapshot
    from app.modules.procurement.models import PurchaseOrder, PurchaseOrderItem

    # One cost line per bill section plus the owner's own costs outside the
    # construction contract. Budgets, contract lines and order items name
    # their line, so cost control reads budget, commitment and forecast on
    # the same rows instead of reporting the money as unassigned.
    progress = [Decimal(phase[2]) / 100 for phase in ctx.template.phases]
    owner_costs = (
        ("Строителен надзор", Decimal("85000"), "DEMO-K-002"),
        ("Доставки от възложителя", Decimal("33960"), None),
    )
    lines: list[CostLine] = []
    for index, ((title, _), total) in enumerate(zip(ctx.template.sections, ctx.section_totals, strict=True), 1):
        lines.append(
            ctx.add(
                CostLine,
                code=f"{index:02d}",
                description=title,
                source="manual",
                boq_id=ctx.boq.id,
                estimate_amount=format(_money(total), "f"),
                currency="EUR",
            )
        )
    owner_lines = [
        ctx.add(
            CostLine,
            code=f"{len(lines) + index:02d}",
            description=title,
            source="manual",
            estimate_amount=format(amount, "f"),
            currency="EUR",
        )
        for index, (title, amount, _) in enumerate(owner_costs, 1)
    ]
    await ctx.session.flush()
    for line, rows in zip(lines, ctx.positions, strict=True):
        for position in rows:
            position.cost_line_id = line.id
    for index, ((title, _), total, done) in enumerate(
        zip(ctx.template.sections, ctx.section_totals, progress, strict=True)
    ):
        actual = _money(total * done * Decimal("1.03")) if done else Decimal("0.00")
        ctx.add(
            BudgetLine,
            activity_id=ctx.activities[index].id,
            cost_line_id=lines[index].id,
            category=title,
            description=f"{title} — бюджет по КСС",
            planned_amount=format(_money(total), "f"),
            committed_amount=format(_money(total), "f"),
            actual_amount=format(actual, "f"),
            forecast_amount=format(_money(total * Decimal("1.02")), "f"),
            earned_amount=_money(total * done),
            period_start=ctx.activities[index].start_date,
            period_end=ctx.activities[index].end_date,
            currency="EUR",
            overrun_alert_threshold_pct="5",
        )
    for line, (title, amount, _) in zip(owner_lines, owner_costs, strict=True):
        ctx.add(
            BudgetLine,
            cost_line_id=line.id,
            category=title,
            description=f"{title} — бюджет на възложителя",
            planned_amount=format(amount, "f"),
            committed_amount=format(amount, "f"),
            actual_amount="0",
            forecast_amount=format(amount, "f"),
            currency="EUR",
        )
    contract_lines = (
        await ctx.session.execute(
            select(ContractLine, Contract.code)
            .join(Contract, ContractLine.contract_id == Contract.id)
            .where(Contract.project_id == ctx.project.id)
        )
    ).all()
    by_code = {line.code: line for line in lines}
    for contract_line, contract_code in contract_lines:
        if contract_code.startswith("DEMO-K-001"):
            contract_line.cost_line_id = by_code[contract_line.code].id
        elif contract_code.startswith("DEMO-K-002"):
            contract_line.cost_line_id = owner_lines[0].id
    items = (
        await ctx.session.scalars(
            select(PurchaseOrderItem)
            .join(PurchaseOrder, PurchaseOrderItem.po_id == PurchaseOrder.id)
            .where(PurchaseOrder.project_id == ctx.project.id)
        )
    ).all()
    for item in items:
        item.cost_line_id = owner_lines[1].id
    net = ctx.net_total
    months = 18
    cumulative_planned = Decimal(0)
    cumulative_actual = Decimal(0)
    for month in range(months):
        back = 8 - month
        share = Decimal(month + 1) / Decimal(sum(range(1, months + 1)))
        planned = _money(net * share)
        actual = _money(planned * Decimal("1.04")) if back >= 0 else Decimal("0")
        cumulative_planned += planned
        cumulative_actual += actual
        ctx.add(
            CashFlow,
            period=ctx.period(back) if back >= 0 else _month_ahead(ctx, -back),
            category="total",
            planned_outflow=format(planned, "f"),
            actual_outflow=format(actual, "f"),
            cumulative_planned=format(cumulative_planned, "f"),
            cumulative_actual=format(cumulative_actual, "f"),
        )
    for back, pv, ev, ac in (
        (3, "0.32", "0.30", "0.31"),
        (2, "0.37", "0.35", "0.36"),
        (1, "0.42", "0.40", "0.415"),
        (0, "0.47", "0.44", "0.46"),
    ):
        planned, earned, actual = (_money(net * Decimal(x)) for x in (pv, ev, ac))
        ctx.add(
            CostSnapshot,
            period=ctx.period(back),
            planned_cost=format(planned, "f"),
            earned_value=format(earned, "f"),
            actual_cost=format(actual, "f"),
            forecast_eac=format(_money(net * actual / earned), "f"),
            spi=format((earned / planned).quantize(Decimal("0.01")), "f"),
            cpi=format((earned / actual).quantize(Decimal("0.01")), "f"),
            notes=NOTE,
        )


def _month_ahead(ctx: ShowcaseContext, months: int) -> str:
    year, month = ctx.today.year, ctx.today.month + months
    while month > 12:
        month -= 12
        year += 1
    return f"{year:04d}-{month:02d}"


async def _progress(ctx: ShowcaseContext) -> None:
    from app.modules.progress.models import ProgressEntry, ProgressPlan

    for back, planned in ((3, "32"), (2, "37"), (1, "42"), (0, "47")):
        ctx.add(ProgressPlan, period_label=ctx.period(back), planned_pct=planned, notes=NOTE)
    for (start, end, done), rows in zip(ctx.template.phases, ctx.positions, strict=True):
        if not done:
            continue
        for back, factor in ((2, Decimal("0.8")), (1, Decimal("0.9")), (0, Decimal("1"))):
            pct = min(Decimal(100), Decimal(done) * factor)
            for position in rows:
                ctx.add(
                    ProgressEntry,
                    boq_position_id=position.id,
                    period_label=ctx.period(back),
                    percent_complete=pct.quantize(Decimal("0.001")),
                    notes="Отчет по количествата за периода (ДЕМО).",
                    recorded_by=ctx.owner_id,
                    recorded_at=ctx.dt(-30 * back - 1, 17),
                )


async def _full_evm(ctx: ShowcaseContext) -> None:
    from app.modules.full_evm.models import EVMBaseline, EVMBaselinePeriod, EVMMeasure

    bac = _money(ctx.net_total)
    start, finish = ctx.date(-260), ctx.date(285)
    baseline = ctx.add(
        EVMBaseline,
        name="ДЕМО — Базов план на разходите",
        description=NOTE,
        status="approved",
        bac=bac,
        currency="EUR",
        start_date=start,
        finish_date=finish,
        approved_by=ctx.owner_id,
        approved_at=ctx.dt(-262),
        validation_status="passed",
    )
    await ctx.session.flush()
    months = 18
    weights = list(range(1, months + 1))
    cumulative = Decimal(0)
    for ordinal in range(months):
        cumulative += bac * Decimal(weights[ordinal]) / Decimal(sum(weights))
        period_end = start + timedelta(days=30 * (ordinal + 1))
        ctx.add(
            EVMBaselinePeriod,
            baseline_id=baseline.id,
            ordinal=ordinal,
            period_end=min(period_end, finish),
            label=f"М{ordinal + 1}",
            planned_value=_money(cumulative),
        )
    for back, pv, ev, ac in ((2, "0.37", "0.35", "0.36"), (1, "0.42", "0.40", "0.415"), (0, "0.47", "0.44", "0.46")):
        planned, earned, actual = (_money(bac * Decimal(x)) for x in (pv, ev, ac))
        cpi = (earned / actual).quantize(Decimal("0.000001"))
        spi = (earned / planned).quantize(Decimal("0.000001"))
        eac = _money(bac / cpi)
        ctx.add(
            EVMMeasure,
            baseline_id=baseline.id,
            data_date=ctx.date(-30 * back),
            source="manual",
            currency="EUR",
            bac=bac,
            pv=planned,
            ev=earned,
            ac=actual,
            sv=earned - planned,
            cv=earned - actual,
            spi=spi,
            cpi=cpi,
            percent_complete=(earned / bac).quantize(Decimal("0.000001")),
            percent_spent=(actual / bac).quantize(Decimal("0.000001")),
            eac_method="cpi",
            eac_method_effective="cpi",
            eac=eac,
            etc_=eac - actual,
            vac=bac - eac,
            notes=NOTE,
            validation_status="passed",
        )


async def _cvr(ctx: ShowcaseContext) -> None:
    from app.modules.cvr.models import CashflowPoint, CvrLine, CvrReport, PaymentApplication

    report = ctx.add(
        CvrReport,
        period=ctx.period(1),
        title="ДЕМО — Стойност срещу разходи, предходен месец",
        status="final",
        currency="EUR",
        notes=NOTE,
    )
    await ctx.session.flush()
    for index, ((title, _), total, (_, _, done)) in enumerate(
        zip(ctx.template.sections, ctx.section_totals, ctx.template.phases, strict=True)
    ):
        value = _money(total * Decimal(done) / 100)
        ctx.add(
            CvrLine,
            report_id=report.id,
            cost_code=f"{index + 1:02d}",
            description=title,
            cost_to_date=_money(value * Decimal("0.97")),
            value_to_date=value,
            accruals=_money(value * Decimal("0.02")),
            forecast_cost=_money(total * Decimal("0.98")),
            forecast_value=_money(total),
            sort_order=index,
        )
    for back in range(8, -1, -1):
        out = _money(ctx.net_total * Decimal("0.05") * Decimal(9 - back) / 5)
        ctx.add(
            CashflowPoint,
            period=ctx.period(back),
            cash_in=_money(out * Decimal("1.05")),
            cash_out=out,
            currency="EUR",
            label="ДЕМО",
        )
    for number, back, status in (("DEMO-PA-07", 1, "paid"), ("DEMO-PA-08", 0, "submitted")):
        gross = _money(ctx.net_total * Decimal("0.06"))
        ctx.add(
            PaymentApplication,
            period=ctx.period(back),
            application_number=number,
            gross_value=gross,
            retention=_money(gross * Decimal("0.05")),
            net_value=_money(gross * Decimal("0.95")),
            currency="EUR",
            status=status,
            notes=NOTE,
        )


# ══ Sales (real estate) ═══════════════════════════════════════════════════


async def _property_dev(ctx: ShowcaseContext) -> None:
    from app.modules.property_dev.models import (
        Block,
        Buyer,
        Development,
        HouseType,
        Instalment,
        Lead,
        PaymentSchedule,
        Phase,
        Plot,
        Reservation,
        SalesContract,
    )

    development = ctx.add(
        Development,
        code=f"VIT-{ctx.tag}",
        name="ДЕМО — ЖК „Витоша“",
        description=NOTE,
        dev_type="residential",
        location_address="София, район „Витоша“ (измислен адрес)",
        country_code="BG",
        latitude="42.6560000",
        longitude="23.2830000",
        total_plots=48,
        total_area_m2="4320",
        total_floors=6,
        sales_phase="sales",
        start_date=ctx.day(-262),
        launch_date=ctx.day(-200),
        completion_date=ctx.day(285),
        status="active",
        sales_target_amount="7600000",
        currency="EUR",
        developer_name="ДЕМО Възложител ЕООД",
        architect_name="ДЕМО Архитекти",
        general_contractor_name="ДЕМО Строител ООД",
    )
    await ctx.session.flush()
    phase = ctx.add(
        Phase,
        development_id=development.id,
        code="F1",
        name="Етап 1 — блок А и блок Б",
        sequence=1,
        planned_start=ctx.day(-262),
        planned_end=ctx.day(285),
        status="under_construction",
    )
    types = (
        ("1BR", "Двустаен апартамент", 1, 1, "62", "98000"),
        ("2BR", "Тристаен апартамент", 2, 1, "88", "139000"),
        ("3BR", "Четиристаен апартамент", 3, 2, "118", "186000"),
    )
    house_types = {}
    for code, name, bedrooms, bathrooms, area, price in types:
        house_types[code] = ctx.add(
            HouseType,
            development_id=development.id,
            code=code,
            name=name,
            bedrooms=bedrooms,
            bathrooms=bathrooms,
            total_area_m2=area,
            levels=1,
            base_price=price,
            currency="EUR",
            description=NOTE,
        )
    await ctx.session.flush()
    plots = []
    for block_code, orientation in (("A", "S"), ("B", "E")):
        block = ctx.add(
            Block,
            phase_id=phase.id,
            code=block_code,
            name=f"Блок {'А' if block_code == 'A' else 'Б'}",
            levels_count=6,
            units_per_level=4,
            orientation=orientation,
            status="under_construction",
        )
        await ctx.session.flush()
        for level in range(1, 7):
            for position in range(1, 5):
                index = len(plots)
                code = ("1BR", "2BR", "2BR", "3BR")[position - 1]
                house = house_types[code]
                price = Decimal(house.base_price) * (Decimal("1") + Decimal(level - 1) * Decimal("0.015"))
                status = (
                    "sold" if index % 3 == 0 else "reserved" if index % 3 == 1 and index < 40 else "under_construction"
                )
                plots.append(
                    ctx.add(
                        Plot,
                        development_id=development.id,
                        plot_number=f"{block_code}-{(level - 1) * 4 + position:02d}",
                        house_type_id=house.id,
                        block_id=block.id,
                        level_in_block=level,
                        position_on_floor=str(position),
                        orientation=orientation,
                        house_type_label=house.name,
                        view_type="mountain" if position in (1, 2) else "park",
                        area_m2=house.total_area_m2,
                        balcony_area_m2="9",
                        bedrooms=house.bedrooms,
                        bathrooms=house.bathrooms,
                        parking_spaces=1 if code != "1BR" else 0,
                        price_base=_money(price),
                        computed_price=_money(price),
                        currency="EUR",
                        status=status,
                        construction_status_percent="45",
                    )
                )
    await ctx.session.flush()
    sold = [plot for plot in plots if plot.status == "sold"][:6]
    reserved = [plot for plot in plots if plot.status == "reserved"][:4]
    for number, plot in enumerate(sold + reserved, 1):
        is_sold = plot.status == "sold"
        buyer = ctx.add(
            Buyer,
            development_id=development.id,
            plot_id=plot.id,
            full_name=f"Купувач ДЕМО {number:02d}",
            language="bg",
            status="contracted" if is_sold else "reserved",
            contract_value=plot.price_base if is_sold else "0",
            currency="EUR",
            contract_signed_at=ctx.day(-150 + number * 7) if is_sold else None,
            deposit_paid_at=ctx.day(-160 + number * 7),
            deposit_amount="5000",
            jurisdiction="BG",
        )
        await ctx.session.flush()
        reservation = ctx.add(
            Reservation,
            plot_id=plot.id,
            buyer_id=buyer.id,
            reservation_number=f"RES-{ctx.tag}-{number:05d}",
            deposit_amount="5000",
            currency="EUR",
            deposit_paid_at=ctx.dt(-160 + number * 7),
            cooling_off_days=14,
            expires_at=ctx.day(30) if not is_sold else None,
            status="converted" if is_sold else "active",
        )
        if not is_sold:
            continue
        await ctx.session.flush()
        contract = ctx.add(
            SalesContract,
            contract_number=f"SPA-{ctx.tag}-{number:05d}",
            plot_id=plot.id,
            reservation_id=reservation.id,
            signing_date=ctx.day(-150 + number * 7),
            governing_law="BG",
            language="bg",
            total_value=plot.price_base,
            currency="EUR",
            status="signed",
        )
        await ctx.session.flush()
        schedule = ctx.add(
            PaymentSchedule,
            sales_contract_id=contract.id,
            currency="EUR",
            total_amount=plot.price_base,
            grace_period_days=10,
            status="active",
        )
        await ctx.session.flush()
        price = Decimal(plot.price_base)
        for sequence, (label, event, share, offset, paid) in enumerate(
            (
                ("Депозит и предварителен договор", "contract", "0.20", -150 + number * 7, True),
                ("Акт 14 — груб строеж", "act14", "0.40", 30, False),
                ("Акт 16 и нотариален акт", "act16", "0.40", 285, False),
            ),
            1,
        ):
            amount = _money(price * Decimal(share))
            ctx.add(
                Instalment,
                schedule_id=schedule.id,
                sequence=sequence,
                milestone_label=label,
                milestone_event=event,
                due_date=ctx.day(offset),
                amount=amount,
                amount_paid=amount if paid else Decimal(0),
                paid_at=ctx.dt(offset) if paid else None,
                status="paid" if paid else "pending",
            )
    for number, (status, source, budget) in enumerate(
        (
            ("new", "web_form", "120000"),
            ("viewing_scheduled", "walk_in", "150000"),
            ("negotiating", "broker", "190000"),
            ("lost", "portal", "95000"),
        ),
        1,
    ):
        ctx.add(
            Lead,
            development_id=development.id,
            source=source,
            lead_score=str(20 * number),
            status=status,
            full_name=f"Запитване ДЕМО {number:02d}",
            language="bg",
            budget_max=budget,
            currency="EUR",
            preferred_house_type_id=house_types["2BR"].id,
            notes=NOTE,
        )


# ══ Site ══════════════════════════════════════════════════════════════════


async def _site_prep(ctx: ShowcaseContext) -> None:
    from app.modules.site_prep.models import SitePrepItem, SitePrepPlan

    plan = ctx.add(SitePrepPlan, target_start_date=ctx.date(-262), status="complete", notes=NOTE)
    await ctx.session.flush()
    rows = (
        ("permits_consents", "Разрешение за строеж и протокол обр. 2а", "ready", True),
        ("security_hoarding", "Временна ограда, портал и охрана", "ready", True),
        ("temporary_utilities", "Временно ел. захранване и вода", "ready", True),
        ("accommodation_welfare", "Офис контейнери, санитарни възли, съблекални", "ready", False),
        ("access", "Временен път и измиване на гумите", "ready", False),
        ("logistics_laydown", "Площадки за складиране на армировка и кофраж", "ready", False),
        ("inductions_training", "Встъпителен инструктаж по безопасност", "in_progress", False),
        ("environmental_controls", "Мерки срещу запрашаване и шум", "in_progress", False),
    )
    for index, (category, title, status, gate) in enumerate(rows):
        ctx.add(
            SitePrepItem,
            plan_id=plan.id,
            category=category,
            title=title,
            status=status,
            responsible_party="ДЕМО Строител",
            due_date=ctx.date(-265 + index),
            completed_date=ctx.date(-263 + index) if status == "ready" else None,
            is_gate=gate,
            sort_order=index,
        )


async def _site_logistics(ctx: ShowcaseContext) -> None:
    from app.modules.site_logistics.models import DeliveryBooking, DeliveryLine, Gate, LaydownZone

    north = ctx.add(
        Gate,
        name="ДЕМО — Портал север (камиони)",
        open_time="07:00",
        close_time="18:00",
        capacity_per_slot=2,
        access_kind="truck",
        max_axle_load_t="11.5",
        max_gross_t="40",
        max_height_m="4.2",
        notes=NOTE,
    )
    ctx.add(
        Gate,
        name="ДЕМО — Пешеходен вход изток",
        open_time="06:30",
        close_time="19:00",
        capacity_per_slot=1,
        access_kind="pedestrian",
    )
    for name, capacity, note in (
        ("Площадка А — армировка", "120 т", "Под кулокрана на блок Б"),
        ("Площадка Б — кофраж", "1500 м²", "До рампата на паркинга"),
        ("Площадка В — фасадни материали", "60 палета", "Резервирана за фасадата от следващия месец"),
    ):
        ctx.add(LaydownZone, name=f"ДЕМО — {name}", capacity_desc=capacity, usage_note=note)
    await ctx.session.flush()
    bookings = (
        ("ДЕМО Бетонов възел", "Бетоновоз 9 m³", "Бетон C25/30 — 42 m³", 1, 7, "approved"),
        ("ДЕМО Метали", "Камион с ремарке", "Армировка B500B — 18 т", 2, 9, "approved"),
        ("ДЕМО Асансьори", "Камион с кран", "Асансьорни водачи и машини", 12, 10, "requested"),
        ("ДЕМО Бетонов възел", "Бетоновоз 9 m³", "Бетон C25/30 — 36 m³", -1, 7, "completed"),
    )
    for supplier, vehicle, materials, offset, hour, status in bookings:
        booking = ctx.add(
            DeliveryBooking,
            gate_id=north.id,
            supplier_name=supplier,
            contact_name="Диспечер",
            vehicle_type=vehicle,
            materials_desc=materials,
            window_start=ctx.dt(offset, hour),
            window_end=ctx.dt(offset, hour + 2),
            status=status,
            direction="inbound",
            notes=NOTE,
        )
        await ctx.session.flush()
        ctx.add(DeliveryLine, delivery_id=booking.id, description=materials, quantity="1", unit="доставка")


async def _site_inventory(ctx: ShowcaseContext) -> None:
    from app.modules.site_inventory.models import StockItem, StockLocation, StockMovement

    store = ctx.add(
        StockLocation,
        name="ДЕМО — Склад на обекта",
        code="SKL-1",
        latitude="42.656000",
        longitude="23.283000",
        address="Обект ЖК „Витоша“",
    )
    yard = ctx.add(StockLocation, name="ДЕМО — Площадка за армировка", code="ARM-1")
    await ctx.session.flush()
    items = (
        (
            "Армировка B500B Ø12",
            "т",
            "1450",
            ctx.positions[2][1],
            yard,
            (("INBOUND", "24", -20), ("CONSUMPTION", "18", -6), ("INBOUND", "18", -2)),
        ),
        (
            "Дистанционери за армировка 35 mm",
            "бр.",
            "0.12",
            None,
            store,
            (("INBOUND", "5000", -15), ("CONSUMPTION", "3200", -3)),
        ),
        (
            "Хидроизолационна мембрана",
            "м²",
            "27.5",
            ctx.positions[1][1],
            store,
            (("INBOUND", "400", -160), ("CONSUMPTION", "380", -150), ("WASTE", "12", -150)),
        ),
        (
            "Керамични блокове 25 cm",
            "м²",
            "21",
            ctx.positions[3][0],
            yard,
            (("INBOUND", "900", -12), ("CONSUMPTION", "420", -4)),
        ),
    )
    for name, unit, cost, position, location, movements in items:
        item = ctx.add(
            StockItem,
            name=name,
            sku=f"DEMO-{len(name)}",
            unit=unit,
            boq_position_id=position.id if position else None,
            default_location_id=location.id,
            standard_unit_cost=cost,
            currency="EUR",
            reorder_point="10",
        )
        await ctx.session.flush()
        for kind, quantity, offset in movements:
            ctx.add(
                StockMovement,
                item_id=item.id,
                movement_type=kind,
                quantity=quantity,
                unit_cost=cost,
                currency="EUR",
                location_id=location.id,
                boq_position_id=position.id if position else None,
                occurred_at=ctx.dt(offset, 11),
                actor_id=ctx.owner_id,
                note="ДЕМО движение",
            )


async def _site_supervision(ctx: ShowcaseContext) -> None:
    from app.modules.site_supervision.models import SupervisionEntry, SupervisionVisit

    visits = (
        (-15, "structure", "reported", "Проверка на армировката на плоча +6.00, блок А — без забележки."),
        (-1, "structure", "conducted", "Плоча +9.00, блок Б — недостатъчен защитен слой; бетонирането се отлага."),
        (6, "mep", "planned", ""),
    )
    for offset, discipline, status, summary in visits:
        visit = ctx.add(
            SupervisionVisit,
            planned_date=ctx.date(offset),
            actual_date=ctx.date(offset) if status != "planned" else None,
            visitor="ДЕМО Надзор — инженер конструктор" if discipline == "structure" else "ДЕМО Надзор — инженер ОВК",
            discipline=discipline,
            status=status,
            summary=summary,
        )
        if status == "planned":
            continue
        await ctx.session.flush()
        entries = (
            (("1", "conformance", "Армировката съответства на проекта.", "closed"),)
            if offset == -15
            else (
                ("1", "deviation", "Защитен слой 25 mm при изискване 35 mm.", "open"),
                (
                    "2",
                    "instruction",
                    "Да се поставят дистанционери и да се извика надзор за повторна проверка.",
                    "open",
                ),
                ("3", "hidden_works", "Скрити работи: шахти ВК в плочата — приети.", "closed"),
            )
        )
        for ordinal, category, observation, entry_status in entries:
            ctx.add(
                SupervisionEntry,
                visit_id=visit.id,
                ordinal=ordinal,
                observation=observation,
                category=category,
                status=entry_status,
                resolved_at=ctx.dt(offset + 1) if entry_status == "closed" else None,
            )


# ══ People and resources ══════════════════════════════════════════════════


async def _resources(ctx: ShowcaseContext) -> None:
    from app.modules.resources.models import ResourceRequest

    # Required skills reference the firm-wide skills register, so they are
    # described in the text instead.
    for title, skills, start, days, quantity, priority, status in (
        ("Арматуристи за плочите на блок Б", "армиране, четене на кофражни планове", 1, 30, 6, "high", "open"),
        ("Монтажници на фасадно скеле", "скеле, работа на височина", 40, 20, 4, "med", "open"),
        ("Електротехници за таблата", "ел. инсталации, квалификационна група IV", 20, 60, 3, "med", "open"),
    ):
        ctx.add(
            ResourceRequest,
            requested_by=ctx.owner_id,
            title=f"ДЕМО — {title}",
            description=f"Умения: {skills}. {NOTE}",
            required_skills=[],
            start_at=ctx.dt(start, 7),
            end_at=ctx.dt(start + days, 17),
            quantity=quantity,
            priority=priority,
            status=status,
        )


async def _credentials(ctx: ShowcaseContext) -> None:
    from app.modules.credentials.models import Credential, CredentialRequirement

    for credential_type, applies_to, kind, description in (
        (
            "professional_license",
            "site_manager",
            "person",
            "Пълна проектантска / техническа правоспособност за техническия ръководител",
        ),
        ("training", "all", "person", "Инструктаж по безопасност и здраве при работа"),
        ("registration", "contractor", "company", "Вписване в Централния професионален регистър на строителя"),
    ):
        ctx.add(
            CredentialRequirement,
            credential_type=credential_type,
            applies_to=applies_to,
            holder_kind=kind,
            is_blocking=credential_type != "training",
            grace_days=14,
            description=description,
        )
    rows = (
        ("ДЕМО — Технически ръководител, блок А", "person", "professional_license", "КИИП (ДЕМО)", -700, 400),
        ("ДЕМО — Координатор по безопасност", "person", "certification", "Учебен център (ДЕМО)", -300, 25),
        ("ДЕМО — Бригадир кофраж", "person", "training", "ДЕМО Строител", -60, 305),
        ("ДЕМО Строител ООД", "company", "registration", "Камара на строителите (ДЕМО)", -500, 230),
        ("ДЕМО Хидроизолация ЕООД", "company", "registration", "Камара на строителите (ДЕМО)", -720, -10),
    )
    for name, kind, credential_type, authority, issued, valid in rows:
        ctx.add(
            Credential,
            holder_name=name,
            holder_kind=kind,
            credential_type=credential_type,
            authority=authority,
            identifier=f"DEMO-{abs(issued):04d}",
            jurisdiction="BG",
            issued_at=ctx.date(issued),
            valid_until=ctx.date(valid),
            status="expired" if valid < 0 else "expiring_soon" if valid < 30 else "active",
            notes=NOTE,
        )


async def _payroll(ctx: ShowcaseContext) -> None:
    from app.modules.payroll.models import PayrollBatch, PayrollEntry

    for back, status in ((1, "approved"), (0, "draft")):
        period = ctx.period(back)
        batch = ctx.add(
            PayrollBatch,
            period_label=f"ДЕМО — {period}",
            period_start=f"{period}-01",
            period_end=f"{period}-28",
            status=status,
            currency="EUR",
            notes=NOTE,
        )
        await ctx.session.flush()
        hours_total = amount_total = Decimal(0)
        for worker, hours, rate in (
            ("Арматурист 1", "168", "9.5"),
            ("Арматурист 2", "160", "9.5"),
            ("Кофражист 1", "172", "9"),
            ("Общ работник 1", "150", "7"),
        ):
            amount = _money(Decimal(hours) * Decimal(rate))
            hours_total += Decimal(hours)
            amount_total += amount
            ctx.add(
                PayrollEntry,
                batch_id=batch.id,
                worker=f"ДЕМО — {worker}",
                work_date=f"{period}-28",
                hours=hours,
                rate=rate,
                amount=format(amount, "f"),
                net_amount=format(_money(amount * Decimal("0.78")), "f"),
                currency="EUR",
                source="manual",
            )
        batch.total_hours = format(hours_total, "f")
        batch.total_amount = format(amount_total, "f")
        batch.total_deductions = format(_money(amount_total * Decimal("0.22")), "f")
        batch.total_net = format(_money(amount_total * Decimal("0.78")), "f")
        batch.entry_count = 4
        if status == "approved":
            batch.submitted_at = ctx.dt(-30 * back + 2)
            batch.submitted_by = str(ctx.owner_id)
            batch.approved_at = ctx.dt(-30 * back + 3)
            batch.approved_by = str(ctx.owner_id)


async def _prefab(ctx: ShowcaseContext) -> None:
    from app.modules.prefab.models import PrefabUnit, ProductionEvent

    stages = ("design", "approved_for_production", "in_production", "qa", "dispatched", "delivered", "installed")
    units = (
        ("DEMO-ST-A-01", "panel", "installed", "Сглобяемо стълбищно рамо, блок А, етаж 1–2", -40),
        ("DEMO-ST-A-02", "panel", "delivered", "Сглобяемо стълбищно рамо, блок А, етаж 2–3", 3),
        ("DEMO-ST-B-01", "panel", "in_production", "Сглобяемо стълбищно рамо, блок Б, етаж 1–2", 14),
        ("DEMO-BAL-01", "panel", "qa", "Сглобяема балконска плоча, блок А", 20),
        ("DEMO-POD-01", "pod", "approved_for_production", "Баня-модул за типов апартамент (пилотен)", 60),
    )
    for ref, kind, status, note, install in units:
        unit = ctx.add(
            PrefabUnit,
            ref=ref,
            unit_type=kind,
            status=status,
            target_install_date=ctx.date(install),
            drawing_ref="S-501",
            boq_position_id=ctx.positions[2][0].id,
            notes=note,
        )
        await ctx.session.flush()
        previous = None
        for step, stage in enumerate(stages[: stages.index(status) + 1]):
            ctx.add(
                ProductionEvent,
                unit_id=unit.id,
                stage=stage,
                from_stage=previous,
                at=ctx.dt(install - 40 + step * 5),
                note="ДЕМО",
                created_by=ctx.owner_id,
            )
            previous = stage


# ══ Environment and sustainability ════════════════════════════════════════


async def _carbon(ctx: ShowcaseContext) -> None:
    from app.modules.carbon.models import CarbonInventory, CarbonTarget, EmbodiedCarbonEntry, Scope1Entry, Scope2Entry

    inventory = ctx.add(
        CarbonInventory,
        name="ДЕМО — Въглероден отпечатък A1–A5",
        scope="cradle_to_gate",
        as_of_date=ctx.date(0),
        status="current",
        notes=NOTE,
    )
    await ctx.session.flush()
    embodied = (
        ("Бетон C25/30 и C30/37", "4350", "м³", "250"),
        ("Армировка B500B", "430000", "kg", "1.2"),
        ("Керамични блокове", "6800", "м²", "28"),
        ("Фасадна топлоизолация EPS", "5600", "м²", "9.5"),
        ("PVC дограма", "1450", "м²", "95"),
    )
    total = Decimal(0)
    for description, quantity, unit, factor in embodied:
        carbon = Decimal(quantity) * Decimal(factor)
        total += carbon
        ctx.add(
            EmbodiedCarbonEntry,
            inventory_id=inventory.id,
            description=description,
            quantity=quantity,
            unit=unit,
            factor_value_used=factor,
            carbon_kg=carbon,
            stage="a1a3",
            source="manual",
            match_confidence="medium",
        )
    for back in (3, 2, 1):
        start = date.fromisoformat(f"{ctx.period(back)}-01")
        end = start + timedelta(days=27)
        ctx.add(
            Scope1Entry,
            inventory_id=inventory.id,
            period_start=start,
            period_end=end,
            fuel_type="diesel",
            litres_or_m3="2400",
            emission_factor_kg_co2e_per_unit="2.68",
            total_co2e_kg=Decimal("2400") * Decimal("2.68"),
            source="manual",
            notes="Кулокран, бетонпомпа, товарачи",
        )
        ctx.add(
            Scope2Entry,
            inventory_id=inventory.id,
            period_start=start,
            period_end=end,
            energy_type="grid_electricity",
            kwh="18500",
            emission_factor_kg_co2e_per_kwh="0.41",
            market_or_location="location",
            total_co2e_kg=Decimal("18500") * Decimal("0.41"),
            supplier_name="ДЕМО Енергия",
        )
    inventory.totals = {"embodied_kg": float(total)}
    ctx.add(
        CarbonTarget,
        name="ДЕМО — Намаляване на вградения въглерод с 15%",
        target_type="absolute",
        baseline_value=float(total),
        target_value=float(total * Decimal("0.85")),
        baseline_year=ctx.today.year,
        target_year=ctx.today.year + 1,
        scope_set=["a1a3"],
        status="active",
        notes=NOTE,
    )


async def _esg(ctx: ShowcaseContext) -> None:
    from app.modules.esg.models import EsgEntry

    series = {
        "energy_diesel_l": (("2100", "2400", "2350", "2500"), "2600"),
        "energy_grid_kwh": (("15200", "17100", "18500", "19100"), "20000"),
        "water_m3": (("310", "355", "380", "402"), "420"),
        "waste_total_t": (("38", "41", "36", "44"), "45"),
        "waste_recycled_pct": (("62", "65", "71", "74"), "70"),
        "training_hours": (("24", "16", "32", "20"), "20"),
        "near_misses": (("2", "1", "3", "1"), None),
        "incidents": (("0", "0", "1", "1"), "0"),
    }
    for key, (values, target) in series.items():
        for back, value in zip((3, 2, 1, 0), values, strict=True):
            ctx.add(EsgEntry, metric_key=key, period=ctx.period(back), value=value, target=target, note="ДЕМО")


# ══ Geography, requirements, reporting ════════════════════════════════════


async def _geo(ctx: ShowcaseContext) -> None:
    from app.modules.geo_hub.models import GeoAnchor

    ctx.add(
        GeoAnchor,
        lat="42.6560000",
        lon="23.2830000",
        alt="610",
        epsg_code=4326,
        region_code="BG-22",
        address="София, район „Витоша“ (измислено местоположение)",
        accuracy_m="5",
    )


async def _requirements(ctx: ShowcaseContext) -> None:
    from app.modules.requirements.models import Requirement, RequirementSet

    requirement_set = ctx.add(
        RequirementSet,
        name="ДЕМО — Изисквания на възложителя",
        description=NOTE,
        source_type="manual",
        status="active",
        vocabulary="neutral",
        created_by=str(ctx.owner_id),
    )
    await ctx.session.flush()
    rows = (
        ("Външна стена", "U-стойност", "max", "0.28", "W/m²K", "energy", "must", "design", "analysis", 4),
        ("Прозорци", "U-стойност", "max", "0.9", "W/m²K", "energy", "must", "tender", "document_review", 4),
        (
            "Плоча между етажите",
            "Изолация от ударен шум",
            "max",
            "53",
            "dB",
            "acoustics",
            "should",
            "construction",
            "test",
            2,
        ),
        (
            "Бетон за конструкцията",
            "Клас по якост",
            "min",
            "C25/30",
            "",
            "structure",
            "must",
            "construction",
            "test",
            2,
        ),
        ("Подземен паркинг", "Брой места", "min", "40", "бр.", "general", "must", "design", "inspection", 1),
        ("Сграда", "Енергиен клас", "equals", "A", "", "energy", "must", "handover", "document_review", None),
    )
    for entity, attribute, kind, value, unit, category, priority, phase, method, section in rows:
        ctx.add(
            Requirement,
            requirement_set_id=requirement_set.id,
            entity=entity,
            attribute=attribute,
            constraint_type=kind,
            constraint_value=value,
            unit=unit,
            category=category,
            priority=priority,
            status="linked" if section is not None else "open",
            originator="ДЕМО Възложител",
            originator_role="client",
            phase=phase,
            verification_method=method,
            linked_position_id=ctx.positions[section][0].id if section is not None else None,
            created_by=str(ctx.owner_id),
        )


async def _reporting(ctx: ShowcaseContext) -> None:
    from app.modules.reporting.models import GeneratedReport, KPISnapshot

    for back, cpi, spi, consumed, progress, defects, rfis in (
        (3, "0.97", "0.94", "31", "30", 2, 3),
        (2, "0.97", "0.95", "36", "35", 3, 2),
        (1, "0.96", "0.95", "41.5", "40", 4, 2),
        (0, "0.96", "0.94", "46", "44", 5, 3),
    ):
        ctx.add(
            KPISnapshot,
            snapshot_date=f"{ctx.period(back)}-28",
            cpi=cpi,
            spi=spi,
            budget_consumed_pct=consumed,
            open_defects=defects,
            open_observations=2,
            schedule_progress_pct=progress,
            open_rfis=rfis,
            open_submittals=2,
            risk_score_avg="1.4",
        )
    for report_type, title, back in (
        ("project_status", "Месечен доклад за състоянието на проекта", 1),
        ("cost_report", "Доклад за разходите и прогнозата", 1),
        ("safety_report", "Доклад по безопасност", 0),
    ):
        ctx.add(
            GeneratedReport,
            report_type=report_type,
            title=f"ДЕМО — {title}",
            generated_at=ctx.dt(-30 * back + 1).isoformat(),
            generated_by=ctx.owner_id,
            format="pdf",
            currency="EUR",
            data_snapshot={"note": NOTE},
        )


async def _qms(ctx: ShowcaseContext) -> None:
    from app.modules.qms.models import ITPItem, ITPPlan, QMSAudit, QMSInspection

    plan = ctx.add(
        ITPPlan,
        name="ДЕМО — План за контрол и изпитване: стоманобетон",
        work_type="concrete",
        wbs_ref="03",
        status="active",
        version=1,
    )
    await ctx.session.flush()
    items = []
    for sequence, (name, point, role, frequency) in enumerate(
        (
            ("Приемане на кофража", "witness", "Технически ръководител", "всеки участък"),
            ("Приемане на армировката", "hold", "Строителен надзор", "всеки участък"),
            ("Консистенция на бетона при доставка", "review", "Отговорник по качеството", "всеки бетоновоз"),
            ("Якост на кубчета 28 дни", "review", "Лаборатория", "на 50 m³"),
        )
    ):
        items.append(
            ctx.add(
                ITPItem,
                itp_plan_id=plan.id,
                sequence=sequence,
                control_point_name=name,
                criteria="По проект и БДС EN 13670 (учебно)",
                frequency=frequency,
                method="визуално / измерване",
                hold_witness_point=point,
                responsible_role=role,
                boq_position_id=ctx.positions[2][sequence % 3].id,
            )
        )
    await ctx.session.flush()
    for item, location, offset, status in (
        (items[1], "Блок А, плоча +6.00", -16, "passed"),
        (items[1], "Блок Б, плоча +9.00", -1, "failed"),
        (items[0], "Блок Б, стени етаж 3", 3, "scheduled"),
    ):
        ctx.add(
            QMSInspection,
            itp_item_id=item.id,
            location_ref=location,
            inspector_user_id=ctx.owner_id,
            scheduled_at=ctx.day(offset),
            performed_at=ctx.day(offset) if status != "scheduled" else None,
            status=status,
            notes=NOTE,
        )
    ctx.add(
        QMSAudit,
        audit_type="internal",
        planned_date=ctx.day(10),
        audit_scope="Управление на документацията за материали и сертификати",
        standard_ref="ISO 9001",
        status="planned",
    )


async def _finance_evm(ctx: ShowcaseContext) -> None:
    from app.modules.finance.models import EVMSnapshot

    bac = _money(ctx.net_total)
    for back, pv, ev, ac in ((2, "0.37", "0.35", "0.36"), (1, "0.42", "0.40", "0.415"), (0, "0.47", "0.44", "0.46")):
        planned, earned, actual = (_money(bac * Decimal(x)) for x in (pv, ev, ac))
        cpi, spi = earned / actual, earned / planned
        eac = _money(bac / cpi)
        ctx.add(
            EVMSnapshot,
            snapshot_date=ctx.day(-30 * back),
            bac=format(bac, "f"),
            pv=format(planned, "f"),
            ev=format(earned, "f"),
            ac=format(actual, "f"),
            sv=format(earned - planned, "f"),
            cv=format(earned - actual, "f"),
            spi=format(spi.quantize(Decimal("0.001")), "f"),
            cpi=format(cpi.quantize(Decimal("0.001")), "f"),
            eac=format(eac, "f"),
            vac=format(bac - eac, "f"),
            etc=format(eac - actual, "f"),
            tcpi=format(((bac - earned) / (bac - actual)).quantize(Decimal("0.001")), "f"),
        )


async def _schedule_baseline(ctx: ShowcaseContext) -> None:
    from app.modules.schedule.models import ScheduleBaseline

    snapshot = {
        "activities": [
            {
                "id": str(a.id),
                "name": a.name,
                "wbs_code": a.wbs_code,
                "start_date": a.start_date,
                "end_date": a.end_date,
                "duration_days": a.duration_days,
            }
            for a in ctx.activities
        ]
    }
    ctx.add(
        ScheduleBaseline,
        schedule_id=ctx.schedule.id,
        name="ДЕМО — Базов график (одобрен)",
        baseline_date=ctx.day(-262),
        snapshot_data=snapshot,
        is_active=True,
    )


async def _risks_extra(ctx: ShowcaseContext) -> None:
    from app.modules.risk.models import RiskItem
    from app.modules.risk.service import _compute_risk_tier, _probability_to_score

    rows = (
        (
            "Несъответствия при защитния бетонен слой",
            "0.3",
            "8000",
            5,
            "technical",
            "Чеклист преди бетониране и повторна проверка от надзора.",
        ),
        (
            "Отказ на купувачи след промяна в цените",
            "0.2",
            "60000",
            0,
            "financial",
            "Ясни договорни клаузи и гъвкав разсрочен план.",
        ),
        (
            "Силни ветрове при монтаж на фасадното скеле",
            "0.25",
            "6000",
            4,
            "safety",
            "Спиране на работа при вятър над 15 m/s; анкериране по проект.",
        ),
    )
    for index, (title, probability, cost, delay, category, mitigation) in enumerate(rows, 10):
        score = _probability_to_score(float(probability))
        ctx.add(
            RiskItem,
            code=f"DEMO-R-{index:02d}",
            title=title,
            description=NOTE,
            category=category,
            probability=probability,
            impact_cost=cost,
            impact_schedule_days=delay,
            impact_severity="medium",
            risk_score=str(Decimal(probability) * 3),
            status="identified" if index != 11 else "mitigating",
            currency="EUR",
            probability_score=score,
            impact_score_cost=3,
            impact_score_time=3,
            risk_tier=_compute_risk_tier(score, 3),
            mitigation_strategy=mitigation,
            owner_user_id=ctx.owner_id,
            owner_name="Ръководител на демо проекта",
        )


# ══ Model coordination, assemblies, validation ════════════════════════════


async def _assemblies(ctx: ShowcaseContext) -> None:
    from app.modules.assemblies.models import Assembly, Component

    rows = (
        (
            "DEMO-AS-01",
            "Типова баня в апартамент — инсталации и облицовки",
            "комплект",
            "Довършителни работи",
            (
                ("Фаянс и теракот с лепило", "material", "24", "м²", "38"),
                ("Санитарен фаянс — комплект", "material", "1", "комплект", "620"),
                ("Труд — облицовчик", "labor", "16", "ч", "22"),
                ("Труд — водопроводчик", "labor", "8", "ч", "24"),
            ),
        ),
        (
            "DEMO-AS-02",
            "Стоманобетонна плоча 20 cm — на м²",
            "м²",
            "Стоманобетонна конструкция",
            (
                ("Бетон C25/30", "material", "0.2", "м³", "155"),
                ("Армировка B500B", "material", "0.022", "т", "1450"),
                ("Кофраж — наем и монтаж", "equipment", "1", "м²", "25"),
            ),
        ),
    )
    for code, name, unit, category, components in rows:
        total = sum((Decimal(q) * Decimal(c) for _, _, q, _, c in components), Decimal(0))
        assembly = ctx.add(
            Assembly,
            code=f"{code}-{ctx.tag}",
            name=f"ДЕМО — {name}",
            description=NOTE,
            unit=unit,
            category=category,
            total_rate=format(_money(total), "f"),
            currency="EUR",
            is_template=False,
            owner_id=ctx.owner_id,
        )
        await ctx.session.flush()
        for index, (description, kind, quantity, c_unit, cost) in enumerate(components):
            ctx.add(
                Component,
                assembly_id=assembly.id,
                description=description,
                resource_type=kind,
                quantity=quantity,
                unit=c_unit,
                unit_cost=cost,
                total=format(_money(Decimal(quantity) * Decimal(cost)), "f"),
                sort_order=index,
            )


async def _bim_requirements(ctx: ShowcaseContext) -> None:
    from app.modules.bim_requirements.models import BIMRequirement, BIMRequirementSet

    requirement_set = ctx.add(
        BIMRequirementSet,
        name="ДЕМО — Изисквания към BIM модела (EIR)",
        description=NOTE,
        source_format="manual",
        created_by=str(ctx.owner_id),
    )
    await ctx.session.flush()
    for element, group, prop, constraint in (
        ("IfcWall", "Pset_WallCommon", "FireRating", {"type": "exists"}),
        ("IfcWall", "Pset_WallCommon", "ThermalTransmittance", {"type": "max", "value": 0.28}),
        ("IfcDoor", "Pset_DoorCommon", "FireRating", {"type": "exists"}),
        ("IfcSpace", "Pset_SpaceCommon", "NetFloorArea", {"type": "exists"}),
    ):
        ctx.add(
            BIMRequirement,
            requirement_set_id=requirement_set.id,
            element_filter={"ifc_class": element},
            property_group=group,
            property_name=prop,
            constraint_def=constraint,
            source_format="manual",
            source_ref="ДЕМО EIR, т. 4",
        )


async def _bcf(ctx: ShowcaseContext) -> None:
    from app.modules.bcf.models import BCFComment, BCFTopic

    topics = (
        ("Колизия: вентилационен канал и греда в сутерена", "Clash", "Open", "High", -6),
        ("Липсващ отвор за ВК в плоча +9.00, блок Б", "Issue", "Open", "Normal", -2),
        ("Неуточнена височина на окачения таван в общите части", "Request", "Closed", "Low", -20),
    )
    for index, (title, kind, status, priority, offset) in enumerate(topics, 1):
        topic = ctx.add(
            BCFTopic,
            guid=str(uuid.uuid4()),
            title=f"ДЕМО — {title}",
            description=NOTE,
            topic_type=kind,
            topic_status=status,
            priority=priority,
            stage="Construction",
            topic_index=index,
            assigned_to="Координатор BIM",
            due_date=ctx.dt(offset + 10),
            labels=["ДЕМО", "Координация"],
            creation_author="Координатор BIM",
            creation_date=ctx.dt(offset),
        )
        await ctx.session.flush()
        ctx.add(
            BCFComment,
            guid=str(uuid.uuid4()),
            topic_id=topic.id,
            comment_text="Моля за решение до следващата координационна среща.",
            author="Координатор BIM",
            date=ctx.dt(offset, 11),
        )


async def _validation(ctx: ShowcaseContext) -> None:
    from app.modules.validation.service import ValidationModuleService

    await ValidationModuleService(ctx.session).run_validation(
        ctx.project.id, ctx.boq.id, ["boq_quality", "bulgaria"], user_id=ctx.owner_id
    )


# ══ Photos ════════════════════════════════════════════════════════════════

#: (days ago, caption, category, floors built in block A and block B, crane)
DEMO_PHOTOS: tuple[tuple[int, str, str, int, int, bool], ...] = (
    (-230, "Изкоп и укрепване на строителната яма", "progress", -1, -1, False),
    (-170, "Фундаментна плоча на подземния паркинг", "progress", 0, 0, True),
    (-60, "Груб строеж — блок А, етаж 2", "progress", 2, 1, True),
    (-16, "Армиране на плоча +6.00, блок А", "progress", 4, 3, True),
    (-6, "Доставка на армировка — площадка А", "delivery", 5, 3, True),
    (-1, "Плоча +9.00, блок Б — проверка на защитния слой", "defect", 5, 4, True),
)


def render_demo_photos(today: date) -> list[tuple[str, bytes, bytes, str, str, datetime]]:
    """Draw the walkthrough's site pictures as plainly labelled illustrations.

    The pictures are drawn, not photographed, and say so on the image, so
    nobody mistakes them for evidence from a real site. Returns
    ``(file name, jpeg, thumbnail jpeg, caption, category, taken at)``.
    """
    import io
    from pathlib import Path

    from PIL import Image, ImageDraw, ImageFont

    fonts = Path(__file__).resolve().parent / "fonts"
    regular = ImageFont.truetype(str(fonts / "DejaVuSans.ttf"), 30)
    bold = ImageFont.truetype(str(fonts / "DejaVuSans-Bold.ttf"), 34)
    small = ImageFont.truetype(str(fonts / "DejaVuSans.ttf"), 24)
    width, height, ground = 1280, 853, 620
    photos = []
    for index, (offset, caption, category, floors_a, floors_b, crane) in enumerate(DEMO_PHOTOS, 1):
        image = Image.new("RGB", (width, height))
        draw = ImageDraw.Draw(image)
        for y in range(ground):
            shade = int(150 + 90 * y / ground)
            draw.line([(0, y), (width, y)], fill=(shade - 40, shade - 10, 255))
        draw.polygon([(0, ground), (260, 430), (520, ground)], fill=(120, 140, 160))
        draw.polygon([(380, ground), (700, 380), (1050, ground)], fill=(105, 125, 150))
        draw.rectangle([0, ground, width, height], fill=(150, 125, 95))
        if floors_a < 0:
            draw.rectangle([240, ground, 1040, ground + 120], fill=(110, 90, 70))
            for x in range(250, 1040, 60):
                draw.line([(x, ground), (x, ground + 120)], fill=(80, 80, 80), width=6)
        for left, floors in ((220, floors_a), (700, floors_b)):
            if floors < 0:
                continue
            draw.rectangle([left, ground - 18, left + 380, ground], fill=(165, 165, 160))
            for floor in range(floors):
                top = ground - 18 - (floor + 1) * 56
                draw.rectangle(
                    [left, top, left + 380, top + 56], fill=(190, 190, 185), outline=(120, 120, 115), width=3
                )
                for column in range(left + 20, left + 380, 72):
                    draw.rectangle([column, top + 14, column + 36, top + 50], fill=(110, 110, 105))
            if floors:
                top = ground - 18 - floors * 56
                for bar in range(left, left + 381, 12):
                    draw.line([(bar, top - 22), (bar, top)], fill=(150, 70, 40), width=2)
        if crane:
            draw.line([(640, ground), (640, 150)], fill=(230, 170, 20), width=14)
            draw.line([(470, 160), (1150, 160)], fill=(230, 170, 20), width=12)
            draw.line([(640, 110), (470, 160)], fill=(90, 90, 90), width=3)
            draw.line([(640, 110), (1150, 160)], fill=(90, 90, 90), width=3)
            draw.line([(980, 160), (980, 300)], fill=(60, 60, 60), width=3)
            draw.rectangle([955, 300, 1005, 330], fill=(150, 70, 40))
        draw.rectangle([0, height - 120, width, height], fill=(20, 30, 45))
        draw.text((32, height - 104), "ДЕМО ИЛЮСТРАЦИЯ — не е снимка от реален обект", font=bold, fill=(255, 200, 60))
        draw.text((32, height - 56), caption, font=regular, fill=(240, 240, 240))
        taken = datetime.combine(today + timedelta(days=offset), time(11, 30), UTC)
        draw.text((width - 210, 24), taken.date().isoformat(), font=small, fill=(30, 40, 60))
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=85)
        thumb = image.copy()
        thumb.thumbnail((400, 400))
        thumb_buffer = io.BytesIO()
        thumb.save(thumb_buffer, "JPEG", quality=80)
        photos.append(
            (f"DEMO-photo-{index:02d}.jpg", buffer.getvalue(), thumb_buffer.getvalue(), caption, category, taken)
        )
    return photos


# ══ Drawings, BIM model and quantity bill ═════════════════════════════════


async def _drawings(ctx: ShowcaseContext) -> None:
    """PDF, DXF and IFC of block A, with quantities taken off into a КС."""
    from app.core.bulgarian_demo_drawings import install_drawings

    ctx.refs["drawings"] = await install_drawings(ctx)


# ══ Registry ══════════════════════════════════════════════════════════════

Seeder = Callable[[ShowcaseContext], Awaitable[None]]

SHOWCASE: tuple[tuple[str, Seeder], ...] = (
    ("projects", _project_frame),
    ("teams", _team_roster),
    ("meetings", _meetings),
    ("rfi", _rfi),
    ("interface_management", _interfaces),
    ("correspondence", _correspondence),
    ("phonelog", _phone_log),
    ("cde", _cde),
    ("submittals", _submittals),
    ("transmittals", _transmittals),
    ("source_data", _source_data),
    ("review_authority", _review_authority),
    ("inspections", _inspections),
    ("ncr", _ncr),
    ("construction_control", _construction_control),
    ("punchlist", _punch_extra),
    ("forms", _forms),
    ("safety", _safety),
    ("hse_advanced", _hse_advanced),
    ("temporary_works", _temporary_works),
    ("commissioning", _commissioning),
    ("closeout", _closeout),
    ("defects_liability", _defects_liability),
    ("daily_diary", _daily_diary),
    ("fieldreports", _field_reports_extra),
    ("field_time", _field_time),
    ("contracts", _contracts),
    ("procurement", _procurement),
    ("rfq_bidding", _rfq),
    ("bid_management", _bid_management),
    ("variations", _variations),
    ("moc", _moc),
    ("changeorders", _change_orders),
    ("estimate_basis", _estimate_basis),
    ("preliminaries", _preliminaries),
    ("allowances", _allowances),
    ("design_options", _design_options),
    ("rom_estimate", _rom_estimate),
    ("schedule_advanced", _schedule_advanced),
    ("costmodel", _cost_model),
    ("progress", _progress),
    ("full_evm", _full_evm),
    ("cvr", _cvr),
    ("property_dev", _property_dev),
    ("site_prep", _site_prep),
    ("site_logistics", _site_logistics),
    ("site_inventory", _site_inventory),
    ("site_supervision", _site_supervision),
    ("resources", _resources),
    ("credentials", _credentials),
    ("payroll", _payroll),
    ("prefab", _prefab),
    ("carbon", _carbon),
    ("esg", _esg),
    ("geo_hub", _geo),
    ("requirements", _requirements),
    ("reporting", _reporting),
    ("qms", _qms),
    ("finance", _finance_evm),
    ("schedule", _schedule_baseline),
    ("risk", _risks_extra),
    ("assemblies", _assemblies),
    ("bim_requirements", _bim_requirements),
    ("bcf", _bcf),
    ("validation", _validation),
    ("drawings", _drawings),
)


async def install_module_showcase(ctx: ShowcaseContext) -> dict[str, list[str]]:
    """Run every group in its own savepoint; report what was filled or skipped."""
    filled: list[str] = []
    skipped: list[str] = []
    for key, seeder in SHOWCASE:
        try:
            async with ctx.session.begin_nested():
                await seeder(ctx)
                await ctx.session.flush()
        except Exception:
            logger.exception("Bulgarian demo showcase: module %s was skipped", key)
            skipped.append(key)
        else:
            filled.append(key)
    return {"filled": filled, "skipped": skipped}

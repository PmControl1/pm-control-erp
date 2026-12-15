"""Invented projects, contragents, reference projects, and two-version budgets.

Covers T02 requirements 2, 3, and 4:
- Three synthetic projects with area entries (РЗП, garage, ground floor, offices,
  roof, landscaping) and explicit РЗП denominator selection.
- Invented contragents with valid-checksum Bulgarian ЕИК numbers (including one
  13-digit branch ЕИК) validated via ``app.core.party_identifiers.bg.check_eik``.
- Two reference projects carrying areas and actual rates only.
- Two-version budgets (one approved with frozen area snapshots, one draft linked
  to live areas) with multiple lines per activity, single-area and summed-area
  bases, typed quantity lines, and a contingency percentage line.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from tests.fixtures.pm_synthetic.rng import (
    anchor_date_for_seed,
    deterministic_uuid,
    generate_valid_bg_iban,
    generate_valid_branch_eik,
    generate_valid_eik,
    money_str,
    q2,
    seeded_rng,
)

# (key, name_bg, name_en, role, city, street, postcode, contact_bg, email_local, phone_suffix)
_CONTRAGENT_SPECS: tuple[tuple[str, str, str, str, str, str, str, str, str, str], ...] = (
    (
        "investor_alpha",
        "Алфа Инвест Синтетик АД",
        "Alpha Invest Synthetic AD",
        "investor",
        "София",
        "бул. Синтетичен 10",
        "1000",
        "инж. Камен Петров",
        "investor-alpha",
        "101",
    ),
    (
        "contractor_beta",
        "Бета Монолит Строй ЕООД",
        "Beta Monolith Stroy EOOD",
        "contractor",
        "София",
        "ул. Учебна 22",
        "1407",
        "инж. Георги Милев",
        "beta-monolith",
        "102",
    ),
    (
        "contractor_gamma",
        "Гама Клима Инженеринг ООД",
        "Gamma Klima Engineering OOD",
        "contractor",
        "София",
        "ул. Моделна 14",
        "1505",
        "инж. Елена Стоева",
        "gamma-klima",
        "103",
    ),
    (
        "contractor_delta",
        "Делта Волт Системи ЕООД",
        "Delta Volt Systems EOOD",
        "contractor",
        "Пловдив",
        "бул. Примерен 45",
        "4000",
        "инж. Николай Колев",
        "delta-volt",
        "104",
    ),
    (
        "contractor_epsilon",
        "Епсилон Фасад Тех ООД",
        "Epsilon Facade Tech OOD",
        "contractor",
        "София",
        "ул. Опитна 8",
        "1784",
        "инж. Радослав Динев",
        "epsilon-facade",
        "105",
    ),
    (
        "designer_zeta",
        "Зета Проект Студио ООД",
        "Zeta Project Studio OOD",
        "designer",
        "София",
        "ул. Чертожна 3",
        "1142",
        "арх. Мария Илиева",
        "zeta-design",
        "106",
    ),
    (
        "supervisor_theta",
        "Тета Надзор Консулт ЕООД",
        "Theta Supervision Consult EOOD",
        "supervisor",
        "София",
        "ул. Контролна 19",
        "1000",
        "инж. Пламен Василев",
        "theta-supervision",
        "107",
    ),
    (
        "supplier_kappa",
        "Капа Доставки Материали ЕООД",
        "Kappa Materials Supply EOOD",
        "supplier",
        "Пловдив",
        "ул. Складова 31",
        "4004",
        "Стефан Николов",
        "kappa-supply",
        "108",
    ),
    (
        "contractor_lambda",
        "Ламбда ВиК Инсталации ООД",
        "Lambda Plumbing Installations OOD",
        "contractor",
        "Варна",
        "ул. Хидротехническа 11",
        "9000",
        "инж. Виктор Христов",
        "lambda-plumbing",
        "109",
    ),
    (
        "contractor_sigma",
        "Сигма Интериор Монтаж ЕООД",
        "Sigma Interior Fitout EOOD",
        "contractor",
        "София",
        "ул. Довършителна 6",
        "1618",
        "Диана Тодорова",
        "sigma-interior",
        "110",
    ),
    (
        "supplier_omega",
        "Омега Лифт Сервиз ООД",
        "Omega Lift Service OOD",
        "supplier",
        "Варна",
        "бул. Индустриален 54",
        "9009",
        "инж. Борис Атанасов",
        "omega-lift",
        "111",
    ),
    (
        "contractor_phi",
        "Фи Парк Благоустрояване ЕООД",
        "Phi Park Landscaping EOOD",
        "contractor",
        "Пловдив",
        "ул. Паркова 17",
        "4002",
        "ланд. арх. Невена Янева",
        "phi-landscape",
        "112",
    ),
)

_AREA_LABELS: dict[str, tuple[str, str]] = {
    "rzp_with_basement": ("РЗП с подземни нива", "Gross built-up area (with basement)"),
    "rzp_above_ground": ("РЗП надземно", "Gross built-up area (above ground)"),
    "garage": ("Подземен гараж", "Underground garage"),
    "ground_floor": ("Партерен етаж", "Ground floor"),
    "offices": ("Офисни площи", "Office areas"),
    "roof": ("Покрив и покривни тераси", "Roof and roof terraces"),
    "landscaping": ("Озеленяване и благоустрояване", "Landscaping"),
}


def build_contragents(seed: int) -> list[dict[str, Any]]:
    """Build 12 invented Bulgarian contragents with valid-checksum ЕИКs and IBANs."""
    rng = seeded_rng(seed, "contragents")
    used_eiks: set[str] = set()
    contragents: list[dict[str, Any]] = []

    for idx, (
        key,
        name_bg,
        name_en,
        role,
        city,
        street,
        postcode,
        contact_name,
        email_local,
        phone_suffix,
    ) in enumerate(_CONTRAGENT_SPECS):
        eik = generate_valid_eik(rng, used=used_eiks)
        iban = generate_valid_bg_iban(rng)
        entry: dict[str, Any] = {
            "id": deterministic_uuid(seed, "contragent", key),
            "key": key,
            "name_bg": name_bg,
            "name_en": name_en,
            "role": role,
            "country_code": "BG",
            "eik": eik,
            "vat_id": f"BG{eik}",
            "iban": iban,
            "bic": "SYNBGSF",
            "address": {
                "street": street,
                "city": city,
                "postcode": postcode,
                "country_code": "BG",
            },
            "contact_name": contact_name,
            "contact_email": f"{email_local}@synthetic-pm.example",
            "contact_phone": f"+359 2 555 0{phone_suffix}",
        }
        # Give the regional supplier a valid 13-digit branch ЕИК as well to test branch codes.
        if idx == 7:
            entry["branch_eik"] = generate_valid_branch_eik(eik, 1)
        contragents.append(entry)
    return contragents


def _area_entries(
    seed: int,
    project_code: str,
    areas_m2: dict[str, Decimal],
    rzp_key: str = "rzp_with_basement",
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for key, area_val in areas_m2.items():
        label_bg, label_en = _AREA_LABELS[key]
        entries.append(
            {
                "id": deterministic_uuid(seed, "area", project_code, key),
                "key": key,
                "label_bg": label_bg,
                "label_en": label_en,
                "unit": "m2",
                "area_m2": money_str(area_val),
                "is_rzp_denominator": key == rzp_key,
            }
        )
    return entries


def build_projects(seed: int, contragents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build 3 synthetic projects with complete area schedules (РЗП, garage, ground floor, offices, roof, landscaping)."""
    anchor = anchor_date_for_seed(seed)
    investor_id = next(c["id"] for c in contragents if c["key"] == "investor_alpha")
    supervisor_id = next(c["id"] for c in contragents if c["key"] == "supervisor_theta")

    project_specs: list[dict[str, Any]] = [
        {
            "code": "PRJ-SYN-01",
            "name_bg": "Синтетичен обект „Северна Дъга“",
            "name_en": "Synthetic Project North Arc",
            "city": "София",
            "address": "бул. Тестов 100, София",
            "currency": "EUR",
            "status": "active",
            "is_completed": False,
            "start_date": date(anchor.year, 1, 15).isoformat(),
            "end_date": (date(anchor.year, 1, 15) + timedelta(days=540)).isoformat(),
            "rzp_denominator_key": "rzp_with_basement",
            "areas": {
                "rzp_with_basement": Decimal("14800.00"),
                "rzp_above_ground": Decimal("11600.00"),
                "garage": Decimal("3200.00"),
                "ground_floor": Decimal("1450.00"),
                "offices": Decimal("8900.00"),
                "roof": Decimal("1520.00"),
                "landscaping": Decimal("2100.00"),
            },
        },
        {
            "code": "PRJ-SYN-02",
            "name_bg": "Синтетичен обект „Южен Квартет“",
            "name_en": "Synthetic Project South Quartet",
            "city": "Пловдив",
            "address": "ул. Моделна 42, Пловдив",
            "currency": "EUR",
            "status": "active",
            "is_completed": False,
            "start_date": date(anchor.year, 2, 1).isoformat(),
            "end_date": (date(anchor.year, 2, 1) + timedelta(days=480)).isoformat(),
            "rzp_denominator_key": "rzp_with_basement",
            "areas": {
                "rzp_with_basement": Decimal("9600.00"),
                "rzp_above_ground": Decimal("7500.00"),
                "garage": Decimal("2100.00"),
                "ground_floor": Decimal("1150.00"),
                "offices": Decimal("5800.00"),
                "roof": Decimal("1180.00"),
                "landscaping": Decimal("1650.00"),
            },
        },
        {
            "code": "PRJ-SYN-03",
            "name_bg": "Синтетичен обект „Морски Хоризонт“",
            "name_en": "Synthetic Project Sea Horizon",
            "city": "Варна",
            "address": "ул. Приморски тест 7, Варна",
            "currency": "EUR",
            "status": "completed",
            "is_completed": True,
            "start_date": date(anchor.year - 2, 3, 1).isoformat(),
            "end_date": date(anchor.year - 1, 11, 30).isoformat(),
            "rzp_denominator_key": "rzp_with_basement",
            "areas": {
                "rzp_with_basement": Decimal("6400.00"),
                "rzp_above_ground": Decimal("5200.00"),
                "garage": Decimal("1200.00"),
                "ground_floor": Decimal("840.00"),
                "offices": Decimal("3900.00"),
                "roof": Decimal("860.00"),
                "landscaping": Decimal("1320.00"),
            },
        },
    ]

    projects: list[dict[str, Any]] = []
    for spec in project_specs:
        areas_dict: dict[str, Decimal] = spec["areas"]
        rzp_key = spec["rzp_denominator_key"]
        projects.append(
            {
                "id": deterministic_uuid(seed, "project", spec["code"]),
                "code": spec["code"],
                "name_bg": spec["name_bg"],
                "name_en": spec["name_en"],
                "city": spec["city"],
                "address": spec["address"],
                "currency": spec["currency"],
                "status": spec["status"],
                "is_completed": spec["is_completed"],
                "start_date": spec["start_date"],
                "end_date": spec["end_date"],
                "investor_contragent_id": investor_id,
                "supervisor_contragent_id": supervisor_id,
                "rzp_denominator_key": rzp_key,
                "rzp_area_m2": money_str(areas_dict[rzp_key]),
                "area_entries": _area_entries(seed, spec["code"], areas_dict, rzp_key=rzp_key),
            }
        )
    return projects


def build_reference_projects(seed: int, catalogue: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build 2 synthetic reference projects carrying areas and activity rates only."""
    activity_id_by_code = {a["code"]: a["id"] for a in catalogue}

    ref_specs: list[dict[str, Any]] = [
        {
            "code": "REF-SYN-01",
            "name_bg": "Референтен обект „Източен Бизнес Център“ (2025)",
            "name_en": "Reference East Business Center (2025)",
            "completion_year": 2025,
            "city": "София",
            "currency": "EUR",
            "rate_label": "final",
            "areas": {
                "rzp_with_basement": Decimal("10500.00"),
                "rzp_above_ground": Decimal("8100.00"),
                "garage": Decimal("2400.00"),
                "ground_floor": Decimal("1100.00"),
                "offices": Decimal("6200.00"),
                "roof": Decimal("1200.00"),
                "landscaping": Decimal("1500.00"),
            },
            # (activity_code, basis_area_keys, rate_per_unit)
            "rate_rows": [
                ("01.1", ["rzp_with_basement"], Decimal("18.50")),
                ("01.2", ["rzp_with_basement"], Decimal("11.20")),
                ("02.1", ["garage"], Decimal("295.00")),
                ("02.2", ["rzp_above_ground"], Decimal("240.00")),
                ("02.3", ["roof"], Decimal("135.00")),
                ("03.1", ["rzp_with_basement"], Decimal("54.00")),
                ("03.2", ["offices"], Decimal("62.00")),
                ("03.3", ["rzp_with_basement"], Decimal("29.00")),
                ("04.1", ["offices", "ground_floor"], Decimal("118.00")),
                ("04.2", ["offices", "ground_floor"], Decimal("74.00")),
                ("05.1", ["rzp_above_ground"], Decimal("48.00")),
                ("05.2", ["offices"], Decimal("85.00")),
                ("06.2", ["landscaping"], Decimal("52.00")),
            ],
        },
        {
            "code": "REF-SYN-02",
            "name_bg": "Референтен обект „Западен Офис Комплекс“ (2026)",
            "name_en": "Reference West Office Complex (2026)",
            "completion_year": 2026,
            "city": "Пловдив",
            "currency": "EUR",
            "rate_label": "final",
            "areas": {
                "rzp_with_basement": Decimal("7800.00"),
                "rzp_above_ground": Decimal("6100.00"),
                "garage": Decimal("1700.00"),
                "ground_floor": Decimal("900.00"),
                "offices": Decimal("4600.00"),
                "roof": Decimal("950.00"),
                "landscaping": Decimal("1100.00"),
            },
            "rate_rows": [
                ("01.1", ["rzp_with_basement"], Decimal("17.00")),
                ("01.2", ["rzp_with_basement"], Decimal("10.50")),
                ("02.1", ["garage"], Decimal("280.00")),
                ("02.2", ["rzp_above_ground"], Decimal("232.00")),
                ("02.3", ["roof"], Decimal("128.00")),
                ("03.1", ["rzp_with_basement"], Decimal("51.00")),
                ("03.2", ["offices"], Decimal("59.00")),
                ("03.3", ["rzp_with_basement"], Decimal("27.50")),
                ("04.1", ["offices", "ground_floor"], Decimal("112.00")),
                ("04.2", ["offices", "ground_floor"], Decimal("70.00")),
                ("05.1", ["rzp_above_ground"], Decimal("45.00")),
                ("05.2", ["offices"], Decimal("82.00")),
                ("06.2", ["landscaping"], Decimal("48.00")),
            ],
        },
    ]

    references: list[dict[str, Any]] = []
    for spec in ref_specs:
        areas_dict: dict[str, Decimal] = spec["areas"]
        rzp = areas_dict["rzp_with_basement"]
        rates: list[dict[str, Any]] = []
        total_cost = Decimal("0.00")
        for activity_code, basis_keys, rate_per_unit in spec["rate_rows"]:
            basis_qty = sum((areas_dict[k] for k in basis_keys), Decimal("0.00"))
            amount = basis_qty * rate_per_unit
            total_cost += amount
            rates.append(
                {
                    "activity_id": activity_id_by_code[activity_code],
                    "activity_code": activity_code,
                    "basis_area_keys": basis_keys,
                    "basis_quantity": money_str(basis_qty),
                    "unit": "m2",
                    "rate_per_unit": money_str(rate_per_unit),
                    "amount_total": money_str(amount),
                    "rate_per_m2_rzp": money_str(amount / rzp),
                    "rate_label": spec["rate_label"],
                }
            )
        references.append(
            {
                "id": deterministic_uuid(seed, "reference_project", spec["code"]),
                "code": spec["code"],
                "name_bg": spec["name_bg"],
                "name_en": spec["name_en"],
                "completion_year": spec["completion_year"],
                "city": spec["city"],
                "currency": spec["currency"],
                "rate_label": spec["rate_label"],
                "rzp_denominator_key": "rzp_with_basement",
                "rzp_area_m2": money_str(rzp),
                "area_entries": _area_entries(seed, spec["code"], areas_dict),
                "rates": rates,
                "expected_totals": {
                    "total_cost": money_str(total_cost),
                    "total_per_m2_rzp": money_str(total_cost / rzp),
                },
            }
        )
    return references


def _compute_budget_version(
    *,
    seed: int,
    project: dict[str, Any],
    activity_id_by_code: dict[str, str],
    version_code: str,
    version_number: int,
    version_type: str,
    status: str,
    approved_at: str | None,
    line_specs: list[dict[str, Any]],
    contingency_pct: Decimal,
    area_overrides: dict[str, Decimal] | None = None,
) -> dict[str, Any]:
    areas_live = {entry["key"]: Decimal(entry["area_m2"]) for entry in project["area_entries"]}
    if area_overrides:
        areas_live.update(area_overrides)
    rzp_key = project["rzp_denominator_key"]
    rzp_area = areas_live[rzp_key]

    lines: list[dict[str, Any]] = []
    activity_lines: dict[str, list[dict[str, Any]]] = {}
    base_total = Decimal("0")

    for idx, spec in enumerate(line_specs, start=1):
        act_code = spec["activity_code"]
        basis_kind = spec["basis_kind"]
        if basis_kind == "area_linked":
            basis_keys: list[str] = list(spec["basis_area_keys"])
            basis_qty = sum((areas_live[k] for k in basis_keys), Decimal("0"))
            unit = "m2"
            rate = Decimal(str(spec["rate"]))
            amount = basis_qty * rate
        elif basis_kind == "typed_quantity":
            basis_keys = []
            basis_qty = Decimal(str(spec["quantity"]))
            unit = spec["unit"]
            rate = Decimal(str(spec["rate"]))
            amount = basis_qty * rate
        else:
            raise ValueError(f"Unsupported basis_kind {basis_kind!r}")

        base_total += amount
        line_record: dict[str, Any] = {
            "id": deterministic_uuid(seed, "budget_line", project["code"], version_code, str(idx)),
            "line_number": idx,
            "activity_id": activity_id_by_code[act_code],
            "activity_code": act_code,
            "description_bg": spec["description_bg"],
            "description_en": spec["description_en"],
            "basis_kind": basis_kind,
            "basis_area_keys": basis_keys,
            "unit": unit,
            "basis_quantity": money_str(basis_qty),
            "snapshot_basis_quantity": money_str(basis_qty) if status == "approved" else None,
            "rate": money_str(rate),
            "expected_amount": money_str(amount),
            "expected_per_m2_rzp": money_str(amount / rzp_area),
        }
        if "source_rate" in spec:
            line_record["source_rate"] = money_str(spec["source_rate"])
        if "note_bg" in spec:
            line_record["note_bg"] = spec["note_bg"]
        lines.append(line_record)
        activity_lines.setdefault(act_code, []).append(line_record)

    contingency_amount = base_total * contingency_pct / Decimal("100")
    contingency_line = {
        "id": deterministic_uuid(seed, "budget_line", project["code"], version_code, "contingency"),
        "line_number": len(lines) + 1,
        "activity_id": activity_id_by_code["07"],
        "activity_code": "07",
        "description_bg": f"Непредвидени разходи ({money_str(contingency_pct)}%)",
        "description_en": f"Contingency ({money_str(contingency_pct)}%)",
        "basis_kind": "contingency_pct",
        "basis_area_keys": [],
        "unit": "%",
        "basis_quantity": money_str(base_total),
        "snapshot_basis_quantity": money_str(base_total) if status == "approved" else None,
        "rate": money_str(contingency_pct),
        "expected_amount": money_str(contingency_amount),
        "expected_per_m2_rzp": money_str(contingency_amount / rzp_area),
    }
    lines.append(contingency_line)
    activity_lines.setdefault("07", []).append(contingency_line)

    grand_total = base_total + contingency_amount

    # Per-activity summary (showing single_unit_rate only when every line shares one basis).
    expected_by_activity: dict[str, dict[str, Any]] = {}
    for act_code, act_rows in sorted(activity_lines.items()):
        act_sum = sum((Decimal(r["expected_amount"]) for r in act_rows), Decimal("0"))
        distinct_bases = {(r["basis_kind"], tuple(r["basis_area_keys"]), r["unit"]) for r in act_rows}
        single_rate: str | None = None
        if len(distinct_bases) == 1 and act_rows[0]["basis_kind"] == "area_linked":
            shared_qty = Decimal(act_rows[0]["basis_quantity"])
            if shared_qty > 0:
                single_rate = money_str(act_sum / shared_qty)
        expected_by_activity[act_code] = {
            "line_count": len(act_rows),
            "budget_total": money_str(act_sum),
            "per_m2_rzp": money_str(act_sum / rzp_area),
            "single_unit_rate": single_rate,
        }

    return {
        "id": deterministic_uuid(seed, "budget_version", project["code"], version_code),
        "project_id": project["id"],
        "project_code": project["code"],
        "version_code": version_code,
        "version_number": version_number,
        "version_type": version_type,
        "status": status,
        "approved_at": approved_at,
        "currency": project["currency"],
        "snapshot_rzp_area_m2": money_str(rzp_area) if status == "approved" else None,
        "live_rzp_area_m2": money_str(rzp_area),
        "contingency_pct": money_str(contingency_pct),
        "lines": lines,
        "expected_totals": {
            "base_lines_total": money_str(base_total),
            "contingency_amount": money_str(contingency_amount),
            "grand_total": money_str(grand_total),
            "per_m2_rzp": money_str(grand_total / rzp_area),
            "by_activity": expected_by_activity,
        },
    }


def build_budgets(
    seed: int,
    projects: list[dict[str, Any]],
    catalogue: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build two budget versions (approved + draft) with multi-line activities and area-linked bases."""
    anchor = anchor_date_for_seed(seed)
    activity_id_by_code = {a["code"]: a["id"] for a in catalogue}
    prj1 = next(p for p in projects if p["code"] == "PRJ-SYN-01")

    approved_lines = [
        {
            "activity_code": "01.1",
            "description_bg": "Архитектурен и конструктивен проект (РЗП)",
            "description_en": "Architectural and structural design (GBA)",
            "basis_kind": "area_linked",
            "basis_area_keys": ["rzp_with_basement"],
            "rate": Decimal("18.00"),
        },
        {
            "activity_code": "02.1",
            "description_bg": "Стоманобетонова конструкция на сутерен",
            "description_en": "Basement reinforced concrete structure",
            "basis_kind": "area_linked",
            "basis_area_keys": ["garage"],
            "rate": Decimal("290.00"),
        },
        {
            "activity_code": "02.1",
            "description_bg": "Шлицова стена и укрепване на изкоп",
            "description_en": "Diaphragm wall and excavation shoring",
            "basis_kind": "typed_quantity",
            "quantity": Decimal("1250.00"),
            "unit": "m2",
            "rate": Decimal("165.00"),
        },
        {
            "activity_code": "02.2",
            "description_bg": "Надземна монолитна конструкция",
            "description_en": "Above-ground monolithic structure",
            "basis_kind": "area_linked",
            "basis_area_keys": ["rzp_above_ground"],
            "rate": Decimal("245.00"),
        },
        {
            "activity_code": "02.3",
            "description_bg": "Покривна плоча и хидроизолация",
            "description_en": "Roof slab and waterproofing",
            "basis_kind": "area_linked",
            "basis_area_keys": ["roof"],
            "rate": Decimal("140.00"),
        },
        {
            "activity_code": "03.2",
            "description_bg": "ОВК — офисни етажи",
            "description_en": "HVAC — office floors",
            "basis_kind": "area_linked",
            "basis_area_keys": ["offices"],
            "rate": Decimal("60.00"),
        },
        {
            "activity_code": "03.2",
            "description_bg": "ОВК — вентилация подземен гараж",
            "description_en": "HVAC — underground garage ventilation",
            "basis_kind": "area_linked",
            "basis_area_keys": ["garage"],
            "rate": Decimal("40.00"),
        },
        {
            "activity_code": "03.2",
            "description_bg": "ОВК — партерни търговски и фоайе площи",
            "description_en": "HVAC — ground floor lobby and retail",
            "basis_kind": "area_linked",
            "basis_area_keys": ["ground_floor"],
            "rate": Decimal("55.00"),
        },
        {
            "activity_code": "04.1",
            "description_bg": "Вентилируема фасада (офиси + партер)",
            "description_en": "Ventilated facade (offices + ground floor)",
            "basis_kind": "area_linked",
            "basis_area_keys": ["offices", "ground_floor"],
            "rate": Decimal("115.00"),
        },
        {
            "activity_code": "04.1",
            "description_bg": "Бордове и обшивки по покривна тераса",
            "description_en": "Roof parapet and terrace cladding",
            "basis_kind": "area_linked",
            "basis_area_keys": ["roof"],
            "rate": Decimal("48.00"),
        },
        {
            "activity_code": "03.4",
            "description_bg": "Пътнически асансьори — доставка и монтаж",
            "description_en": "Passenger elevators — supply and installation",
            "basis_kind": "typed_quantity",
            "quantity": Decimal("4.00"),
            "unit": "pcs",
            "rate": Decimal("52000.00"),
        },
        {
            "activity_code": "06.2",
            "description_bg": "Озеленяване и автоматична поливна система",
            "description_en": "Landscaping and automatic irrigation",
            "basis_kind": "area_linked",
            "basis_area_keys": ["landscaping"],
            "rate": Decimal("50.00"),
        },
    ]

    # Working-design draft revises selected rates and carries a note on rate overrides.
    draft_lines = [dict(row) for row in approved_lines]
    draft_lines[5] = {
        **draft_lines[5],
        "source_rate": Decimal("60.00"),
        "rate": Decimal("64.50"),
        "note_bg": "Актуализация по работен проект за по-висок клас рекуперация.",
    }
    draft_lines[8] = {
        **draft_lines[8],
        "source_rate": Decimal("115.00"),
        "rate": Decimal("121.00"),
        "note_bg": "Промяна на фасадни панели към негорим клас A2-s1,d0.",
    }
    draft_lines.append(
        {
            "activity_code": "05.1",
            "description_bg": "Мазилки и замазки — офисни площи",
            "description_en": "Plastering and screeds — office floors",
            "basis_kind": "area_linked",
            "basis_area_keys": ["offices"],
            "rate": Decimal("44.00"),
        }
    )

    approved_version = _compute_budget_version(
        seed=seed,
        project=prj1,
        activity_id_by_code=activity_id_by_code,
        version_code="BUD-V1-APPROVED",
        version_number=1,
        version_type="preliminary",
        status="approved",
        approved_at=f"{date(anchor.year, 1, 20).isoformat()}T10:00:00Z",
        line_specs=approved_lines,
        contingency_pct=q2(Decimal("7.00")),
    )
    draft_version = _compute_budget_version(
        seed=seed,
        project=prj1,
        activity_id_by_code=activity_id_by_code,
        version_code="BUD-V2-DRAFT",
        version_number=2,
        version_type="working_design",
        status="draft",
        approved_at=None,
        line_specs=draft_lines,
        contingency_pct=q2(Decimal("5.00")),
    )
    return [approved_version, draft_version]

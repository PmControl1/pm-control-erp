"""Invented hierarchical activity catalogue for PM Control synthetic fixtures (R1).

All codes, names, and defaults are invented from scratch for testing and never
mirror any real firm's catalogue.
"""

from __future__ import annotations

from typing import Any

from tests.fixtures.pm_synthetic.rng import deterministic_uuid

# (code, parent_code, name_bg, name_en, default_basis_kind, default_unit)
_CATALOGUE_SPEC: tuple[tuple[str, str | None, str, str, str, str], ...] = (
    ("01", None, "Проектиране и съгласуване", "Design and permitting", "area", "m2"),
    ("01.1", "01", "Архитектурен и конструктивен проект", "Architectural and structural design", "area", "m2"),
    ("01.2", "01", "Инженерни части и съгласуване", "MEP design and approvals", "area", "m2"),
    ("02", None, "Конструкция", "Structure", "area", "m2"),
    ("02.1", "02", "Подземна част", "Substructure and shoring", "area", "m2"),
    ("02.2", "02", "Надземна конструкция", "Superstructure", "area", "m2"),
    ("02.3", "02", "Покривна конструкция и хидроизолация", "Roof structure and waterproofing", "area", "m2"),
    ("03", None, "Инсталации", "MEP systems", "area", "m2"),
    ("03.1", "03", "Електроинсталации", "Electrical installations", "area", "m2"),
    ("03.2", "03", "ОВК", "HVAC systems", "area", "m2"),
    ("03.3", "03", "ВиК и пожарогасене", "Plumbing and fire protection", "area", "m2"),
    ("03.4", "03", "Асансьорни уредби", "Elevator installations", "quantity", "pcs"),
    ("04", None, "Фасада и дограма", "Facade and glazing", "area", "m2"),
    ("04.1", "04", "Вентилируема фасада и топлоизолация", "Ventilated facade and insulation", "area", "m2"),
    ("04.2", "04", "Външна дограма и остъкляване", "Exterior windows and glazing", "area", "m2"),
    ("05", None, "Довършителни работи", "Interior finishes", "area", "m2"),
    ("05.1", "05", "Мазилки, замазки и сух монтаж", "Plastering, screeds and drywall", "area", "m2"),
    ("05.2", "05", "Настилки, облицовки и вътрешни врати", "Flooring, tiling and interior doors", "area", "m2"),
    ("06", None, "Вертикална планировка и благоустрояване", "Site works and landscaping", "area", "m2"),
    ("06.1", "06", "Външни връзки и настилки", "External utilities and paving", "quantity", "ls"),
    ("06.2", "06", "Озеленяване и поливна система", "Landscaping and irrigation", "area", "m2"),
    ("07", None, "Непредвидени разходи", "Contingency", "contingency_pct", "%"),
)


def build_activity_catalogue(seed: int) -> list[dict[str, Any]]:
    """Build the deterministic synthetic activity catalogue for ``seed``."""
    parent_codes = {parent for _, parent, *_ in _CATALOGUE_SPEC if parent is not None}
    id_by_code = {code: deterministic_uuid(seed, "activity", code) for code, *_ in _CATALOGUE_SPEC}

    nodes: list[dict[str, Any]] = []
    for sort_order, (code, parent_code, name_bg, name_en, basis_kind, unit) in enumerate(_CATALOGUE_SPEC, start=1):
        nodes.append(
            {
                "id": id_by_code[code],
                "code": code,
                "parent_code": parent_code,
                "parent_id": id_by_code[parent_code] if parent_code is not None else None,
                "name_bg": name_bg,
                "name_en": name_en,
                "default_basis_kind": basis_kind,
                "default_unit": unit,
                "is_leaf": code not in parent_codes,
                "sort_order": sort_order,
            }
        )
    return nodes

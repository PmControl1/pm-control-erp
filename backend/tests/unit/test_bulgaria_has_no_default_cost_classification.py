"""Bulgarian projects use no cost classification by default (AUD-055, option b).

A Bulgarian КСС is grouped by kind of work (подготвителни, земни, кофражни ...
инсталации), and those groups are its structure: there is no national
cost-group code to file the lines under. Bulgaria read the German DIN 276
until 2026-12, which made the country nudge ask every Bulgarian bill for DIN 276
cost groups and seeded the Sofia demo with a DIN 276 code on all 69 lines.

Now Bulgaria's row in the registry is empty on purpose, the resolver reports
that as its own answer ("none") rather than a miss, the nudge stays silent,
the Sofia demo carries no classification, and its tender packages read each
line's trade from its КСС group instead of from a DIN 276 code. A project can
still name a standard explicitly.
"""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path

import pytest

from app.core import classification_registry as registry
from app.core.validation.engine import ValidationContext
from app.core.validation.rules import ClassificationCountryMismatchRule

BACKEND = Path(__file__).resolve().parents[2]


def _sofia():
    path = BACKEND / "app/core/demo_packs/residential-sofia.py"
    spec = importlib.util.spec_from_file_location("residential_sofia_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.TEMPLATE


# ── The registry ─────────────────────────────────────────────────────────────


def test_bulgaria_has_a_row_that_names_no_standard() -> None:
    assert "BG" in registry.COUNTRY_TO_STANDARD
    assert registry.standard_for_country("BG") == ""
    assert registry.standard_for_country("bg") == ""


def test_the_empty_row_is_not_offered_as_a_standard() -> None:
    assert "" not in registry.KNOWN_CLASSIFICATION_STANDARDS
    assert "din276" in registry.KNOWN_CLASSIFICATION_STANDARDS


@pytest.mark.parametrize("region", ["BG", "Bulgaria", "bg"])
def test_a_bulgarian_region_resolves_to_no_standard_without_a_warning(region: str, caplog) -> None:
    with caplog.at_level(logging.WARNING, logger=registry.logger.name):
        resolution = registry.resolve_standard(None, region)
    assert resolution.source == "none"
    assert resolution.country == "BG"
    assert resolution.matched
    assert not [r for r in caplog.records if "defaulted" in r.getMessage()]


def test_a_bulgarian_project_can_still_choose_a_standard() -> None:
    resolution = registry.resolve_standard("nrm", "BG")
    assert (resolution.standard, resolution.source) == ("nrm", "explicit")


def test_other_countries_are_unchanged() -> None:
    assert registry.resolve_standard(None, "DE").standard == "din276"
    assert registry.resolve_standard(None, "RO").source == "region"
    assert registry.resolve_standard(None, "Atlantis").source == "default"


def test_the_country_coverage_report_counts_bulgaria_as_covered() -> None:
    from app.core.country_coverage import country_coverage

    report = country_coverage("BG")
    dimension = next(d for d in report.dimensions if d.dimension == "cost_classification.match_standard")
    assert dimension.verdict == "covered"


# ── The country nudge ────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_bulgarian_bill_is_never_asked_for_din_276_codes() -> None:
    context = ValidationContext(
        data={"positions": [{"id": "p1", "ordinal": "2.01", "classification": {"masterformat": "31 23 16"}}]},
        metadata={"locale": "bg", "country_code": "BG"},
    )
    assert await ClassificationCountryMismatchRule().validate(context) == []


# ── The Sofia demo ───────────────────────────────────────────────────────────


def test_the_sofia_demo_names_no_classification_and_runs_the_bulgarian_rules() -> None:
    template = _sofia()
    assert template.classification_standard == ""
    assert "din276" not in template.validation_rule_sets
    assert "bulgaria" in template.validation_rule_sets
    assert template.boq_metadata["standard"] == "КСС"


def test_no_sofia_group_or_line_carries_a_din_276_code() -> None:
    template = _sofia()
    coded = [sec[0] for sec in template.sections if sec[2]]
    coded += [line[0] for sec in template.sections for line in sec[3] if line[5]]
    assert coded == []


def test_the_sofia_tender_packages_still_read_each_lines_trade() -> None:
    """Without codes a line's trade comes from its КСС group, not from a DIN 276 code."""
    from app.core import demo_projects
    from app.core.demo_tender_scopes import position_trade

    template = _sofia()
    titles = demo_projects._section_titles(template.sections)
    trades = []
    for section in template.sections:
        for ordinal, description, *_rest in section[3]:
            text = f"{description} {demo_projects._section_title_for(str(ordinal), titles)}"
            trades.append(position_trade({}, None, text))
    # With DIN 276 codes 6 of 69 lines fell to "prelims"; the groups place all but 4.
    assert trades.count("prelims") <= 4
    assert len(set(trades)) >= 10


def test_validate_adds_no_classification_rules_to_a_bulgarian_project() -> None:
    """What the Validate button runs for a Bulgarian project that names no standard."""
    from app.modules.boq.router import _build_rule_sets

    rule_sets = _build_rule_sets(
        project_rule_sets=["bulgaria", "boq_quality"],
        classification_standard="",
        region="BG",
        country_code="BG",
    )
    assert "din276" not in rule_sets
    assert {"bulgaria", "boq_quality"} <= set(rule_sets)

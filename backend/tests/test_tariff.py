
from datetime import date

import pytest

from app.bills.tariff import (
    _calculate_telescopic_charge,
    estimate_domestic_bill,
)


OLD_BASE_SLABS = [
    (400, 4.95),
    (500, 6.65),
    (600, 8.80),
    (800, 9.95),
    (1000, 11.05),
    (float("inf"), 12.15),
]

OLD_CONSUMER_SLABS = [
    (400, 4.70),
    (500, 6.30),
    (600, 8.40),
    (800, 9.45),
    (1000, 10.50),
    (float("inf"), 11.55),
]


def test_september_invoice_energy_charges_reconcile():
    """Validate the historical 713-unit invoice calculation."""

    result = estimate_domestic_bill(
        units_kwh=713,
        period_start=date(2026, 7, 17),
        period_end=date(2026, 9, 14),
        tariff_category="LA1A",
        bill_issued_date=date(2026, 9, 18),
    )

    assert result["period_days"] == 60
    assert result["tariff_schedule"] == "FY2025-26"
    assert result["free_units"] == 100

    assert result["commission_energy_charges_inr"] == 4649.35
    assert result["estimated_consumer_energy_charges_inr"] == 3947.85
    assert result["government_subsidy_inr"] == 701.50

    assert result["confidence"] == "standard"


def test_revised_tariff_schedule_after_december_order():
    """Validate revised commission rates for a post-order bill."""

    result = estimate_domestic_bill(
        units_kwh=713,
        period_start=date(2026, 7, 1),
        period_end=date(2026, 8, 29),
        tariff_category="LT-IA",
        bill_issued_date=date(2026, 12, 7),
    )

    assert result["period_days"] == 60
    assert result["tariff_schedule"] == "FY2026-27"

    assert result["commission_energy_charges_inr"] == 4803.90
    assert result["estimated_consumer_energy_charges_inr"] == 3947.85
    assert result["government_subsidy_inr"] == 856.05


@pytest.mark.parametrize(
    ("units", "expected"),
    [
        (0, 0.00),
        (100, 495.00),
        (400, 1980.00),
        (500, 2645.00),
        (600, 3525.00),
        (800, 5515.00),
        (1000, 7725.00),
        (1100, 8940.00),
    ],
)
def test_commission_telescopic_slab_boundaries(units, expected):
    actual = _calculate_telescopic_charge(
        units,
        OLD_BASE_SLABS,
    )

    assert actual == pytest.approx(expected, abs=0.01)


@pytest.mark.parametrize(
    ("units", "expected"),
    [
        (0, 0.00),
        (100, 470.00),
        (300, 1410.00),
        (400, 2040.00),
        (500, 2880.00),
        (600, 3825.00),
        (700, 4770.00),
    ],
)
def test_consumer_slabs_with_100_free_units(units, expected):
    actual = _calculate_telescopic_charge(
        units,
        OLD_CONSUMER_SLABS,
        free_units=100,
    )

    assert actual == pytest.approx(expected, abs=0.01)


def test_200_free_units_for_eligible_consumption():
    result = estimate_domestic_bill(
        units_kwh=450,
        period_start=date(2026, 5, 10),
        period_end=date(2026, 7, 8),
        tariff_category="LA1A",
    )

    assert result["free_units"] == 200
    assert result["chargeable_units"] == 250


def test_100_free_units_when_consumption_exceeds_500():
    result = estimate_domestic_bill(
        units_kwh=501,
        period_start=date(2026, 5, 10),
        period_end=date(2026, 7, 8),
        tariff_category="LA1A",
    )

    assert result["free_units"] == 100
    assert result["chargeable_units"] == 401


def test_zero_consumption_has_zero_energy_charges():
    result = estimate_domestic_bill(
        units_kwh=0,
        period_start=date(2026, 7, 1),
        period_end=date(2026, 8, 29),
    )

    assert result["commission_energy_charges_inr"] == 0
    assert result["estimated_consumer_energy_charges_inr"] == 0
    assert result["government_subsidy_inr"] == 0


def test_non_standard_billing_period_has_low_confidence():
    result = estimate_domestic_bill(
        units_kwh=713,
        period_start=date(2026, 7, 17),
        period_end=date(2026, 9, 18),
    )

    assert result["period_days"] == 64
    assert result["confidence"] == "low"
    assert any(
        "not exactly 60 days" in note
        for note in result["notes"]
    )


@pytest.mark.parametrize(
    ("units", "start", "end", "category"),
    [
        (-1, date(2026, 7, 1), date(2026, 8, 29), "LA1A"),
        (100, date(2026, 8, 29), date(2026, 7, 1), "LA1A"),
        (100, date(2026, 7, 1), date(2026, 8, 29), "COMMERCIAL"),
        (100, date(2026, 7, 1), date(2026, 7, 3), "LA1A"),
    ],
)
def test_invalid_inputs_are_rejected(units, start, end, category):
    with pytest.raises(ValueError):
        estimate_domestic_bill(
            units_kwh=units,
            period_start=start,
            period_end=end,
            tariff_category=category,
        )


def test_issue_date_before_tariff_order_uses_old_schedule():
    result = estimate_domestic_bill(
        units_kwh=713,
        period_start=date(2026, 7, 1),
        period_end=date(2026, 8, 29),
        bill_issued_date=date(2026, 9, 18),
    )

    assert result["tariff_schedule"] == "FY2025-26"
    assert result["commission_energy_charges_inr"] == 4649.35


def test_issue_date_after_tariff_order_uses_revised_schedule():
    result = estimate_domestic_bill(
        units_kwh=713,
        period_start=date(2026, 7, 1),
        period_end=date(2026, 8, 29),
        bill_issued_date=date(2026, 12, 8),
    )

    assert result["tariff_schedule"] == "FY2026-27"
    assert result["commission_energy_charges_inr"] == 4803.90


def test_invalid_bill_issue_date_is_rejected():
    with pytest.raises(ValueError):
        estimate_domestic_bill(
            units_kwh=713,
            period_start=date(2026, 7, 1),
            period_end=date(2026, 8, 29),
            bill_issued_date="2026-12-08",
        )

from datetime import date, timedelta

import pytest

from app.ml.bill_trend import BillReading, forecast_billing_cycles


@pytest.fixture
def sample_readings():
    """Three consecutive 60-day billing records."""

    return [
        BillReading(
            period_end=date(2026, 8, 16),
            period_days=60,
            units_kwh=620,
            amount_inr=3200,
        ),
        BillReading(
            period_end=date(2026, 10, 15),
            period_days=60,
            units_kwh=650,
            amount_inr=3400,
        ),
        BillReading(
            period_end=date(2026, 12, 14),
            period_days=60,
            units_kwh=680,
            amount_inr=3600,
        ),
    ]


def test_forecast_returns_exactly_three_billing_cycles(sample_readings):
    forecasts = forecast_billing_cycles(
        sample_readings,
        tariff_category="LA1A",
        horizon_cycles=3,
    )

    assert len(forecasts) == 3

    assert [cycle["cycle_number"] for cycle in forecasts] == [1, 2, 3]


def test_forecast_cycles_are_contiguous_and_non_overlapping(sample_readings):
    forecasts = forecast_billing_cycles(
        sample_readings,
        tariff_category="LA1A",
        horizon_cycles=3,
    )

    expected_start = sample_readings[-1].period_end + timedelta(days=1)

    for cycle in forecasts:
        assert cycle["period_start"] == expected_start

        assert cycle["period_end"] >= cycle["period_start"]

        actual_days = (
            cycle["period_end"] - cycle["period_start"]
        ).days + 1

        assert cycle["period_days"] == actual_days

        expected_start = cycle["period_end"] + timedelta(days=1)


def test_forecast_contains_valid_consumption_and_uncertainty_ranges(
    sample_readings,
):
    forecasts = forecast_billing_cycles(
        sample_readings,
        tariff_category="LA1A",
        horizon_cycles=3,
    )

    for cycle in forecasts:
        assert cycle["consumption_kwh"] >= 0

        assert cycle["lower_kwh"] >= 0

        assert cycle["lower_kwh"] <= cycle["consumption_kwh"]

        assert cycle["consumption_kwh"] <= cycle["upper_kwh"]

        assert cycle["confidence"] in {"high", "medium", "low"}

        assert isinstance(cycle["notes"], list)


def test_supported_tariff_produces_energy_estimates(sample_readings):
    forecasts = forecast_billing_cycles(
        sample_readings,
        tariff_category="LA1A",
        horizon_cycles=3,
    )

    for cycle in forecasts:
        assert cycle["tariff_category"] == "LA1A"

        assert cycle["tariff_schedule"] is not None

        assert cycle["free_units"] is not None

        assert cycle["chargeable_units"] is not None

        assert cycle["commission_energy_charges_inr"] is not None

        assert cycle["government_subsidy_inr"] is not None

        assert cycle["estimated_consumer_energy_charges_inr"] is not None


def test_missing_tariff_category_does_not_assume_tariff_estimates(
    sample_readings,
):
    forecasts = forecast_billing_cycles(
        sample_readings,
        tariff_category=None,
        horizon_cycles=3,
    )

    assert len(forecasts) == 3

    for cycle in forecasts:
        assert cycle["tariff_category"] is None

        assert cycle["commission_energy_charges_inr"] is None

        assert cycle["government_subsidy_inr"] is None

        assert cycle["estimated_consumer_energy_charges_inr"] is None


def test_forecast_does_not_invent_other_charges_or_total_payable(
    sample_readings,
):
    forecasts = forecast_billing_cycles(
        sample_readings,
        tariff_category="LA1A",
        horizon_cycles=3,
    )

    for cycle in forecasts:
        assert cycle["estimated_other_charges_inr"] is None

        assert cycle["estimated_total_payable_inr"] is None


def test_forecast_rejects_empty_readings():
    with pytest.raises(ValueError):
        forecast_billing_cycles(
            [],
            tariff_category="LA1A",
            horizon_cycles=3,
        )

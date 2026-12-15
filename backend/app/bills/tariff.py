
"""Tamil Nadu domestic electricity tariff estimator.

Supports TNPDCL / TANGEDCO LT-IA domestic connections.

Important:
- Standard domestic slabs use bi-monthly thresholds.
- Slab thresholds are not prorated for non-standard periods.
- Free-unit policy effective from 10 May 2026 is applied.
- The revised commission tariff order was issued on 7 December 2026
  and is effective retrospectively from 1 July 2026.
- Historical invoice estimates should use the tariff schedule
  applicable when the invoice was issued.

This estimates energy charges only. It is not an official bill.
"""

from datetime import date


SUPPORTED_TARIFFS = {"LA1A", "LT-IA", "LT IA"}

FREE_UNIT_POLICY_DATE = date(2026, 5, 10)
TARIFF_2026_EFFECTIVE_DATE = date(2026, 7, 1)
TARIFF_2026_ORDER_DATE = date(2026, 12, 7)


RATES_FY_2025_26 = {
    "base": [
        (400, 4.95),
        (500, 6.65),
        (600, 8.80),
        (800, 9.95),
        (1000, 11.05),
        (float("inf"), 12.15),
    ],
    "consumer": [
        (400, 4.70),
        (500, 6.30),
        (600, 8.40),
        (800, 9.45),
        (1000, 10.50),
        (float("inf"), 11.55),
    ],
}

RATES_FY_2026_27 = {
    "base": [
        (400, 5.10),
        (500, 6.90),
        (600, 9.10),
        (800, 10.30),
        (1000, 11.45),
        (float("inf"), 12.60),
    ],
    "consumer": [
        (400, 4.70),
        (500, 6.30),
        (600, 8.40),
        (800, 9.45),
        (1000, 10.50),
        (float("inf"), 11.55),
    ],
}


def _get_tariff_schedule(
    period_start: date,
    period_end: date,
    bill_issued_date: date | None = None,
) -> tuple[dict, str, list[str]]:
    """Select the tariff schedule using the invoice issue date.

    If issue date is omitted, period_end is used as a fallback.
    This preserves compatibility with existing callers.
    """

    notes = []

    effective_issue_date = bill_issued_date or period_end

    if effective_issue_date < TARIFF_2026_ORDER_DATE:
        notes.append(
            "Uses the pre-December 2026 commission tariff schedule "
            "because the invoice issue date precedes the revised "
            "tariff order."
        )
        return RATES_FY_2025_26, "FY2025-26", notes

    if period_start >= TARIFF_2026_EFFECTIVE_DATE:
        notes.append(
            "Uses the revised commission tariff schedule issued "
            "on 7 December 2026, effective retrospectively "
            "from 1 July 2026."
        )
        return RATES_FY_2026_27, "FY2026-27", notes

    notes.append(
        "The billing period begins before the revised tariff "
        "effective date. A single-schedule estimate may not "
        "represent the entire period accurately."
    )
    return RATES_FY_2026_27, "FY2026-27", notes


def _get_free_units(
    units: float,
    period_start: date,
    period_days: int,
) -> int:
    """Determine the domestic free-unit allowance."""

    if period_start < FREE_UNIT_POLICY_DATE:
        return 100

    if units <= 500:
        return 200

    return 100


def _calculate_telescopic_charge(
    units: float,
    slabs: list[tuple[float, float]],
    free_units: float = 0.0,
) -> float:
    """Calculate telescopic slab charges.

    free_units shifts the slab boundaries for consumer charges.
    Commission charges use free_units=0.
    """

    if units <= 0:
        return 0.0

    total = 0.0
    previous_boundary = 0.0
    remaining_units = float(units)

    for upper_boundary, rate in slabs:
        if upper_boundary == float("inf"):
            shifted_boundary = float("inf")
        else:
            shifted_boundary = max(
                upper_boundary - free_units,
                0.0,
            )

        slab_width = max(
            shifted_boundary - previous_boundary,
            0.0,
        )

        slab_units = min(
            remaining_units,
            slab_width,
        )

        if slab_units > 0:
            total += slab_units * rate
            remaining_units -= slab_units

        if remaining_units <= 0:
            break

        previous_boundary = shifted_boundary

    return round(total, 2)


def estimate_domestic_bill(
    units_kwh: float,
    period_start: date,
    period_end: date,
    tariff_category: str = "LA1A",
    bill_issued_date: date | None = None,
) -> dict:
    """Estimate domestic energy charges and government subsidy.

    bill_issued_date:
        Actual invoice issue date. When omitted, period_end is
        used as a compatibility fallback.

    The result excludes fixed charges, arrears, taxes, deposits,
    meter charges and other invoice adjustments.
    """

    if units_kwh < 0:
        raise ValueError("Consumption cannot be negative.")

    if period_end < period_start:
        raise ValueError(
            "Billing period end must follow start date."
        )

    if bill_issued_date is not None and not isinstance(
        bill_issued_date,
        date,
    ):
        raise ValueError(
            "bill_issued_date must be a datetime.date value."
        )

    category = tariff_category.strip().upper()

    if category not in SUPPORTED_TARIFFS:
        raise ValueError(
            f"Unsupported tariff category: {tariff_category}. "
            "Currently only domestic LT-IA is supported."
        )

    period_days = (period_end - period_start).days + 1

    if not 7 <= period_days <= 92:
        raise ValueError(
            "Billing period must be between 7 and 92 days."
        )

    schedule, schedule_name, notes = _get_tariff_schedule(
        period_start,
        period_end,
        bill_issued_date,
    )

    free_units = _get_free_units(
        units_kwh,
        period_start,
        period_days,
    )

    chargeable_units = max(
        units_kwh - free_units,
        0.0,
    )

    commission_charges = _calculate_telescopic_charge(
        units_kwh,
        schedule["base"],
    )

    consumer_charges = _calculate_telescopic_charge(
        chargeable_units,
        schedule["consumer"],
        free_units=free_units,
    )

    subsidy = max(
        commission_charges - consumer_charges,
        0.0,
    )

    confidence = "standard"

    if period_days != 60:
        confidence = "low"
        notes.append(
            "Billing period is not exactly 60 days. Standard "
            "bi-monthly slab thresholds and free-unit allowances "
            "were retained without prorating. Actual utility "
            "billing treatment may differ."
        )

    if period_start < FREE_UNIT_POLICY_DATE <= period_end:
        confidence = "low"
        notes.append(
            "Billing period crosses the 10 May 2026 free-unit "
            "policy change. Consumption cannot be accurately "
            "separated under each policy."
        )

    if period_start < TARIFF_2026_EFFECTIVE_DATE <= period_end:
        confidence = "low"
        notes.append(
            "Billing period crosses the 1 July 2026 tariff "
            "revision boundary."
        )

    if (
        bill_issued_date is not None
        and bill_issued_date >= TARIFF_2026_ORDER_DATE
        and period_start < TARIFF_2026_EFFECTIVE_DATE
    ):
        confidence = "low"

    if (
        bill_issued_date is not None
        and bill_issued_date < TARIFF_2026_ORDER_DATE
        and period_start >= TARIFF_2026_EFFECTIVE_DATE
    ):
        notes.append(
            "This is a historical invoice issued before the "
            "December tariff order. The earlier schedule is "
            "used to represent the original billed amount."
        )

    if units_kwh > 500 and period_start >= FREE_UNIT_POLICY_DATE:
        notes.append(
            "Consumption exceeds 500 units. The existing "
            "100-unit free allowance is applied."
        )

    return {
        "tariff_category": category,
        "tariff_schedule": schedule_name,
        "period_days": period_days,
        "consumption_kwh": round(units_kwh, 2),
        "free_units": free_units,
        "chargeable_units": round(chargeable_units, 2),
        "commission_energy_charges_inr": round(
            commission_charges,
            2,
        ),
        "government_subsidy_inr": round(
            subsidy,
            2,
        ),
        "estimated_consumer_energy_charges_inr": round(
            consumer_charges,
            2,
        ),
        "confidence": confidence,
        "notes": notes,
    }

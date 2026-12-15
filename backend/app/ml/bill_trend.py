
"""Bill-history trend analysis and forecasting.

Provides:
- Normalised monthly consumption history.
- Model-selected monthly forecasts.
- Anomaly detection and trend analysis.
- Three upcoming billing-cycle forecasts using actual calendar dates.
- Optional TN domestic tariff and subsidy estimates.

The monthly forecast remains available for existing frontend charts.
The billing-cycle forecast is an additional output for Bill Insights.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from app.core.config import estimate_cost, settings
from app.bills.tariff import SUPPORTED_TARIFFS, estimate_domestic_bill


DAYS_PER_MONTH = 30.4

# Relative monthly consumption index for a Tamil Nadu home (mean = 1.0).
# Cooling-driven: peaks in Apr-Jun and dips in Nov-Jan.
TN_SEASONAL_INDEX = {
    1: 0.86,
    2: 0.90,
    3: 1.02,
    4: 1.17,
    5: 1.25,
    6: 1.12,
    7: 1.02,
    8: 0.99,
    9: 0.98,
    10: 0.94,
    11: 0.88,
    12: 0.87,
}

_mean_idx = float(np.mean(list(TN_SEASONAL_INDEX.values())))
TN_SEASONAL_INDEX = {
    k: v / _mean_idx
    for k, v in TN_SEASONAL_INDEX.items()
}


# ------------------------------------------------------------------
# Data models


@dataclass
class BillReading:
    period_end: date
    period_days: int
    units_kwh: float
    amount_inr: float | None = None


@dataclass
class MonthPoint:
    label: str
    month: int
    year: int
    kwh: float
    daily_kwh: float
    amount_inr: float | None = None
    estimated_cost: float = 0.0
    is_anomaly: bool = False
    anomaly_score: float = 0.0


@dataclass
class ForecastPoint:
    label: str
    month: int
    year: int
    kwh: float
    lower: float
    upper: float
    estimated_cost: float


@dataclass
class TrendAnalysis:
    history: list[MonthPoint]
    forecast: list[ForecastPoint]
    model_used: str
    model_scores: dict[str, float]
    trend_pct_per_month: float
    trend_direction: str
    avg_monthly_kwh: float
    avg_monthly_cost: float
    baseload_kwh_per_day: float
    peak_month: str
    low_month: str
    billing_cycle_days: int
    tariff_check: str | None = None
    notes: list[str] = field(default_factory=list)


# ------------------------------------------------------------------
# Calendar helpers


def _month_add(
    year: int,
    month: int,
    k: int,
) -> tuple[int, int]:
    idx = year * 12 + (month - 1) + k
    return idx // 12, idx % 12 + 1


def _period_mid(r: BillReading) -> date:
    return r.period_end - timedelta(days=r.period_days // 2)


def _month_days(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


# ------------------------------------------------------------------
# History normalisation


def normalise_to_months(
    readings: list[BillReading],
) -> list[MonthPoint]:
    """Spread each bill uniformly across its calendar days and
    aggregate daily consumption into calendar-month equivalents."""

    per_month: dict[tuple[int, int], list[float]] = {}
    amounts: dict[tuple[int, int], float] = {}

    for r in sorted(readings, key=lambda x: x.period_end):
        daily = r.units_kwh / max(r.period_days, 1)
        start = r.period_end - timedelta(days=r.period_days - 1)

        for i in range(r.period_days):
            d = start + timedelta(days=i)
            per_month.setdefault(
                (d.year, d.month),
                [],
            ).append(daily)

        if r.amount_inr is not None:
            mid = _period_mid(r)
            key = (mid.year, mid.month)
            amounts[key] = amounts.get(key, 0.0) + r.amount_inr

    points = []

    for (year, month), dailies in sorted(per_month.items()):
        # Avoid extrapolating a calendar month from fewer than
        # ten covered days.
        if len(dailies) < 10:
            continue

        daily = float(np.mean(dailies))
        kwh = daily * DAYS_PER_MONTH

        points.append(
            MonthPoint(
                label=f"{year}-{month:02d}",
                month=month,
                year=year,
                kwh=round(kwh, 1),
                daily_kwh=round(daily, 2),
                amount_inr=amounts.get((year, month)),
                estimated_cost=estimate_cost(kwh, 30),
            )
        )

    return points


# ------------------------------------------------------------------
# Monthly forecasters


def _deseason(
    values: np.ndarray,
    months: list[int],
) -> np.ndarray:
    return values / np.array(
        [TN_SEASONAL_INDEX[m] for m in months]
    )


def _fc_naive(
    y: np.ndarray,
    months: list[int],
    future_months: list[int],
) -> np.ndarray:
    return np.full(len(future_months), y[-1])


def _fc_seasonal_naive(
    y: np.ndarray,
    months: list[int],
    future_months: list[int],
) -> np.ndarray:
    level = _deseason(y, months)[-3:].mean()

    return np.array(
        [
            level * TN_SEASONAL_INDEX[m]
            for m in future_months
        ]
    )


def _holt_fit(
    z: np.ndarray,
    alpha: float,
    beta: float,
) -> tuple[float, float, float]:
    level = z[0]
    trend = z[1] - z[0] if len(z) > 1 else 0.0
    sse = 0.0

    for t in range(1, len(z)):
        pred = level + trend
        sse += (z[t] - pred) ** 2

        new_level = (
            alpha * z[t]
            + (1 - alpha) * (level + trend)
        )

        trend = (
            beta * (new_level - level)
            + (1 - beta) * trend
        )

        level = new_level

    return level, trend, sse


def _fc_holt(
    y: np.ndarray,
    months: list[int],
    future_months: list[int],
) -> np.ndarray:
    z = _deseason(y, months)
    best = None

    for alpha in (0.2, 0.4, 0.6, 0.8):
        for beta in (0.05, 0.15, 0.3):
            level, trend, sse = _holt_fit(
                z,
                alpha,
                beta,
            )

            if best is None or sse < best[2]:
                best = (level, trend, sse)

    level, trend, _ = best

    # Damp the trend to avoid unrealistic long-range growth.
    phi = 0.8
    out = []
    damp = 0.0

    for h, month in enumerate(future_months, start=1):
        damp += phi ** h

        out.append(
            max(level + damp * trend, 0.0)
            * TN_SEASONAL_INDEX[month]
        )

    return np.array(out)


def _ridge_features(
    t: np.ndarray,
    months: list[int],
) -> np.ndarray:
    ang = (
        2
        * np.pi
        * (np.array(months) - 1)
        / 12
    )

    return np.column_stack(
        [
            np.ones_like(t, dtype=float),
            t,
            np.sin(ang),
            np.cos(ang),
        ]
    )


def _fc_ridge(
    y: np.ndarray,
    months: list[int],
    future_months: list[int],
    lam: float = 1.0,
) -> np.ndarray:
    t = np.arange(len(y), dtype=float)
    X = _ridge_features(t, months)

    scale = y.mean() or 1.0

    reg = lam * np.eye(X.shape[1])
    reg[0, 0] = 0.0

    w = np.linalg.solve(
        X.T @ X + reg,
        X.T @ (y / scale),
    )

    tf = np.arange(
        len(y),
        len(y) + len(future_months),
        dtype=float,
    )

    return np.maximum(
        _ridge_features(tf, future_months) @ w * scale,
        0.0,
    )


FORECASTERS = {
    "naive": (_fc_naive, 1),
    "seasonal_naive": (_fc_seasonal_naive, 1),
    "holt": (_fc_holt, 3),
    "ridge": (_fc_ridge, 6),
}


def _backtest(
    y: np.ndarray,
    months: list[int],
) -> dict[str, float]:
    """Rolling-origin one-step-ahead MAE for eligible candidates."""

    scores: dict[str, float] = {}

    for name, (fn, min_n) in FORECASTERS.items():
        errors = []

        for cut in range(max(min_n, 2), len(y)):
            pred = fn(
                y[:cut],
                months[:cut],
                [months[cut]],
            )[0]

            errors.append(abs(pred - y[cut]))

        if errors:
            scores[name] = round(
                float(np.mean(errors)),
                2,
            )

    return scores


def _robust_anomalies(
    y: np.ndarray,
    months: list[int],
) -> np.ndarray:
    z = _deseason(y, months)

    if len(z) < 4:
        return np.zeros(len(z))

    med = np.median(z)
    mad = (
        np.median(np.abs(z - med))
        or (np.std(z) or 1.0) / 1.4826
    )

    return 0.6745 * (z - med) / mad


# ------------------------------------------------------------------
# Monthly trend analysis


def analyse(
    readings: list[BillReading],
    horizon_months: int = 3,
) -> TrendAnalysis:
    if not readings:
        raise ValueError("Add at least one bill to analyse.")

    if horizon_months < 1 or horizon_months > 12:
        raise ValueError(
            "Forecast horizon must be between 1 and 12 months."
        )

    history = normalise_to_months(readings)

    if not history:
        raise ValueError(
            "The bills don't cover enough days to form a monthly picture."
        )

    y = np.array(
        [p.kwh for p in history],
        dtype=float,
    )

    months = [p.month for p in history]

    # Attach actual billed amounts to the month centred on each bill.
    by_label = {
        p.label: p
        for p in history
    }

    for r in readings:
        if r.amount_inr is not None:
            mid = _period_mid(r)
            p = by_label.get(
                f"{mid.year}-{mid.month:02d}"
            )

            if p:
                p.amount_inr = round(
                    r.amount_inr,
                    2,
                )

    # Anomalies
    zscores = _robust_anomalies(y, months)

    for p, z in zip(history, zscores):
        p.anomaly_score = round(float(z), 2)
        p.is_anomaly = bool(abs(z) > 2.5)

    # Model tournament
    scores = _backtest(y, months)

    eligible = [
        name
        for name, (_, min_n) in FORECASTERS.items()
        if len(y) >= min_n
    ]

    if scores:
        model_used = min(scores, key=scores.get)
    else:
        model_used = (
            "seasonal_naive"
            if "seasonal_naive" in eligible
            else "naive"
        )

    last = history[-1]

    future = [
        _month_add(last.year, last.month, k)
        for k in range(1, horizon_months + 1)
    ]

    future_months = [
        month
        for _, month in future
    ]

    fn = FORECASTERS[model_used][0]

    # Replace anomalies with their seasonal expectation before fitting.
    y_fit = y.copy()
    z = _deseason(y, months)

    for i, p in enumerate(history):
        if p.is_anomaly:
            y_fit[i] = (
                np.median(z)
                * TN_SEASONAL_INDEX[p.month]
            )

    preds = fn(
        y_fit,
        months,
        future_months,
    )

    resid_sd = scores.get(model_used) if scores else None

    if not resid_sd:
        resid_sd = 0.12 * float(np.mean(y))

    forecast = []

    for h, ((year, month), pred) in enumerate(
        zip(future, preds),
        start=1,
    ):
        band = (
            1.28
            * resid_sd
            * 1.25
            * np.sqrt(h)
        )

        forecast.append(
            ForecastPoint(
                label=f"{year}-{month:02d}",
                month=month,
                year=year,
                kwh=round(float(pred), 1),
                lower=round(
                    max(float(pred - band), 0.0),
                    1,
                ),
                upper=round(float(pred + band), 1),
                estimated_cost=estimate_cost(
                    float(pred),
                    30,
                ),
            )
        )

    # Trend: de-seasonalised slope as percentage of mean.
    if len(z) >= 2:
        slope = float(
            np.polyfit(
                np.arange(len(z)),
                z,
                1,
            )[0]
        )

        trend_pct = (
            100
            * slope
            / float(np.mean(z))
        )
    else:
        trend_pct = 0.0

    direction = (
        "rising"
        if trend_pct > 2
        else "falling"
        if trend_pct < -2
        else "stable"
    )

    cycle = int(
        round(
            np.median(
                [r.period_days for r in readings]
            )
        )
    )

    # Existing broad tariff comparison retained for compatibility.
    tariff_check = None
    billed = [
        r
        for r in readings
        if r.amount_inr is not None and r.amount_inr > 0
    ]

    if billed:
        est = sum(
            estimate_cost(
                r.units_kwh,
                r.period_days,
            )
            for r in billed
        )

        act = sum(
            r.amount_inr
            for r in billed
        )

        diff_pct = (
            100 * (act - est) / est
            if est
            else 0
        )

        if abs(diff_pct) <= 15:
            tariff_check = (
                "Your billed amounts match the broad "
                f"TNEB tariff estimate within {abs(diff_pct):.0f}%."
            )
        else:
            more_less = (
                "higher"
                if diff_pct > 0
                else "lower"
            )

            tariff_check = (
                f"Your billed amounts are {abs(diff_pct):.0f}% "
                f"{more_less} than the broad tariff estimate. "
                "Fixed charges, arrears, tariff category or "
                "reading differences may explain this."
            )

    peak = max(
        history,
        key=lambda p: p.kwh,
    )

    low = min(
        history,
        key=lambda p: p.kwh,
    )

    notes = []

    if len(history) < 4:
        notes.append(
            "Fewer than 4 months of history — forecasts lean "
            "on the Tamil Nadu seasonal prior. Add more bills "
            "for a personalised model."
        )

    return TrendAnalysis(
        history=history,
        forecast=forecast,
        model_used=model_used,
        model_scores=scores,
        trend_pct_per_month=round(trend_pct, 2),
        trend_direction=direction,
        avg_monthly_kwh=round(float(np.mean(y)), 1),
        avg_monthly_cost=round(
            float(
                np.mean(
                    [p.estimated_cost for p in history]
                )
            ),
            2,
        ),
        baseload_kwh_per_day=round(
            min(p.daily_kwh for p in history) * 0.55,
            2,
        ),
        peak_month=peak.label,
        low_month=low.label,
        billing_cycle_days=cycle,
        tariff_check=tariff_check,
        notes=notes,
    )


# ------------------------------------------------------------------
# Three-cycle bi-monthly billing forecast


def _confidence_level(
    history_months: int,
    cycle_number: int,
) -> str:
    """Conservative confidence label based on history and forecast distance."""

    if history_months < 4:
        level = "low"
    elif history_months < 8:
        level = "medium"
    else:
        level = "high"

    # Longer forecast distances increase uncertainty.
    if cycle_number >= 3:
        if level == "high":
            level = "medium"
        elif level == "medium":
            level = "low"

    return level


def forecast_billing_cycles(
    readings: list[BillReading],
    tariff_category: str | None = None,
    horizon_cycles: int = 3,
) -> list[dict]:
    """Forecast upcoming billing cycles using actual calendar dates.

    The median historical billing period determines the projected
    duration of each future cycle.

    Monthly model forecasts are converted into daily rates and
    aggregated over the exact days belonging to each future cycle.

    Tariff estimates are optional. Other charges and total payable
    are deliberately left unknown because consumption history alone
    cannot reliably predict arrears, fixed charges, taxes or adjustments.
    """

    if not readings:
        raise ValueError(
            "Add at least one bill to forecast billing cycles."
        )

    if horizon_cycles < 1 or horizon_cycles > 6:
        raise ValueError(
            "Billing-cycle forecast horizon must be between 1 and 6."
        )

    ordered = sorted(
        readings,
        key=lambda r: r.period_end,
    )

    latest = ordered[-1]

    cycle_days = int(
        round(
            np.median(
                [r.period_days for r in ordered]
            )
        )
    )

    cycle_days = max(
        7,
        min(cycle_days, 92),
    )

    # Twelve monthly points provide enough coverage for three
    # future cycles, including cycles lasting up to 92 days each.
    cycle_analysis = analyse(
        ordered,
        horizon_months=12,
    )

    # Store monthly-equivalent consumption and its interval.
    monthly_values: dict[
        tuple[int, int],
        tuple[float, float, float],
    ] = {}

    for point in cycle_analysis.history:
        monthly_values[
            (point.year, point.month)
        ] = (
            point.kwh,
            point.kwh * 0.88,
            point.kwh * 1.12,
        )

    for point in cycle_analysis.forecast:
        monthly_values[
            (point.year, point.month)
        ] = (
            point.kwh,
            point.lower,
            point.upper,
        )

    # Fallback seasonal baseline, used only if a calendar month
    # is not represented by the history or forecast.
    history_y = np.array(
        [p.kwh for p in cycle_analysis.history],
        dtype=float,
    )

    history_months = [
        p.month
        for p in cycle_analysis.history
    ]

    deseasonalised = _deseason(
        history_y,
        history_months,
    )

    seasonal_level = float(
        np.mean(deseasonalised)
    )

    normalised_category = (
        tariff_category.strip().upper()
        if tariff_category
        else None
    )

    supported_tariff = (
        normalised_category
        if normalised_category in SUPPORTED_TARIFFS
        else None
    )

    results = []

    next_start = latest.period_end + timedelta(days=1)

    for cycle_number in range(
        1,
        horizon_cycles + 1,
    ):
        period_start = next_start

        period_end = (
            period_start
            + timedelta(days=cycle_days - 1)
        )

        total_kwh = 0.0
        lower_kwh = 0.0
        upper_kwh = 0.0

        cursor = period_start
        cycle_notes = []

        while cursor <= period_end:
            year = cursor.year
            month = cursor.month

            month_end = date(
                year,
                month,
                _month_days(year, month),
            )

            segment_end = min(
                month_end,
                period_end,
            )

            segment_days = (
                segment_end - cursor
            ).days + 1

            monthly = monthly_values.get(
                (year, month)
            )

            if monthly is None:
                seasonal_monthly = (
                    seasonal_level
                    * TN_SEASONAL_INDEX[month]
                )

                monthly = (
                    seasonal_monthly,
                    seasonal_monthly * 0.80,
                    seasonal_monthly * 1.20,
                )

                cycle_notes.append(
                    f"{year}-{month:02d} used a seasonal "
                    "baseline because no monthly forecast "
                    "was available."
                )

            month_kwh, month_lower, month_upper = monthly

            # ForecastPoint values represent a monthly equivalent
            # using DAYS_PER_MONTH. Aggregate only the days in
            # the current billing-cycle segment.
            fraction = (
                segment_days / DAYS_PER_MONTH
            )

            total_kwh += month_kwh * fraction
            lower_kwh += month_lower * fraction
            upper_kwh += month_upper * fraction

            cursor = segment_end + timedelta(days=1)

        total_kwh = max(total_kwh, 0.0)
        lower_kwh = max(
            min(lower_kwh, total_kwh),
            0.0,
        )
        upper_kwh = max(
            upper_kwh,
            total_kwh,
        )

        confidence = _confidence_level(
            len(cycle_analysis.history),
            cycle_number,
        )

        result = {
            "cycle_number": cycle_number,
            "period_start": period_start,
            "period_end": period_end,
            "period_days": cycle_days,
            "consumption_kwh": round(total_kwh, 1),
            "lower_kwh": round(lower_kwh, 1),
            "upper_kwh": round(upper_kwh, 1),
            "tariff_category": None,
            "tariff_schedule": None,
            "free_units": None,
            "chargeable_units": None,
            "commission_energy_charges_inr": None,
            "government_subsidy_inr": None,
            "estimated_consumer_energy_charges_inr": None,
            "estimated_other_charges_inr": None,
            "estimated_total_payable_inr": None,
            "confidence": confidence,
            "notes": cycle_notes,
        }

        # ----------------------------------------------------------
        # Optional tariff and subsidy estimation

        if normalised_category is None:
            result["notes"].append(
                "Tariff and subsidy estimates were not generated "
                "because no tariff category was supplied."
            )

        elif supported_tariff is None:
            result["notes"].append(
                f"Tariff category '{normalised_category}' is not "
                f"supported. Supported categories: "
                f"{', '.join(sorted(SUPPORTED_TARIFFS))}."
            )

        else:
            try:
                tariff = estimate_domestic_bill(
                    units_kwh=total_kwh,
                    period_start=period_start,
                    period_end=period_end,
                    tariff_category=supported_tariff,
                    # Future bill issue date is unknown. Period end
                    # is used as a proxy for the currently encoded
                    # tariff schedule selection.
                    bill_issued_date=period_end,
                )

                result.update(
                    {
                        "tariff_category": tariff["tariff_category"],
                        "tariff_schedule": tariff["tariff_schedule"],
                        "free_units": tariff["free_units"],
                        "chargeable_units": tariff["chargeable_units"],
                        "commission_energy_charges_inr": (
                            tariff["commission_energy_charges_inr"]
                        ),
                        "government_subsidy_inr": (
                            tariff["government_subsidy_inr"]
                        ),
                        "estimated_consumer_energy_charges_inr": (
                            tariff["estimated_consumer_energy_charges_inr"]
                        ),
                    }
                )

                result["notes"].extend(
                    tariff.get("notes", [])
                )

                tariff_confidence = tariff.get(
                    "confidence",
                    "low",
                )

                if tariff_confidence == "low":
                    result["confidence"] = "low"

                result["notes"].append(
                    "Tariff and subsidy figures use the currently "
                    "implemented tariff rules. Future tariff orders, "
                    "eligibility changes or subsidy revisions may "
                    "change the actual bill."
                )

                result["notes"].append(
                    "Other bill charges, arrears, taxes and adjustments "
                    "are not estimated from consumption history alone. "
                    "Estimated total payable is therefore unavailable."
                )

            except (ValueError, KeyError) as exc:
                result["notes"].append(
                    f"Tariff estimate unavailable for this cycle: {exc}"
                )

        results.append(result)

        # The next billing cycle starts immediately after this one.
        next_start = period_end + timedelta(days=1)

    return results


# ------------------------------------------------------------------
# Advice


MONTH_NAMES = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]


def _pretty(label: str) -> str:
    year, month = label.split("-")

    return (
        f"{MONTH_NAMES[int(month) - 1]} {year}"
    )


def slab_position(monthly_kwh: float) -> dict:
    """Where monthly consumption sits in the configured tariff ladder."""

    prev = 0.0

    for threshold, rate in settings.tariff_slabs:
        if monthly_kwh <= threshold:
            return {
                "slab_floor": prev,
                "slab_ceiling": (
                    None
                    if threshold == float("inf")
                    else threshold
                ),
                "marginal_rate": rate,
                "headroom_kwh": (
                    None
                    if threshold == float("inf")
                    else round(threshold - monthly_kwh, 1)
                ),
                "over_previous_kwh": round(
                    monthly_kwh - prev,
                    1,
                ),
            }

        prev = threshold

    return {}


def optimal_target(monthly_kwh: float) -> dict:
    """Recommend a slab-boundary target when a modest cut is enough."""

    pos = slab_position(monthly_kwh)
    floor = pos.get("slab_floor", 0.0)

    if (
        floor > 0
        and monthly_kwh > 0
        and (monthly_kwh - floor) / monthly_kwh <= 0.20
    ):
        target = floor

        reason = (
            f"Staying at or under {floor:.0f} units/month "
            f"keeps every unit out of the ₹"
            f"{pos['marginal_rate']:.2f} slab."
        )

    else:
        target = round(
            monthly_kwh * 0.9,
            1,
        )

        reason = (
            "A realistic 10% efficiency target "
            "(thermostat, standby and scheduling changes)."
        )

    saving = (
        estimate_cost(monthly_kwh, 30)
        - estimate_cost(target, 30)
    )

    return {
        "target_monthly_kwh": round(target, 1),
        "target_daily_kwh": round(
            target / DAYS_PER_MONTH,
            2,
        ),
        "current_monthly_kwh": round(
            monthly_kwh,
            1,
        ),
        "monthly_saving_inr": round(
            saving,
            2,
        ),
        "reason": reason,
    }


def generate_advice(
    a: TrendAnalysis,
) -> list[dict]:
    """Plain-language advice cards: {kind, title, body}."""

    tips: list[dict] = []

    nxt = a.forecast[0] if a.forecast else None

    if a.trend_direction == "rising":
        tips.append(
            {
                "kind": "warn",
                "title": (
                    f"Usage is rising "
                    f"~{a.trend_pct_per_month:.1f}% a month"
                ),
                "body": (
                    "After removing normal seasonal swings, "
                    "your consumption is still climbing. A new "
                    "appliance, longer AC hours or an ageing "
                    "fridge/AC compressor are the usual causes."
                ),
            }
        )

    elif a.trend_direction == "falling":
        tips.append(
            {
                "kind": "ok",
                "title": (
                    f"Nice — usage is falling "
                    f"~{abs(a.trend_pct_per_month):.1f}% a month"
                ),
                "body": (
                    "Your season-adjusted consumption is trending "
                    "down. Keep the habits that got you here."
                ),
            }
        )

    else:
        tips.append(
            {
                "kind": "info",
                "title": "Usage is steady",
                "body": (
                    "Season-adjusted consumption is flat — "
                    "month-to-month changes are mostly weather."
                ),
            }
        )

    for p in a.history:
        if p.is_anomaly:
            direction = (
                "above"
                if p.anomaly_score > 0
                else "below"
            )

            tips.append(
                {
                    "kind": (
                        "warn"
                        if p.anomaly_score > 0
                        else "info"
                    ),
                    "title": (
                        f"{_pretty(p.label)} was unusually "
                        f"{'high' if p.anomaly_score > 0 else 'low'}"
                    ),
                    "body": (
                        f"{p.kwh:.0f} kWh is well {direction} "
                        "what the season explains. "
                        + (
                            "Check for guests, a stuck geyser "
                            "thermostat, a leaking pump or a faulty "
                            "appliance."
                            if p.anomaly_score > 0
                            else "Travel or a meter-reading estimate "
                            "can cause this."
                        )
                    ),
                }
            )

    if nxt:
        pos = slab_position(nxt.kwh)

        tips.append(
            {
                "kind": "info",
                "title": (
                    f"Next month ({_pretty(nxt.label)}): "
                    f"~{nxt.kwh:.0f} kWh, "
                    f"≈ ₹{nxt.estimated_cost:.0f}"
                ),
                "body": (
                    f"Likely range {nxt.lower:.0f}–"
                    f"{nxt.upper:.0f} kWh. Your last units "
                    f"fall in the ₹"
                    f"{pos.get('marginal_rate', 0):.2f}/kWh slab."
                ),
            }
        )

        if (
            pos.get("headroom_kwh") is not None
            and 0 < (nxt.kwh - pos["slab_floor"]) <= 40
            and pos["slab_floor"] > 0
        ):
            tips.append(
                {
                    "kind": "warn",
                    "title": (
                        f"Just {nxt.kwh - pos['slab_floor']:.0f} "
                        "units into a higher slab"
                    ),
                    "body": (
                        f"Cutting about "
                        f"{(nxt.kwh - pos['slab_floor']) / DAYS_PER_MONTH:.1f} "
                        "kWh/day keeps you under "
                        f"{pos['slab_floor']:.0f} units."
                    ),
                }
            )

        if nxt.month in (3, 4, 5, 6):
            tips.append(
                {
                    "kind": "info",
                    "title": "Summer peak ahead",
                    "body": (
                        "Set the AC to 24–26 °C, use ceiling fans "
                        "with the AC, and close curtains on "
                        "west-facing windows in the afternoon."
                    ),
                }
            )

        elif nxt.month in (11, 12, 1):
            tips.append(
                {
                    "kind": "ok",
                    "title": "Cool season — a chance to bank savings",
                    "body": (
                        "AC load is naturally low now. Use the slack "
                        "to run the geyser for shorter cycles."
                    ),
                }
            )

    if a.baseload_kwh_per_day > 2.5:
        tips.append(
            {
                "kind": "info",
                "title": (
                    f"Always-on load ≈ "
                    f"{a.baseload_kwh_per_day:.1f} kWh/day"
                ),
                "body": (
                    "That's the floor your home never goes below — "
                    "fridge, Wi-Fi, standby TVs/set-top boxes. "
                    "Switching off standby at the plug can reduce it."
                ),
            }
        )

    if a.tariff_check:
        tips.append(
            {
                "kind": "info",
                "title": "Bill check",
                "body": a.tariff_check,
            }
        )

    return tips

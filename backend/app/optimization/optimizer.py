
"""Configuration-level budget-constrained appliance optimizer.

Each selected appliance configuration is tracked independently, even when
multiple configurations belong to the same appliance category.
"""

from dataclasses import dataclass, field
from uuid import uuid4

from app.core.config import (
    APPLIANCE_CATALOG,
    FLEXIBILITY_WEIGHT,
    estimate_cost,
    settings,
)
from app.ml.models.appliance_model import ApplianceModel

STEP_HOURS = 0.5
MAX_OPTIMIZATION_STEPS = 2000

# Policy for user-defined appliances.
OTHER_FLEXIBILITY = "medium"
OTHER_MIN_HOURS = 0.0
OTHER_SHIFTABLE = False


@dataclass
class ApplianceUsage:
    category: str
    hours_per_day: float
    specs: dict = field(default_factory=dict)
    configuration_id: str = field(default_factory=lambda: str(uuid4()))
    quantity: int = 1
    custom_name: str | None = None
    custom_watts: float | None = None


@dataclass
class ApplianceResult:
    configuration_id: str
    category: str
    label: str
    quantity: int
    original_hours: float
    recommended_hours: float
    daily_kwh: float
    reduced: bool = False


@dataclass
class TodShiftOpportunity:
    configuration_id: str
    category: str
    label: str
    quantity: int
    daily_kwh: float
    estimated_saving: float


@dataclass
class OptimizationResult:
    appliances: list[ApplianceResult]
    projected_daily_kwh: float
    projected_total_kwh: float
    projected_cost: float
    original_cost: float
    budget: float
    budget_met: bool
    duration_days: int
    tod_shift_opportunities: list[TodShiftOpportunity] = field(
        default_factory=list
    )
    tod_total_saving: float = 0.0


def _label_for(usage: ApplianceUsage) -> str:
    """Return the display label for an appliance configuration."""

    if usage.category == "other":
        return (usage.custom_name or "Other appliance").strip()

    return APPLIANCE_CATALOG[usage.category]["label"]


def _minimum_hours(usage: ApplianceUsage) -> float:
    """Return the minimum allowed daily usage for a configuration."""

    if usage.category == "other":
        return OTHER_MIN_HOURS

    return float(APPLIANCE_CATALOG[usage.category]["min_hours"])


def _flexibility(usage: ApplianceUsage) -> str:
    """Return the optimization flexibility policy."""

    if usage.category == "other":
        return OTHER_FLEXIBILITY

    return APPLIANCE_CATALOG[usage.category]["flexibility"]


def _is_shiftable(usage: ApplianceUsage) -> bool:
    """Return whether an appliance can participate in ToD shifting."""

    if usage.category == "other":
        return OTHER_SHIFTABLE

    return bool(
        APPLIANCE_CATALOG[usage.category].get("shiftable", False)
    )


def _validate_usages(usages: list[ApplianceUsage]) -> None:
    """Validate appliance configurations before optimization."""

    if not usages:
        raise ValueError(
            "At least one appliance configuration is required."
        )

    configuration_ids = [
        usage.configuration_id for usage in usages
    ]

    if len(configuration_ids) != len(set(configuration_ids)):
        raise ValueError(
            "Every appliance configuration must have a unique ID."
        )

    for usage in usages:
        if not usage.configuration_id:
            raise ValueError(
                "Every appliance configuration must have an ID."
            )

        if usage.category != "other" and usage.category not in APPLIANCE_CATALOG:
            raise ValueError(
                f"Unknown appliance category: {usage.category}"
            )

        if not isinstance(usage.quantity, int) or usage.quantity < 1:
            raise ValueError(
                "Appliance quantity must be a positive integer."
            )

        if not 0 <= usage.hours_per_day <= 24:
            raise ValueError(
                "Appliance hours_per_day must be between 0 and 24."
            )

        minimum_hours = _minimum_hours(usage)

        if usage.hours_per_day < minimum_hours:
            raise ValueError(
                f"{_label_for(usage)} usage cannot be below "
                f"{minimum_hours} hours per day."
            )

        if usage.category == "other":
            if (
                usage.custom_watts is None
                or usage.custom_watts <= 0
            ):
                raise ValueError(
                    f"Custom appliance '{_label_for(usage)}' "
                    "must have a positive custom_watts value."
                )

        flexibility = _flexibility(usage)

        if flexibility not in FLEXIBILITY_WEIGHT:
            raise ValueError(
                f"Unknown flexibility policy: {flexibility}"
            )


def _configuration_daily_kwh(
    usage: ApplianceUsage,
    hours: float,
    day_of_week: int,
    appliance_model: ApplianceModel,
) -> float:
    """Calculate total daily kWh for one configuration, including quantity."""

    if usage.category == "other":
        if usage.custom_watts is None or usage.custom_watts <= 0:
            raise ValueError(
                f"Custom appliance '{_label_for(usage)}' "
                "must have a positive custom_watts value."
            )

        per_unit_kwh = (
            usage.custom_watts * hours / 1000
        )

    else:
        if usage.category not in APPLIANCE_CATALOG:
            raise ValueError(
                f"Unknown appliance category: {usage.category}"
            )

        per_unit_kwh = appliance_model.estimate_kwh(
            usage.category,
            hours,
            day_of_week,
            usage.specs,
        )

    return per_unit_kwh * usage.quantity


def _appliance_score(
    usage: ApplianceUsage,
    daily_kwh: float,
) -> float:
    """Prioritize flexible configurations with higher energy consumption."""

    weight = FLEXIBILITY_WEIGHT[_flexibility(usage)]

    return weight * daily_kwh


def _estimate_tod_shift_savings(
    usages: list[ApplianceUsage],
    current_kwh_map: dict[str, float],
    total_period_cost: float,
    total_period_kwh: float,
) -> tuple[list[TodShiftOpportunity], float]:
    """Estimate illustrative ToD savings independently per configuration."""

    if total_period_kwh <= 0:
        return [], 0.0

    average_rate = total_period_cost / total_period_kwh

    peak_rate = average_rate * settings.tod_peak_multiplier
    offpeak_rate = average_rate * settings.tod_offpeak_multiplier

    opportunities = []
    total_saving = 0.0

    for usage in usages:
        if not _is_shiftable(usage):
            continue

        daily_kwh = current_kwh_map[usage.configuration_id]

        if daily_kwh <= 0:
            continue

        saving = daily_kwh * (peak_rate - offpeak_rate)

        if saving <= 0:
            continue

        opportunities.append(
            TodShiftOpportunity(
                configuration_id=usage.configuration_id,
                category=usage.category,
                label=_label_for(usage),
                quantity=usage.quantity,
                daily_kwh=round(daily_kwh, 3),
                estimated_saving=round(saving, 2),
            )
        )

        total_saving += saving

    return opportunities, total_saving


def optimize(
    usages: list[ApplianceUsage],
    duration_days: int,
    budget: float,
    appliance_model: ApplianceModel,
    day_of_week: int = 0,
) -> OptimizationResult:
    """Optimize appliance usage to fit within the supplied budget."""

    _validate_usages(usages)

    if duration_days < 1:
        raise ValueError(
            "Duration must be at least one day."
        )

    if budget < 0:
        raise ValueError(
            "Budget cannot be negative."
        )

    if not 0 <= day_of_week <= 6:
        raise ValueError(
            "day_of_week must be between 0 and 6."
        )

    usage_by_id = {
        usage.configuration_id: usage
        for usage in usages
    }

    original_hours = {
        usage.configuration_id: usage.hours_per_day
        for usage in usages
    }

    minimum_hours = {
        usage.configuration_id: _minimum_hours(usage)
        for usage in usages
    }

    def daily_kwh_for(
        hours_map: dict[str, float],
    ) -> dict[str, float]:
        return {
            configuration_id: _configuration_daily_kwh(
                usage_by_id[configuration_id],
                hours,
                day_of_week,
                appliance_model,
            )
            for configuration_id, hours in hours_map.items()
        }

    def total_cost(
        kwh_map: dict[str, float],
    ) -> float:
        total_daily_kwh = sum(kwh_map.values())

        return estimate_cost(
            total_daily_kwh * duration_days,
            duration_days,
        )

    # Calculate original consumption and cost.
    original_kwh_map = daily_kwh_for(original_hours)

    original_daily_kwh = sum(original_kwh_map.values())

    original_cost = total_cost(original_kwh_map)

    # Start optimization from the original usage.
    current_hours = dict(original_hours)
    current_kwh_map = dict(original_kwh_map)

    optimization_steps = 0

    # Reduce flexible configurations until the budget is met
    # or no more reductions are possible.
    while (
        total_cost(current_kwh_map) > budget
        and optimization_steps < MAX_OPTIMIZATION_STEPS
    ):
        optimization_steps += 1

        candidates = [
            configuration_id
            for configuration_id, hours in current_hours.items()
            if (
                hours > minimum_hours[configuration_id]
                and _flexibility(
                    usage_by_id[configuration_id]
                ) != "none"
            )
        ]

        if not candidates:
            break

        candidates.sort(
            key=lambda configuration_id: _appliance_score(
                usage_by_id[configuration_id],
                current_kwh_map[configuration_id],
            ),
            reverse=True,
        )

        target_id = candidates[0]

        current_hours[target_id] = max(
            minimum_hours[target_id],
            current_hours[target_id] - STEP_HOURS,
        )

        # Recalculate all configurations after each adjustment.
        current_kwh_map = daily_kwh_for(current_hours)

    # Calculate final optimized results.
    final_cost = total_cost(current_kwh_map)

    projected_daily_kwh = sum(current_kwh_map.values())

    results = [
        ApplianceResult(
            configuration_id=usage.configuration_id,
            category=usage.category,
            label=_label_for(usage),
            quantity=usage.quantity,
            original_hours=original_hours[
                usage.configuration_id
            ],
            recommended_hours=round(
                current_hours[usage.configuration_id],
                2,
            ),
            daily_kwh=round(
                current_kwh_map[usage.configuration_id],
                3,
            ),
            reduced=(
                current_hours[usage.configuration_id]
                < original_hours[usage.configuration_id]
            ),
        )
        for usage in usages
    ]

    # Estimate ToD opportunities using optimized consumption.
    tod_opportunities, tod_total = _estimate_tod_shift_savings(
        usages=usages,
        current_kwh_map=current_kwh_map,
        total_period_cost=final_cost,
        total_period_kwh=projected_daily_kwh * duration_days,
    )

    return OptimizationResult(
        appliances=results,
        projected_daily_kwh=round(
            projected_daily_kwh,
            3,
        ),
        projected_total_kwh=round(
            projected_daily_kwh * duration_days,
            3,
        ),
        projected_cost=final_cost,
        original_cost=original_cost,
        budget=budget,
        budget_met=final_cost <= budget,
        duration_days=duration_days,
        tod_shift_opportunities=tod_opportunities,
        tod_total_saving=round(tod_total, 2),
    )

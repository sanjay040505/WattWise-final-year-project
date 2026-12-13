
"""Generate configuration-specific appliance recommendations."""

from app.core.appliance_specs import compute_effective_watts
from app.core.config import APPLIANCE_CATALOG
from app.optimization.optimizer import ApplianceUsage, OptimizationResult


def _spec_summary(category: str, specs: dict) -> str:
    if not specs:
        return ""

    if category == "air_conditioner":
        ton = specs.get("capacity_ton")
        star = specs.get("star_rating")
        inverter = "inverter" if specs.get("inverter") else "non-inverter"
        return f" ({ton} Ton, {star}-star, {inverter})" if ton and star else ""

    if category == "refrigerator":
        liters = specs.get("capacity_liters")
        star = specs.get("star_rating")
        return f" ({liters} L, {star}-star)" if liters and star else ""

    if category == "washing_machine":
        kg = specs.get("capacity_kg")
        load = specs.get("load_type", "").replace("_", "-")
        return f" ({kg} kg, {load})" if kg else ""

    if category == "water_heater":
        liters = specs.get("capacity_liters")
        return f" ({liters} L)" if liters else ""

    if category == "television":
        size = specs.get("screen_size_inches")
        return f" ({size}-inch)" if size else ""

    return ""


def _upgrade_tip(category: str, specs: dict) -> str | None:
    """Suggest an efficiency upgrade using the same wattage model."""

    if not specs or category not in APPLIANCE_CATALOG:
        return None

    base_watts = APPLIANCE_CATALOG[category]["avg_watts"]
    current_watts = compute_effective_watts(category, base_watts, specs)

    best_specs = dict(specs)

    if category in ("air_conditioner", "refrigerator"):
        if specs.get("star_rating", 3) >= 5 and (
            category != "air_conditioner" or specs.get("inverter", True)
        ):
            return None

        best_specs["star_rating"] = 5
        best_specs["inverter"] = True

        label = (
            "a 5-star inverter model"
            if category == "air_conditioner"
            else "a 5-star model"
        )

    elif category == "fan":
        if specs.get("motor_type") == "bldc_5star":
            return None

        best_specs["motor_type"] = "bldc_5star"
        label = "a BLDC 5-star fan"

    else:
        return None

    best_watts = compute_effective_watts(category, base_watts, best_specs)

    if best_watts >= current_watts:
        return None

    savings_pct = round((1 - best_watts / current_watts) * 100)

    return (
        f"Upgrading to {label} would cut this appliance's "
        f"energy use by roughly {savings_pct}% at the same hours."
    )


def generate_action_plan(
    result: OptimizationResult,
    usages: list[ApplianceUsage],
) -> list[str]:
    """Generate recommendations using configuration IDs, not categories."""

    lines: list[str] = []

    usage_by_id = {
        usage.configuration_id: usage
        for usage in usages
    }

    tod_by_id = {
        opportunity.configuration_id: opportunity
        for opportunity in result.tod_shift_opportunities
    }

    for appliance in result.appliances:
        usage = usage_by_id[appliance.configuration_id]
        specs = usage.specs

        name = appliance.label + _spec_summary(appliance.category, specs)

        if appliance.quantity > 1:
            name += f" (quantity: {appliance.quantity})"

        if appliance.reduced:
            saved_hours = round(
                appliance.original_hours - appliance.recommended_hours,
                2,
            )

            lines.append(
                f"Cut {name} from {appliance.original_hours}h to "
                f"{appliance.recommended_hours}h/day per unit "
                f"({saved_hours}h less) to help stay within budget."
            )

        elif appliance.category == "refrigerator":
            lines.append(
                f"{name} runs continuously as expected — "
                "no change needed for an essential load."
            )

        else:
            lines.append(
                f"Keep {name} at {appliance.recommended_hours}h/day per unit "
                "— it already fits your budget."
            )

        tip = _upgrade_tip(appliance.category, specs)

        if tip:
            lines.append(f"  → {tip}")

        shift = tod_by_id.get(appliance.configuration_id)

        if shift:
            period_saving = shift.estimated_saving * result.duration_days

            lines.append(
                f"  → {name} runs unattended — shifting it to off-peak "
                f"hours (11pm-6am) could save an estimated "
                f"₹{period_saving:.2f} over {result.duration_days} days "
                "if your utility offered time-of-day pricing."
            )

    if not result.budget_met:
        lines.append(
            "Even at minimum hours for essential appliances, the projected "
            "cost still exceeds your budget — consider raising the budget "
            "or removing a high-consumption appliance."
        )

    return lines

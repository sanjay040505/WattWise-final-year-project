
from datetime import date, timedelta

import pandas as pd
from fastapi import APIRouter, HTTPException

from app.core.appliance_specs import get_specs_schema
from app.core.config import APPLIANCE_CATALOG
from app.ml.models.appliance_model import ApplianceModel
from app.ml.models.household_forecaster import HouseholdForecaster, MODEL_DIR
from app.optimization.action_plan import generate_action_plan
from app.optimization.optimizer import ApplianceUsage, optimize
from app.schemas.plan import PlanRequest, PlanResponse, WhatIfRequest

router = APIRouter()

_appliance_model = ApplianceModel()

_household_model_path = MODEL_DIR / "household_forecaster.txt"
_household_forecaster = (
    HouseholdForecaster(_household_model_path)
    if _household_model_path.exists()
    else None
)


@router.get("/appliances")
def list_appliances():
    """Return the standard appliance catalog and its specification fields."""

    specs_schema = get_specs_schema()

    return [
        {
            "category": key,
            **{
                k: v
                for k, v in val.items()
                if k != "refit_channel_keys"
            },
            "specs": specs_schema.get(key, []),
        }
        for key, val in APPLIANCE_CATALOG.items()
    ]


def _build_usages(payload: PlanRequest) -> list[ApplianceUsage]:
    """Convert validated API inputs into independent optimizer configurations."""

    usages = []

    for appliance in payload.appliances:
        if appliance.category == "other":
            if not appliance.custom_name or not appliance.custom_name.strip():
                raise HTTPException(
                    status_code=422,
                    detail="Custom appliances require a name.",
                )

            if appliance.custom_watts is None or appliance.custom_watts <= 0:
                raise HTTPException(
                    status_code=422,
                    detail="Custom appliances require a positive wattage.",
                )

        elif appliance.category not in APPLIANCE_CATALOG:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown appliance category: {appliance.category}",
            )

        usages.append(
            ApplianceUsage(
                category=appliance.category,
                hours_per_day=appliance.hours_per_day,
                specs=appliance.specs,
                configuration_id=appliance.configuration_id,
                quantity=appliance.quantity,
                custom_name=appliance.custom_name,
                custom_watts=appliance.custom_watts,
            )
        )

    return usages


def _baseline_forecast(
    usages: list[ApplianceUsage],
    duration_days: int,
) -> list[float]:
    """
    Forecast household baseline consumption before budget optimization.

    Every configuration contributes independently, including quantity and
    custom appliances. The household forecaster is used when available;
    otherwise a weekday-aware appliance estimate is returned.
    """

    def estimate_day(day: date) -> float:
        total = 0.0

        for usage in usages:
            if usage.category == "other":
                # Custom appliances use their entered nameplate wattage.
                daily_kwh = (
                    usage.custom_watts
                    * usage.hours_per_day
                    / 1000
                    * usage.quantity
                )
            else:
                daily_kwh = (
                    _appliance_model.estimate_kwh(
                        usage.category,
                        usage.hours_per_day,
                        day.weekday(),
                        usage.specs,
                    )
                    * usage.quantity
                )

            total += daily_kwh

        return total

    today = date.today()

    if _household_forecaster is not None:
        history_dates = [
            today - timedelta(days=30 - i)
            for i in range(30)
        ]

        history_kwh = [
            estimate_day(day)
            for day in history_dates
        ]

        history_df = pd.DataFrame(
            {
                "date": pd.to_datetime(history_dates),
                "total_kwh": history_kwh,
            }
        )

        return _household_forecaster.forecast_next_n_days(
            history_df,
            duration_days,
        )

    return [
        round(
            estimate_day(today + timedelta(days=i)),
            3,
        )
        for i in range(duration_days)
    ]


def _run_plan(payload: PlanRequest) -> PlanResponse:
    usages = _build_usages(payload)

    forecast = _baseline_forecast(
        usages,
        payload.duration_days,
    )

    result = optimize(
        usages=usages,
        duration_days=payload.duration_days,
        budget=payload.budget,
        appliance_model=_appliance_model,
    )

    action_plan = generate_action_plan(
        result,
        usages,
    )

    return PlanResponse(
        projected_daily_kwh=result.projected_daily_kwh,
        projected_total_kwh=result.projected_total_kwh,
        projected_cost=result.projected_cost,
        original_cost=result.original_cost,
        budget=result.budget,
        budget_met=result.budget_met,
        duration_days=result.duration_days,

        appliances=[
            {
                "configuration_id": appliance.configuration_id,
                "category": appliance.category,
                "label": appliance.label,
                "quantity": appliance.quantity,
                "original_hours": appliance.original_hours,
                "recommended_hours": appliance.recommended_hours,
                "daily_kwh": appliance.daily_kwh,
                "reduced": appliance.reduced,
            }
            for appliance in result.appliances
        ],

        forecast_daily_kwh=[
            round(value, 3)
            for value in forecast
        ],

        tod_shift_opportunities=[
            {
                "configuration_id": opportunity.configuration_id,
                "category": opportunity.category,
                "label": opportunity.label,
                "quantity": opportunity.quantity,
                "daily_kwh": opportunity.daily_kwh,
                "estimated_saving_per_day": opportunity.estimated_saving,
            }
            for opportunity in result.tod_shift_opportunities
        ],

        tod_total_saving_for_period=round(
            result.tod_total_saving * payload.duration_days,
            2,
        ),

        action_plan=action_plan,
    )


@router.post("/plan", response_model=PlanResponse)
def create_plan(payload: PlanRequest):
    """Generate a forecast, cost estimate and optimized appliance plan."""
    return _run_plan(payload)


@router.post("/what-if", response_model=PlanResponse)
def what_if(payload: WhatIfRequest):
    """Re-run the same planning pipeline with modified inputs."""
    return _run_plan(payload)

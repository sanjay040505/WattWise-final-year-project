
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class ApplianceInput(BaseModel):
    configuration_id: str = Field(
        default_factory=lambda: str(uuid4()),
        description="Unique ID for this appliance configuration",
    )
    category: str = Field(
        ...,
        description="Appliance catalog key, or 'other' for custom appliances",
    )
    quantity: int = Field(default=1, ge=1, le=100)
    hours_per_day: float = Field(..., ge=0, le=24)
    specs: dict[str, Any] = Field(default_factory=dict)

    # Used only when category == "other"
    custom_name: str | None = Field(default=None, max_length=100)
    custom_watts: float | None = Field(default=None, gt=0, le=50000)


class PlanRequest(BaseModel):
    budget: float = Field(..., gt=0)
    duration_days: int = Field(..., gt=0, le=90)
    appliances: list[ApplianceInput] = Field(..., min_length=1)


class ApplianceResultOut(BaseModel):
    configuration_id: str
    category: str
    label: str
    quantity: int
    original_hours: float
    recommended_hours: float
    daily_kwh: float
    reduced: bool


class TodShiftOpportunityOut(BaseModel):
    configuration_id: str
    category: str
    label: str
    quantity: int
    daily_kwh: float
    estimated_saving_per_day: float


class PlanResponse(BaseModel):
    projected_daily_kwh: float
    projected_total_kwh: float
    projected_cost: float
    original_cost: float
    budget: float
    budget_met: bool
    duration_days: int

    appliances: list[ApplianceResultOut]

    forecast_daily_kwh: list[float] = Field(
        default_factory=list,
        description="Household-level baseline forecast before optimization",
    )

    tod_shift_opportunities: list[TodShiftOpportunityOut] = Field(
        default_factory=list
    )

    tod_total_saving_for_period: float = Field(
        default=0.0,
        description=(
            "Illustrative saving over the full period if shiftable appliances "
            "move to off-peak hours under a simulated time-of-day tariff."
        ),
    )

    action_plan: list[str] = Field(
        default_factory=list,
        description="Plain-language recommendations derived from the numeric plan",
    )


class WhatIfRequest(PlanRequest):
    """Same request structure as PlanRequest."""
    pass

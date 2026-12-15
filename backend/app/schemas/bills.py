
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


# ------------------------------------------------------------------
# Bill readings and analysis

class BillReadingIn(BaseModel):
    period_end: date = Field(
        ...,
        description="Bill / reading date (end of the billing period)",
    )
    period_days: int = Field(
        30,
        ge=7,
        le=92,
        description="Length of the billing period",
    )
    units_kwh: float = Field(..., ge=0, le=20000)
    amount_inr: float | None = Field(None, ge=0)
    bill_issued_date: date | None = Field(
        None,
        description=(
            "Actual invoice issue date, used to select the "
            "historically applicable tariff schedule."
        ),
    )


class BillAnalysisRequest(BaseModel):
    readings: list[BillReadingIn] = Field(
        ...,
        min_length=1,
        max_length=60,
    )
    horizon_months: int = Field(3, ge=1, le=12)
    tariff_category: str | None = Field(
        None,
        max_length=50,
        description="Domestic tariff category, e.g. LA1A or LT-IA",
    )


# ------------------------------------------------------------------
# Manual historical billing entries

class ManualBillEntryIn(BaseModel):
    """One manually entered historical electricity bill."""

    period_start: date = Field(
        ...,
        description="Start date of the billing period",
    )
    period_end: date = Field(
        ...,
        description="End date of the billing period",
    )
    units_kwh: float = Field(
        ...,
        ge=0,
        le=20000,
        description="Total electricity consumed during this billing period",
    )
    amount_inr: float = Field(
        ...,
        ge=0,
        description="Total bill amount paid in INR",
    )

    @model_validator(mode="after")
    def validate_period(self):
        if self.period_end <= self.period_start:
            raise ValueError(
                "Billing period end date must be after start date."
            )

        period_days = (self.period_end - self.period_start).days + 1

        if period_days < 7 or period_days > 92:
            raise ValueError(
                "Billing period must be between 7 and 92 days."
            )

        return self


class ManualBillHistoryRequest(BaseModel):
    """Manual bill history submitted by a consumer."""

    entries: list[ManualBillEntryIn] = Field(
        ...,
        min_length=1,
        max_length=10,
        description="Up to 10 historical billing entries",
    )
    tariff_category: str | None = Field(
        None,
        max_length=50,
        description="Consumer tariff category, e.g. LA1A",
    )


# ------------------------------------------------------------------
# Parsed bill readings

class ParsedReadingOut(BaseModel):
    period_end: str | None
    period_days: int
    units_kwh: float | None
    amount_inr: float | None = None
    previous_reading: float | None = None
    current_reading: float | None = None
    confidence: float
    source: str
    notes: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------
# Detailed invoice extraction

class MeterReadingsOut(BaseModel):
    initial: float | None = None
    final: float | None = None
    multiplying_factor: float | None = None
    consumption_kwh: float | None = None
    calculated_consumption_kwh: float | None = None
    maximum_demand: float | None = None
    power_factor: float | None = None


class InvoiceChargesOut(BaseModel):
    energy_charges: float | None = None
    fixed_charges: float | None = None
    welding_surcharge: float | None = None
    excess_md_charges: float | None = None
    lpf_penalty: float | None = None
    network_charges: float | None = None
    electricity_tax: float | None = None
    tcs_tds: float | None = None
    other_charges: float | None = None
    asd_demand: float | None = None
    old_arrears: float | None = None
    advance_cc_adjustment: float | None = None
    refund_of_security_deposit: float | None = None
    round_off: float | None = None


class SecurityDepositOut(BaseModel):
    opening_balance: float | None = None
    collected_during_year: float | None = None
    interest_credited: float | None = None
    refund_made: float | None = None
    collected_after_year_end: float | None = None
    closing_balance: float | None = None
    minimum_consumer_deposit: float | None = None


class AdvanceCCAccountOut(BaseModel):
    opening_balance: float | None = None
    collection_during_period: float | None = None
    interest_allowed: float | None = None
    adjusted_including_this_bill: float | None = None
    closing_balance: float | None = None


class DetailedInvoiceOut(BaseModel):
    """Structured information extracted from a TNPDCL-style invoice."""

    issuer: str | None = None
    consumer_name: str | None = None
    service_connection_number: str | None = None
    invoice_number: str | None = None
    invoice_date: str | None = None
    billing_month: str | None = None
    tariff: str | None = None
    sanctioned_load_kw: float | None = None
    distribution: str | None = None
    section: str | None = None
    circle: str | None = None
    phase: str | None = None
    consumer_address: str | None = None
    meter_number: str | None = None
    supply_type: str | None = None
    billing_cycle: str | None = None
    bill_period_start: str | None = None
    bill_period_end: str | None = None
    due_date: str | None = None
    solar_rts: str | None = None
    reverse_charge: str | None = None
    welding: str | None = None
    ct_type: str | None = None

    meter_readings: MeterReadingsOut = Field(
        default_factory=MeterReadingsOut
    )
    charges: InvoiceChargesOut = Field(
        default_factory=InvoiceChargesOut
    )

    government_subsidy: float | None = None
    net_payable_amount: float | None = None
    amount_in_words: str | None = None

    security_deposit: SecurityDepositOut = Field(
        default_factory=SecurityDepositOut
    )
    advance_cc_account: AdvanceCCAccountOut = Field(
        default_factory=AdvanceCCAccountOut
    )

    validation_notes: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------
# Upload responses

class BillUploadResult(BaseModel):
    filename: str
    method: str
    ocr_confidence: float | None = None
    readings: list[ParsedReadingOut]
    invoice: DetailedInvoiceOut | None = None
    raw_text_preview: str = ""
    error: str | None = None


class BillUploadResponse(BaseModel):
    files: list[BillUploadResult]
    ai_vision_used: bool


# ------------------------------------------------------------------
# Historical trend and monthly forecast responses

class MonthPointOut(BaseModel):
    label: str
    month: int
    year: int
    kwh: float
    daily_kwh: float
    amount_inr: float | None
    estimated_cost: float
    is_anomaly: bool
    anomaly_score: float


class ForecastPointOut(BaseModel):
    label: str
    month: int
    year: int
    kwh: float
    lower: float
    upper: float
    estimated_cost: float


class AdviceCard(BaseModel):
    kind: Literal["ok", "warn", "info"]
    title: str
    body: str


# ------------------------------------------------------------------
# Historical tariff estimation response

class TariffEstimateOut(BaseModel):
    """Estimated tariff breakdown for one historical billing period."""

    period_start: date
    period_end: date
    bill_issued_date: date | None = None
    tariff_category: str
    tariff_schedule: str
    period_days: int
    consumption_kwh: float
    free_units: int
    chargeable_units: float
    commission_energy_charges_inr: float
    government_subsidy_inr: float
    estimated_consumer_energy_charges_inr: float
    confidence: str
    notes: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------
# Upcoming bi-monthly billing-cycle forecast response

class BillingCycleForecastOut(BaseModel):
    """Forecast for one upcoming electricity billing cycle."""

    cycle_number: int
    period_start: date
    period_end: date
    period_days: int

    # Forecast consumption and uncertainty interval
    consumption_kwh: float
    lower_kwh: float
    upper_kwh: float

    # Estimated tariff breakdown
    tariff_category: str | None = None
    tariff_schedule: str | None = None
    free_units: int | None = None
    chargeable_units: float | None = None

    commission_energy_charges_inr: float | None = None
    government_subsidy_inr: float | None = None
    estimated_consumer_energy_charges_inr: float | None = None

    # Other bill components may not be predictable from unit history.
    estimated_other_charges_inr: float | None = None
    estimated_total_payable_inr: float | None = None

    confidence: str
    notes: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------
# Bill analysis response

class BillAnalysisResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    history: list[MonthPointOut]
    forecast: list[ForecastPointOut]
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
    advice: list[AdviceCard]
    optimal_target: dict[str, Any]
    notes: list[str]

    tariff_estimates: list[TariffEstimateOut] = Field(
        default_factory=list,
        description="Tariff estimates for supported historical bill readings",
    )

    billing_cycle_forecast: list[BillingCycleForecastOut] = Field(
        default_factory=list,
        description="Forecast for the next three actual billing cycles",
    )


# ------------------------------------------------------------------
# Appliance scenario

class ApplianceChangeIn(BaseModel):
    action: Literal["add", "remove"]
    category: str
    quantity: int = Field(1, ge=1, le=20)
    hours_per_day: float = Field(4, ge=0, le=24)
    specs: dict[str, Any] = Field(default_factory=dict)


class ScenarioRequest(BaseModel):
    changes: list[ApplianceChangeIn] = Field(
        ...,
        min_length=1,
        max_length=30,
    )
    baseline_monthly_kwh: float | None = Field(
        None,
        ge=0,
        le=20000,
    )
    baseline_months: list[tuple[str, float]] | None = Field(
        None,
        description="Optional per-month baseline, e.g. [['2026-11', 240.5], ...]",
    )


class ChangeImpactOut(BaseModel):
    action: str
    category: str
    label: str
    quantity: int
    hours_per_day: float
    daily_kwh: float
    monthly_kwh: float


class MonthImpactOut(BaseModel):
    label: str
    baseline_kwh: float
    new_kwh: float
    baseline_cost: float
    new_cost: float


class ScenarioResponse(BaseModel):
    baseline_monthly_kwh: float
    new_monthly_kwh: float
    baseline_monthly_cost: float
    new_monthly_cost: float
    delta_monthly_kwh: float
    delta_monthly_cost: float
    delta_pct: float
    changes: list[ChangeImpactOut]
    months: list[MonthImpactOut]
    verdict: str
    tips: list[str]


# ------------------------------------------------------------------
# Volt assistant

class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=4000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(
        ...,
        min_length=1,
        max_length=30,
    )
    context: dict[str, Any] | None = None


class ChatResponse(BaseModel):
    reply: str
    engine: Literal["claude", "offline"]
    tools_used: list[str] = Field(default_factory=list)

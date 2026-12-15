
"""Endpoints for bill upload/OCR, bill-history analysis, the appliance
add/remove simulator and the Volt assistant."""
from dataclasses import asdict
from datetime import timedelta

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool

from app.api.routes import _appliance_model
from app.assistant.chat import chat
from app.bills.ai_extract import extract_with_ai
from app.bills.ocr import OcrUnavailableError, detect_kind, extract_text
from app.bills.parser import parse_bill_text, parse_invoice_text
from app.bills.tariff import SUPPORTED_TARIFFS, estimate_domestic_bill
from app.core.llm import llm_available
from app.ml.bill_trend import (
    BillReading,
    analyse,
    forecast_billing_cycles,
    generate_advice,
    optimal_target,
)
from app.optimization.scenario import ApplianceChange, simulate
from app.schemas.bills import (
    BillAnalysisRequest,
    BillAnalysisResponse,
    BillingCycleForecastOut,
    BillUploadResponse,
    BillUploadResult,
    ChatRequest,
    ChatResponse,
    ManualBillHistoryRequest,
    ScenarioRequest,
    ScenarioResponse,
    TariffEstimateOut,
)

router = APIRouter()

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 12


def _process_file(
    data: bytes,
    filename: str,
    content_type: str | None,
) -> BillUploadResult:
    kind = detect_kind(filename, content_type)

    if kind == "unknown":
        return BillUploadResult(
            filename=filename,
            method="none",
            readings=[],
            error="Unsupported file type — use PDF, PNG, JPG or WEBP.",
        )

    method = "none"
    confidence = None
    preview = ""
    readings = []
    invoice_data = None
    ocr_error = None

    try:
        ocr = extract_text(data, filename, content_type)

        method = ocr.method
        confidence = ocr.confidence
        preview = ocr.text[:1500]

        readings = parse_bill_text(
            ocr.text,
            source=ocr.method,
        )

        invoice_data = parse_invoice_text(ocr.text)

    except OcrUnavailableError as exc:
        ocr_error = str(exc)

    except Exception as exc:
        ocr_error = f"Couldn't read this file: {exc}"

    incomplete = (
        not readings
        or any(
            r.units_kwh is None or r.period_end is None
            for r in readings
        )
    )

    if incomplete and llm_available():
        media = (
            "application/pdf"
            if kind == "pdf"
            else (content_type or "image/jpeg")
        )

        try:
            ai = extract_with_ai(data, media)

            if ai and sum(
                r.units_kwh is not None for r in ai
            ) >= sum(
                r.units_kwh is not None for r in readings
            ):
                readings = ai
                method = "ai_vision"
                ocr_error = None

        except Exception:
            pass

    return BillUploadResult(
        filename=filename,
        method=method,
        ocr_confidence=confidence,
        readings=[r.to_dict() for r in readings],
        invoice=invoice_data,
        raw_text_preview=preview,
        error=ocr_error if not readings else None,
    )


# ------------------------------------------------------------------
# Bill upload

@router.post(
    "/bills/upload",
    response_model=BillUploadResponse,
)
async def upload_bills(files: list[UploadFile] = File(...)):
    """OCR one or more past bills into editable readings and
    detailed invoice information. Nothing is stored server-side."""

    if len(files) > MAX_FILES:
        raise HTTPException(
            400,
            f"Upload at most {MAX_FILES} files at a time.",
        )

    results = []

    for f in files:
        data = await f.read()

        if len(data) > MAX_FILE_BYTES:
            results.append(
                BillUploadResult(
                    filename=f.filename or "file",
                    method="none",
                    readings=[],
                    error="File larger than 10 MB.",
                )
            )
            continue

        results.append(
            await run_in_threadpool(
                _process_file,
                data,
                f.filename or "file",
                f.content_type,
            )
        )

    return BillUploadResponse(
        files=results,
        ai_vision_used=any(
            r.method == "ai_vision" for r in results
        ),
    )


# ------------------------------------------------------------------
# Manual historical billing

@router.post("/bills/manual-history")
def submit_manual_bill_history(
    payload: ManualBillHistoryRequest,
):
    """Validate and normalize manually entered historical bills.

    Converts billing periods into the existing BillAnalysisRequest
    reading format. No data is permanently stored.
    """

    entries = sorted(
        payload.entries,
        key=lambda entry: entry.period_start,
    )

    # Prevent overlapping billing periods.
    for previous, current in zip(entries, entries[1:]):
        if current.period_start <= previous.period_end:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Billing periods must not overlap. "
                    f"Check the periods ending {previous.period_end} "
                    f"and starting {current.period_start}."
                ),
            )

    readings = []

    for entry in entries:
        period_days = (
            entry.period_end - entry.period_start
        ).days + 1

        readings.append(
            {
                "period_end": entry.period_end.isoformat(),
                "period_days": period_days,
                "units_kwh": entry.units_kwh,
                "amount_inr": entry.amount_inr,
            }
        )

    return {
        "readings": readings,
        "tariff_category": payload.tariff_category,
        "entries_received": len(readings),
        "message": (
            "Manual billing history validated and normalized. "
            "No data has been permanently stored."
        ),
    }


# ------------------------------------------------------------------
# Bill analysis

@router.post(
    "/bills/analyze",
    response_model=BillAnalysisResponse,
)
def analyze_bills(payload: BillAnalysisRequest):
    """Trend analysis, monthly forecast, billing-cycle forecast,
    historical tariff estimates and advice."""

    readings = [
        BillReading(
            r.period_end,
            r.period_days,
            r.units_kwh,
            r.amount_inr,
        )
        for r in payload.readings
    ]

    try:
        a = analyse(
            readings,
            payload.horizon_months,
        )

        cycle_forecasts = forecast_billing_cycles(
            readings=readings,
            tariff_category=payload.tariff_category,
            horizon_cycles=3,
        )

    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    # --------------------------------------------------------------
    # Historical tariff estimates

    tariff_estimates = []
    analysis_notes = list(a.notes)

    tariff_category = (
        payload.tariff_category.strip().upper()
        if payload.tariff_category
        else None
    )

    if not tariff_category:
        analysis_notes.append(
            "Historical tariff estimates were not generated "
            "because no tariff category was provided."
        )

    elif tariff_category not in SUPPORTED_TARIFFS:
        analysis_notes.append(
            f"Historical tariff estimates are unavailable for "
            f"'{payload.tariff_category}'. Supported categories: "
            f"{', '.join(sorted(SUPPORTED_TARIFFS))}."
        )

    else:
        for reading in payload.readings:
            period_start = (
                reading.period_end
                - timedelta(days=reading.period_days - 1)
            )

            bill_issued_date = (
                reading.bill_issued_date or reading.period_end
            )

            try:
                estimate = estimate_domestic_bill(
                    units_kwh=reading.units_kwh,
                    period_start=period_start,
                    period_end=reading.period_end,
                    tariff_category=tariff_category,
                    bill_issued_date=bill_issued_date,
                )

                tariff_estimates.append(
                    TariffEstimateOut(
                        period_start=period_start,
                        period_end=reading.period_end,
                        bill_issued_date=bill_issued_date,
                        **estimate,
                    )
                )

            except ValueError as exc:
                analysis_notes.append(
                    f"Historical tariff estimate could not be "
                    f"generated for the period ending "
                    f"{reading.period_end}: {exc}"
                )

    # --------------------------------------------------------------
    # Existing target calculation

    base_for_target = (
        a.forecast[0].kwh
        if a.forecast
        else a.avg_monthly_kwh
    )

    # --------------------------------------------------------------
    # Convert upcoming billing-cycle forecasts into API models

    billing_cycle_forecast = [
        BillingCycleForecastOut(**cycle)
        for cycle in cycle_forecasts
    ]

    return BillAnalysisResponse(
        history=[asdict(p) for p in a.history],
        forecast=[asdict(p) for p in a.forecast],
        model_used=a.model_used,
        model_scores=a.model_scores,
        trend_pct_per_month=a.trend_pct_per_month,
        trend_direction=a.trend_direction,
        avg_monthly_kwh=a.avg_monthly_kwh,
        avg_monthly_cost=a.avg_monthly_cost,
        baseload_kwh_per_day=a.baseload_kwh_per_day,
        peak_month=a.peak_month,
        low_month=a.low_month,
        billing_cycle_days=a.billing_cycle_days,
        advice=generate_advice(a),
        optimal_target=optimal_target(base_for_target),
        tariff_estimates=tariff_estimates,
        billing_cycle_forecast=billing_cycle_forecast,
        notes=analysis_notes,
    )


# ------------------------------------------------------------------
# Appliance scenario

@router.post(
    "/scenario",
    response_model=ScenarioResponse,
)
def appliance_scenario(payload: ScenarioRequest):
    """Monthly kWh / bill impact of adding or removing appliances."""

    changes = [
        ApplianceChange(
            c.action,
            c.category,
            c.quantity,
            c.hours_per_day,
            c.specs,
        )
        for c in payload.changes
    ]

    try:
        r = simulate(
            changes,
            _appliance_model,
            baseline_monthly_kwh=payload.baseline_monthly_kwh,
            baseline_months=payload.baseline_months,
        )

    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    return ScenarioResponse(**asdict(r))


# ------------------------------------------------------------------
# Volt assistant

@router.post(
    "/chat",
    response_model=ChatResponse,
)
async def assistant_chat(payload: ChatRequest):
    if payload.messages[-1].role != "user":
        raise HTTPException(
            400,
            "The last message must be from the user.",
        )

    msgs = [
        m.model_dump()
        for m in payload.messages
    ]

    return await run_in_threadpool(
        chat,
        msgs,
        payload.context,
        _appliance_model,
    )


@router.get("/assistant/status")
def assistant_status():
    return {
        "llm_enabled": llm_available(),
    }


"""Electricity bill text parsing for WattWise.

Supports:
- Basic electricity bill readings.
- Detailed TNPDCL/TANGEDCO invoice extraction.
- TNPDCL tabular meter-reading extraction.
- Typed or handwritten multi-period reading logs.

Unknown invoice values remain None. Blank charges are never assumed to be zero.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any


MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11,
    "dec": 12,
}

MONTH_RE = r"(jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*\.?"
NUM = r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?"
DATE_NUMERIC = r"\b(\d{1,2})[\-/.](\d{1,2})[\-/.](\d{2,4})\b"
DATE_TEXT = rf"\b(\d{{1,2}})?\s*{MONTH_RE}[\s,\-/']*(\d{{2,4}})\b"

UNITS_PATTERNS = [
    rf"(?:units?\s*consumed|consumption|consumed\s*units?|total\s*units?|net\s*units?|units?\s*used|energy\s*consumed)\s*(?:\(?\s*kwh\s*\)?)?\s*[:\-=]?\s*{NUM}",
    rf"{NUM}\s*(?:kwh|units?)\b",
]

AMOUNT_PATTERNS = [
    rf"(?:net\s*payable\s*amount|net\s*amount|bill\s*amount|amount\s*payable|total\s*amount|amount\s*due|cc\s*charges|current\s*charges|amount)\s*(?:\(?\s*(?:rs|inr|₹)\.?\s*\)?)?\s*[:\-=]?\s*(?:rs\.?|inr|₹)?\s*{NUM}",
    rf"(?:rs\.?|inr|₹)\s*{NUM}",
]

PREV_READING = rf"(?:previous|prev\.?|old|last|initial)\s*(?:meter\s*)?reading\s*[:\-=]?\s*{NUM}"
CURR_READING = rf"(?:present|current|curr\.?|new|final)\s*(?:meter\s*)?reading\s*[:\-=]?\s*{NUM}"

TNEB_MARKERS = (
    "tneb", "tangedco", "tnpdcl", "tamil nadu", "tamilnadu",
    "bi-monthly", "bimonthly",
)


@dataclass
class ParsedReading:
    period_end: str | None
    period_days: int
    units_kwh: float | None
    amount_inr: float | None = None
    previous_reading: float | None = None
    current_reading: float | None = None
    confidence: float = 0.0
    source: str = "ocr"
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _to_float(whole: str, frac: str | None) -> float:
    value = float(whole.replace(",", ""))
    if frac:
        value += float(f"0.{frac}")
    return value


def _normalise(text: str) -> str:
    text = text.replace("|", " ")
    text = re.sub(r"(?<=\d)[Oo](?=\d)", "0", text)
    text = re.sub(r"(?<=\d)[lI](?=\d)", "1", text)
    return text


def _year(value: str) -> int:
    number = int(value)
    return number + 2000 if number < 100 else number


def _parse_date(value: str | None) -> str | None:
    if not value:
        return None

    value = value.strip()
    for fmt in (
        "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y",
        "%d/%m/%y", "%d-%m-%y", "%d.%m.%y",
    ):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass

    return None


def _parse_dates(text: str) -> list[date]:
    found: list[date] = []

    for day, month, year in re.findall(DATE_NUMERIC, text):
        try:
            found.append(date(_year(year), int(month), int(day)))
        except ValueError:
            continue

    for day, month_text, year in re.findall(
        DATE_TEXT, text, flags=re.IGNORECASE
    ):
        month = MONTHS.get(
            month_text.lower()[:4]
            if month_text.lower().startswith("sept")
            else month_text.lower()[:3]
        )
        if not month:
            continue
        try:
            found.append(
                date(_year(year), month, int(day) if day else 28)
            )
        except ValueError:
            continue

    today = date.today()
    return [
        value for value in found
        if date(2000, 1, 1) <= value <= today + timedelta(days=60)
    ]


def _first_number(
    patterns: list[str],
    text: str,
    lower: float,
    upper: float,
) -> tuple[float | None, int]:
    for index, pattern in enumerate(patterns):
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            groups = list(match.groups())
            value = _to_float(groups[-2], groups[-1])
            if lower <= value <= upper:
                return value, index
    return None, -1


def _default_period_days(text_lower: str) -> int:
    return 60 if any(marker in text_lower for marker in TNEB_MARKERS) else 30


def _find_value(
    text: str,
    patterns: list[str],
    flags: int = re.IGNORECASE | re.MULTILINE,
) -> str | None:
    for pattern in patterns:
        match = re.search(pattern, text, flags)
        if match:
            value = match.group(1).strip(" \t:;-")
            return value or None
    return None


def _find_number(text: str, patterns: list[str]) -> float | None:
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE | re.MULTILINE)
        if match:
            try:
                return _to_float(match.group(1), match.group(2))
            except (ValueError, IndexError):
                continue
    return None


def _period_from_text(text: str) -> tuple[str | None, str | None]:
    patterns = [
        r"Bill\s*Period\s*[:\-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\s*[-–to]+\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
        r"Billing\s*Period\s*[:\-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\s*[-–to]+\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return _parse_date(match.group(1)), _parse_date(match.group(2))
    return None, None


def _charge_value(text: str, label: str) -> float | None:
    escaped = re.escape(label).replace(r"\ ", r"\s*")
    pattern = (
        rf"{escaped}\s*[:\-]?\s*"
        rf"(?:Rs\.?|INR|₹)?\s*"
        rf"(-?\s*{NUM})"
    )
    match = re.search(pattern, text, re.IGNORECASE)
    if not match:
        return None

    raw = match.group(1).replace(" ", "")
    number_match = re.search(NUM, raw)
    if not number_match:
        return None

    value = _to_float(number_match.group(1), number_match.group(2))
    return -value if raw.startswith("-") else value


def _parse_tnpdcl_meter_table(text: str) -> dict[str, Any] | None:
    """Extract the TNPDCL READING and DATE table rows."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]

    reading_index = next(
        (
            i for i, line in enumerate(lines)
            if re.match(r"^READING\b", line, re.IGNORECASE)
        ),
        None,
    )

    if reading_index is None:
        return None

    def numeric_values(value: str) -> list[float]:
        matches = re.findall(
            r"(?<![A-Za-z])\d[\d,]*(?:\.\d+)?",
            value,
        )
        return [float(item.replace(",", "")) for item in matches]

    reading_values = numeric_values(
        re.sub(
            r"^READING\b",
            "",
            lines[reading_index],
            flags=re.IGNORECASE,
        )
    )

    cursor = reading_index + 1

    while len(reading_values) < 4 and cursor < len(lines):
        if re.match(r"^DATE\b", lines[cursor], re.IGNORECASE):
            break
        reading_values.extend(numeric_values(lines[cursor]))
        cursor += 1

    if len(reading_values) < 4:
        return None

    # TNPDCL column order:
    # Final, Initial, MF, Consumption, Max Demand,
    # Max Demand with MF, Power Factor.
    final_reading = reading_values[0]
    initial_reading = reading_values[1]
    multiplier = reading_values[2]
    consumption = reading_values[3]

    maximum_demand = (
        reading_values[4] if len(reading_values) > 4 else None
    )
    power_factor = (
        reading_values[6] if len(reading_values) > 6 else None
    )

    date_line = next(
        (
            line for line in lines[reading_index + 1:]
            if re.match(r"^DATE\b", line, re.IGNORECASE)
        ),
        "",
    )

    dates = re.findall(DATE_NUMERIC, date_line)
    period_end = None
    period_start = None

    if len(dates) >= 2:
        final_day, final_month, final_year = dates[0]
        initial_day, initial_month, initial_year = dates[1]

        period_end = _parse_date(
            f"{final_day}/{final_month}/{final_year}"
        )
        period_start = _parse_date(
            f"{initial_day}/{initial_month}/{initial_year}"
        )

    meter_difference = round(
        (final_reading - initial_reading) * multiplier,
        2,
    )

    return {
        "previous_reading": initial_reading,
        "current_reading": final_reading,
        "multiplying_factor": multiplier,
        "consumption_kwh": consumption,
        "calculated_consumption_kwh": meter_difference,
        "maximum_demand": maximum_demand,
        "power_factor": power_factor,
        "period_start": period_start,
        "period_end": period_end,
    }


def parse_multi_month_log(text: str) -> list[ParsedReading]:
    """Parse typed logs containing one month and unit value per line."""
    readings: list[ParsedReading] = []
    line_re = re.compile(
        rf"{MONTH_RE}[\s,\-/']*(\d{{2,4}})?",
        re.IGNORECASE,
    )

    for raw in text.splitlines():
        line = raw.strip()
        match = line_re.search(line)
        if not match:
            continue

        rest = line[match.end():]
        units, _ = _first_number(UNITS_PATTERNS, rest, 1, 20000)

        if units is None:
            bare = re.search(r"\b(\d{2,5})(?:\.\d+)?\b", rest)
            units = float(bare.group(1)) if bare else None

        if units is None:
            continue

        amount, _ = _first_number(AMOUNT_PATTERNS, rest, 1, 500000)
        month_text = match.group(1).lower()
        month = MONTHS.get(month_text[:3]) or 1
        year = (
            _year(match.group(2))
            if match.group(2)
            else date.today().year
        )

        next_month = date(
            year + (month == 12),
            month % 12 + 1,
            1,
        )

        readings.append(
            ParsedReading(
                period_end=(next_month - timedelta(days=1)).isoformat(),
                period_days=30,
                units_kwh=units,
                amount_inr=amount if amount != units else None,
                confidence=0.6,
                notes=[f"Parsed from line: '{line[:60]}'"],
            )
        )

    return readings


def parse_single_bill(text: str, source: str = "ocr") -> ParsedReading:
    """Extract core bill fields, including TNPDCL tabular readings."""
    text_lower = text.lower()
    notes: list[str] = []

    tnpdcl = _parse_tnpdcl_meter_table(text)

    if tnpdcl:
        previous = tnpdcl["previous_reading"]
        current = tnpdcl["current_reading"]
        units = tnpdcl["consumption_kwh"]
        meter_difference = tnpdcl["calculated_consumption_kwh"]

        if abs(units - meter_difference) > max(2, units * 0.02):
            notes.append(
                f"Recorded consumption ({units:g}) differs from "
                f"meter difference ({meter_difference:g}); "
                "using the meter difference."
            )
            units = meter_difference

        confidence = 0.98
        period_start = tnpdcl["period_start"]
        period_end = tnpdcl["period_end"]

    else:
        previous, _ = _first_number(
            [PREV_READING], text, 0, 10_000_000
        )
        current, _ = _first_number(
            [CURR_READING], text, 0, 10_000_000
        )
        units, units_index = _first_number(
            UNITS_PATTERNS, text, 1, 20000
        )
        confidence = {0: 0.9, 1: 0.55}.get(units_index, 0.0)

        if previous is not None and current is not None and current >= previous:
            difference = current - previous
            if units is None or abs(difference - units) / max(units, 1) > 0.05:
                if units is not None:
                    notes.append(
                        f"Units field ({units:g}) differs from meter "
                        f"difference ({difference:g}); using meter difference."
                    )
                units = difference
            confidence = 0.95

        period_start, period_end = _period_from_text(text)

    amount, _ = _first_number(
        AMOUNT_PATTERNS, text, 1, 500000
    )

    if amount is not None and units is not None and amount == units:
        amount = None

    period_days = _default_period_days(text_lower)

    if period_start and period_end:
        start_date = date.fromisoformat(period_start)
        end_date = date.fromisoformat(period_end)
        period_days = (end_date - start_date).days

    else:
        dates = sorted(set(_parse_dates(text)))
        if dates:
            period_end = dates[-1].isoformat()
            if len(dates) >= 2:
                span = (dates[-1] - dates[-2]).days
                if 20 <= span <= 92:
                    period_days = span
        else:
            notes.append(
                "No bill date found — please set the billing date."
            )

    if units is None:
        notes.append(
            "Couldn't find units consumed — please type it in."
        )

    return ParsedReading(
        period_end=period_end,
        period_days=max(period_days, 1),
        units_kwh=units,
        amount_inr=amount,
        previous_reading=previous,
        current_reading=current,
        confidence=round(confidence, 2),
        source=source,
        notes=notes,
    )


def parse_bill_text(
    text: str,
    source: str = "ocr",
) -> list[ParsedReading]:
    """Backward-compatible parser used by the existing upload endpoint."""
    text = _normalise(text)
    multi = parse_multi_month_log(text)

    has_bill_labels = re.search(
        r"units?\s*consumed|meter\s*reading|amount\s*payable|net\s*amount",
        text,
        re.IGNORECASE,
    )

    if len(multi) >= 2 and not has_bill_labels:
        for reading in multi:
            reading.source = source
        return multi

    return [parse_single_bill(text, source)]


def parse_invoice_text(text: str) -> dict[str, Any]:
    """Extract a detailed TNPDCL-style invoice into a structured dictionary."""
    text = _normalise(text)
    period_start, period_end = _period_from_text(text)

    invoice_date = _find_value(
        text,
        [
            r"Invoice\s*Date\s*[:\-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
            r"Date\s*of\s*Invoice\s*[:\-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
        ],
    )

    due_date = _find_value(
        text,
        [
            r"Due\s*Date\s*[:\-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
            r"Pay\s*Before\s*[:\-]?\s*(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
        ],
    )

    tnpdcl = _parse_tnpdcl_meter_table(text)

    previous = (
        tnpdcl["previous_reading"]
        if tnpdcl else _find_number(
            text,
            [
                rf"(?:Initial|Previous)\s*(?:Meter\s*)?Reading\s*[:\-]?\s*{NUM}",
            ],
        )
    )

    current = (
        tnpdcl["current_reading"]
        if tnpdcl else _find_number(
            text,
            [
                rf"(?:Final|Present|Current)\s*(?:Meter\s*)?Reading\s*[:\-]?\s*{NUM}",
            ],
        )
    )

    multiplier = (
        tnpdcl["multiplying_factor"]
        if tnpdcl else _find_number(
            text,
            [
                rf"(?:MF|Multiplying\s*Factor)\s*[:\-]?\s*{NUM}",
            ],
        )
    )

    units = (
        tnpdcl["consumption_kwh"]
        if tnpdcl else _find_number(
            text,
            [
                rf"Consumption\s*(?:after\s*MF(?:\s*&\s*DT\s*Loss)?)?\s*[:\-]?\s*{NUM}",
                rf"Units?\s*Consumed\s*[:\-]?\s*{NUM}",
            ],
        )
    )

    meter_difference = None
    if tnpdcl:
        meter_difference = tnpdcl["calculated_consumption_kwh"]
    elif previous is not None and current is not None:
        meter_difference = round(
            (current - previous) * (
                multiplier if multiplier is not None else 1
            ),
            2,
        )

    if tnpdcl:
        period_start = tnpdcl["period_start"] or period_start
        period_end = tnpdcl["period_end"] or period_end

    validation_notes: list[str] = []

    if units is not None and meter_difference is not None:
        if abs(units - meter_difference) > max(2, units * 0.02):
            validation_notes.append(
                "Recorded consumption does not match the meter-reading "
                "difference multiplied by MF. Please verify the invoice."
            )

    charges = {
        "energy_charges": _charge_value(text, "Energy Charges"),
        "fixed_charges": _charge_value(text, "Fixed Charges"),
        "welding_surcharge": _charge_value(text, "Welding Surcharge"),
        "excess_md_charges": _charge_value(text, "Excess MD Charges"),
        "lpf_penalty": _charge_value(text, "Penalty for LPF"),
        "network_charges": _charge_value(text, "Network Charges"),
        "electricity_tax": _charge_value(text, "Electricity Tax"),
        "tcs_tds": _charge_value(text, "TCS/TDS"),
        "other_charges": _charge_value(text, "Other Charges"),
        "asd_demand": _charge_value(text, "ASD Demand"),
        "old_arrears": _charge_value(text, "Old Arrears"),
        "advance_cc_adjustment": _charge_value(
            text, "Advance CC adjustment"
        ),
        "refund_of_security_deposit": _charge_value(
            text, "Refund of SD"
        ),
        "round_off": _charge_value(text, "Round off"),
    }

    subsidy = _charge_value(text, "Govt Subsidy")
    if subsidy is None:
        subsidy = _charge_value(text, "Government Subsidy")

    net_payable = _charge_value(text, "Net Payable Amount")
    if net_payable is None:
        net_payable = _charge_value(text, "Net Amount Payable")

    security_deposit = {
        "opening_balance": _charge_value(
            text, "Balance as on 01-04-2025"
        ),
        "collected_during_year": _charge_value(
            text, "Collected during year 2025-2026"
        ),
        "interest_credited": _charge_value(text, "Interest credited"),
        "refund_made": _charge_value(text, "Refund made"),
        "collected_after_year_end": _charge_value(
            text, "Collected after 31-3-2026"
        ),
        "closing_balance": _charge_value(
            text, "Total as on 14/12/2026"
        ),
        "minimum_consumer_deposit": _charge_value(
            text, "MCD as of"
        ),
    }

    advance_cc = {
        "opening_balance": _charge_value(
            text, "Balance as of 17/07/2026"
        ),
        "collection_during_period": _charge_value(
            text, "Collection during period"
        ),
        "interest_allowed": _charge_value(text, "Interest allowed"),
        "adjusted_including_this_bill": _charge_value(
            text, "Adjusted including this bill"
        ),
        "closing_balance": _charge_value(
            text, "Balance as of 18/09/2026"
        ),
    }

    return {
        "issuer": _find_value(
            text,
            [
                r"(TAMIL\s*NADU\s*POWER\s*DISTRIBUTION\s*CORPORATION\s*LIMITED)",
                r"(TANGEDCO)",
                r"(TNPDCL)",
            ],
        ),
        "consumer_name": _find_value(
            text,
            [
                r"Consumer\s*Name\s*[:\-]?\s*(.+)",
                r"Name\s*of\s*the\s*Consumer\s*[:\-]?\s*(.+)",
            ],
        ),
        "service_connection_number": _find_value(
            text,
            [
                r"Service\s*Connection\s*(?:Number|No\.?)?\s*[:\-]?\s*([A-Z0-9-]+)",
                r"Service\s*No\.?\s*[:\-]?\s*([A-Z0-9-]+)",
            ],
        ),
        "invoice_number": _find_value(
            text,
            [
                r"Invoice\s*No\.?\s*[:\-]?\s*([A-Z0-9/-]+)",
            ],
        ),
        "invoice_date": _parse_date(invoice_date),
        "billing_month": _find_value(
            text,
            [r"for\s*month\s*([A-Za-z]+\s+\d{4})"],
        ),
        "tariff": _find_value(
            text,
            [r"Tariff\s*(?:Applied)?\s*[:\-]?\s*([A-Z0-9]+)"],
        ),
        "sanctioned_load_kw": _find_number(
            text,
            [rf"Sanctioned\s*Load\s*[:\-]?\s*{NUM}"],
        ),
        "distribution": _find_value(
            text,
            [r"Distribution\s*[:\-]?\s*(.+)"],
        ),
        "section": _find_value(
            text,
            [r"Section\s*[:\-]?\s*(.+)"],
        ),
        "circle": _find_value(
            text,
            [r"Circle\s*[:\-]?\s*(.+)"],
        ),
        "phase": _find_value(
            text,
            [r"Phase\s*[:\-]?\s*(\w+(?:\s*phase)?)"],
        ),
        "consumer_address": _find_value(
            text,
            [r"Consumer\s*Address\s*[:\-]?\s*(.+)"],
        ),
        "meter_number": _find_value(
            text,
            [r"Meter\s*(?:No\.?|Number)\s*[:\-]?\s*([A-Z0-9-]+)"],
        ),
        "supply_type": _find_value(
            text,
            [r"Supply\s*Type\s*[:\-]?\s*(\w+)"],
        ),
        "billing_cycle": _find_value(
            text,
            [r"Billing\s*Cycle\s*[:\-]?\s*([A-Za-z-]+)"],
        ),
        "bill_period_start": period_start,
        "bill_period_end": period_end,
        "due_date": _parse_date(due_date),
        "solar_rts": _find_value(
            text, [r"Solar\s*RTS\s*[:\-]?\s*(YES|NO)"]
        ),
        "reverse_charge": _find_value(
            text, [r"Reverse\s*Charge\s*[:\-]?\s*(YES|NO)"]
        ),
        "welding": _find_value(
            text, [r"Welding\s*[:\-]?\s*(YES|NO)"]
        ),
        "ct_type": _find_value(
            text, [r"CT\s*/?\s*Non-CT\s*[:\-]?\s*(.+)"]
        ),
        "meter_readings": {
            "initial": previous,
            "final": current,
            "multiplying_factor": multiplier,
            "consumption_kwh": units,
            "calculated_consumption_kwh": meter_difference,
            "maximum_demand": (
                tnpdcl["maximum_demand"]
                if tnpdcl else _find_number(
                    text,
                    [
                        rf"Max(?:imum)?\s*Demand\s*(?:Recorded)?\s*[:\-]?\s*{NUM}"
                    ],
                )
            ),
            "power_factor": (
                tnpdcl["power_factor"]
                if tnpdcl else _find_number(
                    text,
                    [
                        rf"Power\s*Factor\s*(?:Recorded)?\s*[:\-]?\s*{NUM}"
                    ],
                )
            ),
        },
        "charges": charges,
        "government_subsidy": subsidy,
        "net_payable_amount": net_payable,
        "amount_in_words": _find_value(
            text,
            [r"Amount\s*in\s*words\s*[:\-]?\s*(.+)"],
        ),
        "security_deposit": security_deposit,
        "advance_cc_account": advance_cc,
        "validation_notes": validation_notes,
    }


def parse_iso(value: str) -> date:
    return datetime.fromisoformat(value).date()

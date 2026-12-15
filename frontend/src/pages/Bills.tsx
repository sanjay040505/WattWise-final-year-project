
import { useRef, useState, type DragEvent } from "react";
import { Link } from "react-router-dom";
import {
  analyzeBills,
  uploadBills,
  type BillReadingInput,
  type BillUploadResult,
  type DetailedInvoice,
  type BillingCycleForecast,
  type TariffEstimate,
} from "../api/client";
import { BillTrendChart } from "../components/BillTrendChart";
import { monthLabel } from "../utils/format";
import { useInsights } from "../context/InsightsContext";

interface Row extends BillReadingInput {
  id: number;
  period_start: string;
  source: string;
  confidence: number | null;
  notes: string[];
}

const MODEL_NAMES: Record<string, string> = {
  naive: "Naive (last value)",
  seasonal_naive: "Seasonal naive (TN index)",
  holt: "Damped Holt smoothing",
  ridge: "Ridge regression (trend + season)",
};

const SOURCE_LABEL: Record<string, string> = {
  pdf_text_layer: "PDF text",
  ocr: "OCR",
  ai_vision: "AI vision",
  manual: "Manual",
  sample: "Sample",
};

const TARIFF_OPTIONS = [
  { value: "", label: "Not specified" },
  { value: "LA1A", label: "LA1A — Domestic" },
  { value: "LT-IA", label: "LT-IA — Domestic" },
];

let nextId = 1;

function dateString(date: Date): string {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function daysBetweenInclusive(start: string, end: string): number {
  if (!start || !end) return 0;
  const a = new Date(`${start}T00:00:00`);
  const b = new Date(`${end}T00:00:00`);
  return Math.round((b.getTime() - a.getTime()) / 86400000) + 1;
}

function subtractDays(date: string, days: number): string {
  const d = new Date(`${date}T00:00:00`);
  d.setDate(d.getDate() - days);
  return dateString(d);
}

function money(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return "Not available";
  return `₹${value.toLocaleString("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function number(value: number | null | undefined, digits = 0): string {
  if (value == null || !Number.isFinite(value)) return "Not available";
  return value.toLocaleString("en-IN", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function readableDate(value: string | null | undefined): string {
  if (!value) return "Not available";
  const date = new Date(`${value.slice(0, 10)}T00:00:00`);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString("en-IN", {
    day: "2-digit",
    month: "short",
    year: "numeric",
  });
}

function sampleRows(): Row[] {
  const data: [string, number, number][] = [
    ["2025-11-14", 410, 1508],
    ["2026-01-13", 352, 1146],
    ["2026-03-14", 398, 1418],
    ["2026-05-13", 612, 3001],
    ["2026-07-14", 548, 2486],
    ["2026-09-12", 470, 1883],
  ];

  return data.map(([date, units, amount]) => ({
    id: nextId++,
    period_end: date,
    period_start: subtractDays(date, 59),
    period_days: 60,
    units_kwh: units,
    amount_inr: amount,
    source: "sample",
    confidence: null,
    notes: [],
  }));
}

function blankRow(): Row {
  const end = dateString(new Date());
  const start = subtractDays(end, 59);

  return {
    id: nextId++,
    period_end: end,
    period_start: start,
    period_days: 60,
    units_kwh: 0,
    amount_inr: null,
    source: "manual",
    confidence: null,
    notes: [],
  };
}

function updatePeriod(row: Row, patch: Partial<Row>): Partial<Row> {
  const next = { ...row, ...patch };

  if (patch.period_start || patch.period_end) {
    next.period_days = daysBetweenInclusive(
      next.period_start,
      next.period_end
    );
  }

  return {
    ...patch,
    ...(patch.period_start || patch.period_end
      ? { period_days: next.period_days }
      : {}),
  };
}

function InvoiceField({
  label,
  value,
}: {
  label: string;
  value: string | number | null | undefined;
}) {
  return (
    <div className="invoice-field">
      <span className="stat-label">{label}</span>
      <strong>{value == null || value === "" ? "Not available" : value}</strong>
    </div>
  );
}

function ChargeRow({
  label,
  value,
}: {
  label: string;
  value: number | null | undefined;
}) {
  return (
    <div className="invoice-charge-row">
      <span>{label}</span>
      <strong>{money(value)}</strong>
    </div>
  );
}

function InvoiceCard({ invoice }: { invoice: DetailedInvoice }) {
  const meter = invoice.meter_readings;
  const charges = invoice.charges;
  const deposit = invoice.security_deposit;
  const advance = invoice.advance_cc_account;

  return (
    <details className="invoice-details">
      <summary>
        <span>
          <strong>Detailed invoice information</strong>
          <small>
            {invoice.issuer || "Electricity invoice"}
            {invoice.invoice_number ? ` · ${invoice.invoice_number}` : ""}
          </small>
        </span>
        <span className="muted">View details</span>
      </summary>

      <div className="invoice-content">
        <h3>Consumer and connection</h3>
        <div className="invoice-field-grid">
          <InvoiceField label="Consumer" value={invoice.consumer_name} />
          <InvoiceField label="Service connection" value={invoice.service_connection_number} />
          <InvoiceField label="Invoice number" value={invoice.invoice_number} />
          <InvoiceField label="Invoice date" value={readableDate(invoice.invoice_date)} />
          <InvoiceField label="Billing month" value={invoice.billing_month} />
          <InvoiceField label="Tariff" value={invoice.tariff} />
          <InvoiceField label="Sanctioned load" value={invoice.sanctioned_load_kw == null ? null : `${invoice.sanctioned_load_kw} kW`} />
          <InvoiceField label="Phase" value={invoice.phase} />
          <InvoiceField label="Circle" value={invoice.circle} />
          <InvoiceField label="Section" value={invoice.section} />
          <InvoiceField label="Distribution" value={invoice.distribution} />
          <InvoiceField label="Meter number" value={invoice.meter_number} />
          <InvoiceField label="Billing cycle" value={invoice.billing_cycle} />
          <InvoiceField label="Due date" value={readableDate(invoice.due_date)} />
        </div>

        <h3>Billing period and meter readings</h3>
        <div className="invoice-field-grid">
          <InvoiceField label="Period start" value={readableDate(invoice.bill_period_start)} />
          <InvoiceField label="Period end" value={readableDate(invoice.bill_period_end)} />
          <InvoiceField label="Initial reading" value={meter.initial} />
          <InvoiceField label="Final reading" value={meter.final} />
          <InvoiceField label="Multiplying factor" value={meter.multiplying_factor} />
          <InvoiceField label="Recorded consumption" value={meter.consumption_kwh == null ? null : `${meter.consumption_kwh} kWh`} />
          <InvoiceField label="Calculated consumption" value={meter.calculated_consumption_kwh == null ? null : `${meter.calculated_consumption_kwh} kWh`} />
          <InvoiceField label="Maximum demand" value={meter.maximum_demand} />
          <InvoiceField label="Power factor" value={meter.power_factor} />
        </div>

        <h3>Invoice charges</h3>
        <div className="invoice-charge-list">
          <ChargeRow label="Energy charges" value={charges.energy_charges} />
          <ChargeRow label="Fixed charges" value={charges.fixed_charges} />
          <ChargeRow label="Welding surcharge" value={charges.welding_surcharge} />
          <ChargeRow label="Excess maximum demand" value={charges.excess_md_charges} />
          <ChargeRow label="LPF penalty" value={charges.lpf_penalty} />
          <ChargeRow label="Network charges" value={charges.network_charges} />
          <ChargeRow label="Electricity tax" value={charges.electricity_tax} />
          <ChargeRow label="TCS / TDS" value={charges.tcs_tds} />
          <ChargeRow label="Other charges" value={charges.other_charges} />
          <ChargeRow label="ASD demand" value={charges.asd_demand} />
          <ChargeRow label="Old arrears" value={charges.old_arrears} />
          <ChargeRow label="Advance CC adjustment" value={charges.advance_cc_adjustment} />
          <ChargeRow label="Security deposit refund" value={charges.refund_of_security_deposit} />
          <ChargeRow label="Round off" value={charges.round_off} />
        </div>

        <div className="invoice-total-grid">
          <div>
            <span>Government subsidy</span>
            <strong>{money(invoice.government_subsidy)}</strong>
          </div>
          <div>
            <span>Net payable amount</span>
            <strong>{money(invoice.net_payable_amount)}</strong>
          </div>
        </div>

        <h3>Security deposit</h3>
        <div className="invoice-field-grid">
          <InvoiceField label="Opening balance" value={money(deposit.opening_balance)} />
          <InvoiceField label="Collected during year" value={money(deposit.collected_during_year)} />
          <InvoiceField label="Interest credited" value={money(deposit.interest_credited)} />
          <InvoiceField label="Refund made" value={money(deposit.refund_made)} />
          <InvoiceField label="Collected after year end" value={money(deposit.collected_after_year_end)} />
          <InvoiceField label="Closing balance" value={money(deposit.closing_balance)} />
          <InvoiceField label="Minimum consumer deposit" value={money(deposit.minimum_consumer_deposit)} />
        </div>

        <h3>Advance CC account</h3>
        <div className="invoice-field-grid">
          <InvoiceField label="Opening balance" value={money(advance.opening_balance)} />
          <InvoiceField label="Collection during period" value={money(advance.collection_during_period)} />
          <InvoiceField label="Interest allowed" value={money(advance.interest_allowed)} />
          <InvoiceField label="Adjusted including this bill" value={money(advance.adjusted_including_this_bill)} />
          <InvoiceField label="Closing balance" value={money(advance.closing_balance)} />
        </div>

        {invoice.amount_in_words && (
          <p className="hint">Amount in words: {invoice.amount_in_words}</p>
        )}

        {invoice.validation_notes.length > 0 && (
          <div className="banner warn">
            <strong>Invoice validation notes</strong>
            <ul>
              {invoice.validation_notes.map((note, index) => (
                <li key={index}>{note}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </details>
  );
}

function TariffEstimateCard({ item }: { item: TariffEstimate }) {
  return (
    <div className="cycle-card">
      <div className="cycle-card-head">
        <div>
          <strong>{readableDate(item.period_start)} – {readableDate(item.period_end)}</strong>
          <span className="muted">{item.tariff_category} · {item.tariff_schedule}</span>
        </div>
        <span className={`confidence-badge ${item.confidence.toLowerCase()}`}>
          {item.confidence} confidence
        </span>
      </div>

      <div className="cycle-stat-grid">
        <div>
          <span>Consumption</span>
          <strong>{number(item.consumption_kwh)} kWh</strong>
        </div>
        <div>
          <span>Free units</span>
          <strong>{number(item.free_units)}</strong>
        </div>
        <div>
          <span>Chargeable units</span>
          <strong>{number(item.chargeable_units)}</strong>
        </div>
        <div>
          <span>Commission energy charges</span>
          <strong>{money(item.commission_energy_charges_inr)}</strong>
        </div>
        <div>
          <span>Estimated subsidy</span>
          <strong>{money(item.government_subsidy_inr)}</strong>
        </div>
        <div>
          <span>Estimated consumer energy charges</span>
          <strong>{money(item.estimated_consumer_energy_charges_inr)}</strong>
        </div>
      </div>

      {item.notes.length > 0 && (
        <ul className="parse-notes">
          {item.notes.map((note, index) => <li key={index}>{note}</li>)}
        </ul>
      )}
    </div>
  );
}

function BillingCycleCard({ cycle }: { cycle: BillingCycleForecast }) {
  return (
    <div className="cycle-card">
      <div className="cycle-card-head">
        <div>
          <span className="stat-label">Upcoming billing cycle {cycle.cycle_number}</span>
          <strong>{readableDate(cycle.period_start)} – {readableDate(cycle.period_end)}</strong>
          <span className="muted">{cycle.period_days} days</span>
        </div>
        <span className={`confidence-badge ${cycle.confidence.toLowerCase()}`}>
          {cycle.confidence} confidence
        </span>
      </div>

      <div className="cycle-main-number">
        <strong>{number(cycle.consumption_kwh)} kWh</strong>
        <span>Estimated consumption</span>
        <small>
          Forecast range: {number(cycle.lower_kwh)} – {number(cycle.upper_kwh)} kWh
        </small>
      </div>

      <div className="cycle-stat-grid">
        <div>
          <span>Tariff</span>
          <strong>{cycle.tariff_category || "Not specified"}</strong>
        </div>
        <div>
          <span>Tariff schedule</span>
          <strong>{cycle.tariff_schedule || "Not available"}</strong>
        </div>
        <div>
          <span>Free units</span>
          <strong>{number(cycle.free_units)}</strong>
        </div>
        <div>
          <span>Chargeable units</span>
          <strong>{number(cycle.chargeable_units)}</strong>
        </div>
        <div>
          <span>Commission energy charges</span>
          <strong>{money(cycle.commission_energy_charges_inr)}</strong>
        </div>
        <div>
          <span>Estimated government subsidy</span>
          <strong>{money(cycle.government_subsidy_inr)}</strong>
        </div>
        <div>
          <span>Consumer energy charges</span>
          <strong>{money(cycle.estimated_consumer_energy_charges_inr)}</strong>
        </div>
        <div>
          <span>Other charges</span>
          <strong>{money(cycle.estimated_other_charges_inr)}</strong>
        </div>
        <div>
          <span>Estimated total payable</span>
          <strong>{money(cycle.estimated_total_payable_inr)}</strong>
        </div>
      </div>

      {cycle.notes.length > 0 && (
        <ul className="parse-notes">
          {cycle.notes.map((note, index) => <li key={index}>{note}</li>)}
        </ul>
      )}
    </div>
  );
}

export function Bills() {
  const { readings, setReadings, analysis, setAnalysis } = useInsights();

  const [rows, setRows] = useState<Row[]>(() =>
    readings.map((reading) => ({
      ...reading,
      id: nextId++,
      period_start: subtractDays(
        reading.period_end,
        Math.max(0, reading.period_days - 1)
      ),
      source: "manual",
      confidence: null,
      notes: [],
    }))
  );

  const [uploading, setUploading] = useState(false);
  const [fileResults, setFileResults] = useState<BillUploadResult[]>([]);
  const [analyzing, setAnalyzing] = useState(false);
  const [horizon, setHorizon] = useState(3);
  const [tariffCategory, setTariffCategory] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [dragOver, setDragOver] = useState(false);

  const inputRef = useRef<HTMLInputElement>(null);

  async function handleFiles(list: FileList | File[]) {
    const files = Array.from(list);
    if (!files.length) return;

    setError(null);
    setUploading(true);

    try {
      const response = await uploadBills(files);
      setFileResults(response.files);

      const added: Row[] = [];

      response.files.forEach((file) => {
        file.readings.forEach((reading) => {
          if (!reading.period_end) return;

          const end = reading.period_end.slice(0, 10);

          added.push({
            id: nextId++,
            period_end: end,
            period_start: subtractDays(end, Math.max(0, reading.period_days - 1)),
            period_days: reading.period_days,
            units_kwh: reading.units_kwh ?? 0,
            amount_inr: reading.amount_inr,
            source: reading.source,
            confidence: reading.confidence,
            notes: reading.notes,
          });
        });

        if (file.invoice?.tariff) {
          const detectedTariff = file.invoice.tariff.trim().toUpperCase();
          if (["LA1A", "LT-IA", "LT IA"].includes(detectedTariff)) {
            setTariffCategory(detectedTariff === "LT IA" ? "LT-IA" : detectedTariff);
          }
        }
      });

      setRows((previous) => [...previous, ...added]);

      if (added.length === 0) {
        setError(
          "No usable billing readings were extracted. Check the invoice details or enter the reading manually."
        );
      }
    } catch {
      setError("Upload failed — is the backend running?");
    } finally {
      setUploading(false);
    }
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragOver(false);
    handleFiles(event.dataTransfer.files);
  }

  function update(id: number, patch: Partial<Row>) {
    setRows((previous) =>
      previous.map((row) =>
        row.id === id
          ? { ...row, ...updatePeriod(row, patch) }
          : row
      )
    );
  }

  const validRows = rows.filter(
    (row) =>
      row.period_start &&
      row.period_end &&
      row.period_days >= 7 &&
      row.period_days <= 92 &&
      row.units_kwh >= 0
  );

  async function analyse() {
    if (!validRows.length) {
      setError("Add at least one valid bill with dates and consumption.");
      return;
    }

    const invalidPeriod = validRows.find(
      (row) => row.period_end <= row.period_start
    );

    if (invalidPeriod) {
      setError("Each billing period must end after its start date.");
      return;
    }

    setError(null);
    setAnalyzing(true);

    try {
      const payload: BillReadingInput[] = validRows.map(
        ({ period_end, period_days, units_kwh, amount_inr }) => ({
          period_end,
          period_days,
          units_kwh,
          amount_inr,
        })
      );

      const response = await analyzeBills(
        payload,
        horizon,
        tariffCategory || null
      );

      setReadings(payload);
      setAnalysis(response);

      setTimeout(() => {
        document
          .getElementById("bill-results")
          ?.scrollIntoView({ behavior: "smooth" });
      }, 50);
    } catch (e: unknown) {
      const message = (
        e as { response?: { data?: { detail?: string } } }
      )?.response?.data?.detail;

      setError(
        typeof message === "string"
          ? message
          : "Analysis failed — check the readings and try again."
      );
    } finally {
      setAnalyzing(false);
    }
  }

  const next = analysis?.forecast[0];
  const bestScore = analysis
    ? Math.min(...Object.values(analysis.model_scores))
    : 0;

  const invoiceResults = fileResults.filter((file) => file.invoice);
  const failedResults = fileResults.filter((file) => file.error);

  return (
    <div className="app-shell">
      <header className="app-header">
        <span className="eyebrow">Bill insights</span>
        <h1>Understand your electricity bills</h1>
        <p className="subtitle">
          Upload your electricity invoices or enter your billing history.
          WattWise extracts invoice details, studies consumption patterns,
          estimates supported tariff charges and forecasts upcoming billing cycles.
        </p>
      </header>

      <section className="panel">
        <h2>1 · Add your electricity bills</h2>

        <div
          className={`dropzone ${dragOver ? "over" : ""} ${uploading ? "busy" : ""}`}
          onDragOver={(event) => {
            event.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={onDrop}
          onClick={() => !uploading && inputRef.current?.click()}
          role="button"
          tabIndex={0}
          onKeyDown={(event) => {
            if (
              (event.key === "Enter" || event.key === " ") &&
              !uploading
            ) {
              inputRef.current?.click();
            }
          }}
        >
          <input
            ref={inputRef}
            type="file"
            accept=".pdf,.jpg,.jpeg,.png,.webp"
            multiple
            hidden
            onChange={(event) => {
              if (event.target.files) handleFiles(event.target.files);
              event.target.value = "";
            }}
          />

          <div className="dropzone-icon" aria-hidden="true">
            <svg
              viewBox="0 0 48 48"
              width="44"
              height="44"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.4"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <path d="M28 6H14a4 4 0 0 0-4 4v28a4 4 0 0 0 4 4h20a4 4 0 0 0 4-4V16z" />
              <path d="M28 6v10h10" />
              <path d="M24 34V22m-6 6 6-6 6 6" />
            </svg>
          </div>

          {uploading ? (
            <strong>Reading your bills… OCR may take a few seconds.</strong>
          ) : (
            <>
              <strong>Drag and drop bills here, or click to browse</strong>
              <span>PDF, JPG, PNG, WEBP · Up to 12 files · 10 MB each</span>
              <span>Files are processed for this session and not stored permanently.</span>
            </>
          )}
        </div>

        {fileResults.length > 0 && (
          <ul className="file-results">
            {fileResults.map((file, index) => (
              <li key={`${file.filename}-${index}`} className={file.error ? "bad" : "good"}>
                <span className="file-name">{file.filename}</span>
                {file.error ? (
                  <span>{file.error}</span>
                ) : (
                  <span>
                    {file.readings.length} reading(s) ·{" "}
                    {SOURCE_LABEL[file.method] ?? file.method}
                    {file.ocr_confidence != null &&
                      ` · OCR confidence ${(file.ocr_confidence * 100).toFixed(0)}%`}
                    {file.invoice && " · Detailed invoice extracted"}
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}

        {failedResults.length > 0 && (
          <div className="banner warn">
            Some files could not be read. You can still enter their readings manually.
          </div>
        )}

        {invoiceResults.length > 0 && (
          <div className="invoice-list">
            <h3>Extracted invoices ({invoiceResults.length})</h3>
            {invoiceResults.map((file, index) => (
              <InvoiceCard key={`${file.filename}-${index}`} invoice={file.invoice!} />
            ))}
          </div>
        )}

        <div className="readings-head">
          <h3>
            Billing history{" "}
            {rows.length > 0 && <span className="muted">({rows.length})</span>}
          </h3>

          <div className="readings-actions">
            <button
              className="secondary small"
              disabled={rows.length >= 60}
              onClick={() => setRows((previous) => [...previous, blankRow()])}
            >
              + Add manually
            </button>

            <button
              className="secondary small"
              onClick={() => setRows(sampleRows())}
            >
              Try sample data
            </button>

            {rows.length > 0 && (
              <button
                className="secondary small"
                onClick={() => {
                  setRows([]);
                  setReadings([]);
                  setAnalysis(null);
                }}
              >
                Clear history
              </button>
            )}
          </div>
        </div>

        <p className="hint">
          Enter the actual billing period start and end dates. Billing cycles
          may be different lengths; WattWise uses the dates you provide.
        </p>

        {rows.length === 0 ? (
          <p className="empty-state">
            No billing history yet. Upload an invoice, add a manual record,
            or try the sample data.
          </p>
        ) : (
          <div className="table-scroll">
            <table className="readings-table">
              <thead>
                <tr>
                  <th>Period start</th>
                  <th>Period end</th>
                  <th>Days</th>
                  <th>Units (kWh)</th>
                  <th>Amount paid (₹)</th>
                  <th>Source</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id} className={row.notes.length ? "has-notes" : ""}>
                    <td>
                      <input
                        type="date"
                        value={row.period_start}
                        onChange={(event) =>
                          update(row.id, { period_start: event.target.value })
                        }
                      />
                    </td>
                    <td>
                      <input
                        type="date"
                        value={row.period_end}
                        onChange={(event) =>
                          update(row.id, { period_end: event.target.value })
                        }
                      />
                    </td>
                    <td>
                      <span>{row.period_days || "—"}</span>
                    </td>
                    <td>
                      <input
                        type="number"
                        min={0}
                        value={row.units_kwh}
                        onChange={(event) =>
                          update(row.id, { units_kwh: Number(event.target.value) })
                        }
                      />
                    </td>
                    <td>
                      <input
                        type="number"
                        min={0}
                        value={row.amount_inr ?? ""}
                        placeholder="Optional"
                        onChange={(event) =>
                          update(row.id, {
                            amount_inr: event.target.value
                              ? Number(event.target.value)
                              : null,
                          })
                        }
                      />
                    </td>
                    <td>
                      <span
                        className={`source-badge src-${row.source}`}
                        title={row.notes.join(" ")}
                      >
                        {SOURCE_LABEL[row.source] ?? row.source}
                        {row.confidence != null &&
                          row.confidence < 0.7 &&
                          " · Check"}
                      </span>
                    </td>
                    <td>
                      <button
                        className="remove-btn"
                        onClick={() =>
                          setRows((previous) =>
                            previous.filter((item) => item.id !== row.id)
                          )
                        }
                        aria-label="Remove reading"
                      >
                        ×
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {rows.some((row) => row.notes.length > 0) && (
          <ul className="parse-notes">
            {rows.flatMap((row) =>
              row.notes.map((note, index) => (
                <li key={`${row.id}-${index}`}>{note}</li>
              ))
            )}
          </ul>
        )}

        <div className="analysis-settings">
          <div className="setting-field">
            <label htmlFor="tariff-category">Domestic tariff category</label>
            <select
              id="tariff-category"
              value={tariffCategory}
              onChange={(event) => setTariffCategory(event.target.value)}
            >
              {TARIFF_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
            <small>
              Leave unspecified if you are unsure. Tariff and subsidy estimates
              are only generated for supported categories.
            </small>
          </div>

          <div className="setting-field">
            <label htmlFor="forecast-horizon">Monthly trend forecast</label>
            <select
              id="forecast-horizon"
              value={horizon}
              onChange={(event) => setHorizon(Number(event.target.value))}
            >
              <option value={3}>3 months</option>
              <option value={6}>6 months</option>
            </select>
            <small>
              The separate billing-cycle forecast always covers the next
              three billing cycles.
            </small>
          </div>
        </div>

        {error && <div className="banner error">{error}</div>}

        <div className="actions">
          <button
            className="primary"
            disabled={analyzing || uploading || !validRows.length}
            onClick={analyse}
          >
            {analyzing
              ? "Analysing your bills…"
              : `Analyse ${validRows.length || ""} bill${validRows.length === 1 ? "" : "s"}`}
          </button>
        </div>
      </section>

      {analysis && (
        <section className="results-grid" id="bill-results">
          <div className="panel span-2">
            <h2>2 · Consumption trend and monthly forecast</h2>

            <div className="stat-row four">
              <div className="stat-card">
                <span className="stat-label">Average consumption</span>
                <span className="stat-value">
                  {analysis.avg_monthly_kwh.toFixed(0)} kWh
                </span>
                <span className="stat-sub">
                  Per month · ≈ {money(analysis.avg_monthly_cost)}
                </span>
              </div>

              <div
                className={`stat-card ${analysis.trend_direction === "rising"
                    ? "warn"
                    : analysis.trend_direction === "falling"
                      ? "ok"
                      : ""
                  }`}
              >
                <span className="stat-label">Consumption trend</span>
                <span className="stat-value">
                  {analysis.trend_direction === "rising"
                    ? "▲"
                    : analysis.trend_direction === "falling"
                      ? "▼"
                      : "→"}{" "}
                  {analysis.trend_pct_per_month > 0 ? "+" : ""}
                  {analysis.trend_pct_per_month.toFixed(1)}%
                </span>
                <span className="stat-sub">Per month, season-adjusted</span>
              </div>

              {next && (
                <div className="stat-card">
                  <span className="stat-label">Next month</span>
                  <span className="stat-value">
                    {next.kwh.toFixed(0)} kWh
                  </span>
                  <span className="stat-sub">
                    ≈ {money(next.estimated_cost)} · {monthLabel(next.label)}
                  </span>
                </div>
              )}

              <div className="stat-card">
                <span className="stat-label">Always-on load</span>
                <span className="stat-value">
                  {analysis.baseload_kwh_per_day.toFixed(1)} kWh
                </span>
                <span className="stat-sub">Per day</span>
              </div>
            </div>

            <div style={{ marginTop: 24 }}>
              <BillTrendChart analysis={analysis} />
            </div>

            <p className="fine-print">
              Orange bars indicate unusual consumption. The shaded band
              represents the monthly forecast range.
            </p>

            {analysis.notes.map((note, index) => (
              <div className="banner warn" key={`${index}-${note}`}>
                {note}
              </div>
            ))}
          </div>

          <div className="panel span-2">
            <h2>3 · Upcoming billing-cycle forecasts</h2>
            <p className="hint">
              These are estimates for your next three billing cycles, based
              on historical consumption and the available tariff information.
              They are not guaranteed bill amounts.
            </p>

            {analysis.billing_cycle_forecast.length > 0 ? (
              <div className="cycle-list">
                {analysis.billing_cycle_forecast.map((cycle) => (
                  <BillingCycleCard
                    key={cycle.cycle_number}
                    cycle={cycle}
                  />
                ))}
              </div>
            ) : (
              <p className="empty-state">
                Billing-cycle forecasts are not available in this response.
                Check that the backend is running the latest version.
              </p>
            )}
          </div>

          <div className="panel span-2">
            <h2>4 · Historical tariff estimates</h2>
            <p className="hint">
              These estimates use the selected tariff category and the
              applicable tariff schedule. They estimate energy charges and
              subsidy, not every component of the original invoice.
            </p>

            {analysis.tariff_estimates.length > 0 ? (
              <div className="cycle-list">
                {analysis.tariff_estimates.map((item, index) => (
                  <TariffEstimateCard
                    key={`${item.period_start}-${index}`}
                    item={item}
                  />
                ))}
              </div>
            ) : (
              <p className="empty-state">
                No historical tariff estimates are available. Select a
                supported tariff category and analyse again, or check the
                notes above for the reason estimates were skipped.
              </p>
            )}
          </div>

          <div className="panel">
            <h2>5 · Advice for your household</h2>
            <div className="advice-list">
              {analysis.advice.map((item, index) => (
                <div className={`advice-card ${item.kind}`} key={index}>
                  <strong>{item.title}</strong>
                  <p>{item.body}</p>
                </div>
              ))}
            </div>
          </div>

          <div className="panel">
            <h2>Optimal usage target</h2>
            <div className="target-card">
              <div className="target-numbers">
                <div>
                  <span className="stat-label">Expected</span>
                  <span className="target-big">
                    {analysis.optimal_target.current_monthly_kwh.toFixed(0)}
                  </span>
                  <span className="stat-sub">kWh / month</span>
                </div>

                <span className="target-arrow">→</span>

                <div>
                  <span className="stat-label">Target</span>
                  <span className="target-big ok">
                    {analysis.optimal_target.target_monthly_kwh.toFixed(0)}
                  </span>
                  <span className="stat-sub">
                    {analysis.optimal_target.target_daily_kwh.toFixed(1)} kWh / day
                  </span>
                </div>
              </div>

              <p>{analysis.optimal_target.reason}</p>

              {analysis.optimal_target.monthly_saving_inr > 0 && (
                <p className="savings-line">
                  Potential saving of{" "}
                  <strong>
                    {money(analysis.optimal_target.monthly_saving_inr)}/month
                  </strong>
                </p>
              )}
            </div>

            <h2>How the forecast was chosen</h2>
            <p className="hint" style={{ marginTop: 0 }}>
              Candidate models compete on a rolling backtest of your bills;
              the lowest error wins.
            </p>

            <div className="model-table">
              {Object.entries(analysis.model_scores)
                .sort((a, b) => a[1] - b[1])
                .map(([name, score]) => (
                  <div
                    className={`model-row ${name === analysis.model_used ? "winner" : ""
                      }`}
                    key={name}
                  >
                    <span>{MODEL_NAMES[name] ?? name}</span>
                    <span className="model-bar">
                      <span
                        style={{
                          width: `${Math.min(
                            100,
                            (bestScore / Math.max(score, 0.01)) * 100
                          )
                            }%`,
                        }}
                      />
                    </span>
                    <span>{score.toFixed(1)} kWh MAE</span>
                  </div>
                ))}

              {Object.keys(analysis.model_scores).length === 0 && (
                <p className="empty-state">
                  Too few bills to backtest — using the seasonal prior (
                  {MODEL_NAMES[analysis.model_used] ?? analysis.model_used}).
                </p>
              )}
            </div>
          </div>

          <div className="panel span-2 next-steps">
            <div>
              <h2>Planning to add or remove appliances?</h2>
              <p className="hint" style={{ marginTop: 0 }}>
                See how a new AC, geyser or BLDC fan changes your projected
                consumption.
              </p>
            </div>
            <Link to="/simulator" className="btn-primary">
              Open the Appliance What-If →
            </Link>
          </div>
        </section>
      )}
    </div>
  );
}

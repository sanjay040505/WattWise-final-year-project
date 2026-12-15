
import axios from "axios";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api";

export const api = axios.create({ baseURL: API_BASE_URL });

// ------------------------------------------------------------------
// Appliance catalog and specifications

export interface SpecFieldSchema {
  key: string;
  label: string;
  type: "select" | "boolean" | "number";
  options: (string | number)[];
  default: string | number | boolean;
  unit: string;
}

export interface ApplianceCatalogEntry {
  category: string;
  label: string;
  avg_watts: number;
  flexibility: "none" | "low" | "medium" | "high";
  min_hours: number;
  max_hours: number;
  shiftable: boolean;
  specs: SpecFieldSchema[];
}

export type ApplianceSpecs = Record<string, string | number | boolean>;

// ------------------------------------------------------------------
// Planner API

export interface ApplianceInput {
  configuration_id: string;
  category: string;
  quantity: number;
  hours_per_day: number;
  specs: ApplianceSpecs;
  custom_name?: string;
  custom_watts?: number;
}

export interface PlanRequest {
  budget: number;
  duration_days: number;
  appliances: ApplianceInput[];
}

export interface ApplianceResult {
  configuration_id: string;
  category: string;
  label: string;
  quantity: number;
  original_hours: number;
  recommended_hours: number;
  daily_kwh: number;
  reduced: boolean;
}

export interface TodShiftOpportunity {
  configuration_id: string;
  category: string;
  label: string;
  quantity: number;
  daily_kwh: number;
  estimated_saving_per_day: number;
}

export interface PlanResponse {
  projected_daily_kwh: number;
  projected_total_kwh: number;
  projected_cost: number;
  original_cost: number;
  budget: number;
  budget_met: boolean;
  duration_days: number;
  appliances: ApplianceResult[];
  forecast_daily_kwh: number[];
  tod_shift_opportunities: TodShiftOpportunity[];
  tod_total_saving_for_period: number;
  action_plan: string[];
}

export async function fetchApplianceCatalog(): Promise<ApplianceCatalogEntry[]> {
  const res = await api.get<ApplianceCatalogEntry[]>("/appliances");
  return res.data;
}

export async function createPlan(payload: PlanRequest): Promise<PlanResponse> {
  const res = await api.post<PlanResponse>("/plan", payload);
  return res.data;
}

export async function whatIf(payload: PlanRequest): Promise<PlanResponse> {
  const res = await api.post<PlanResponse>("/what-if", payload);
  return res.data;
}

// ------------------------------------------------------------------
// Bills / OCR

export interface ParsedReading {
  period_end: string | null;
  period_days: number;
  units_kwh: number | null;
  amount_inr: number | null;
  previous_reading: number | null;
  current_reading: number | null;
  confidence: number;
  source: string;
  notes: string[];
}

export interface MeterReadings {
  initial: number | null;
  final: number | null;
  multiplying_factor: number | null;
  consumption_kwh: number | null;
  calculated_consumption_kwh: number | null;
  maximum_demand: number | null;
  power_factor: number | null;
}

export interface InvoiceCharges {
  energy_charges: number | null;
  fixed_charges: number | null;
  welding_surcharge: number | null;
  excess_md_charges: number | null;
  lpf_penalty: number | null;
  network_charges: number | null;
  electricity_tax: number | null;
  tcs_tds: number | null;
  other_charges: number | null;
  asd_demand: number | null;
  old_arrears: number | null;
  advance_cc_adjustment: number | null;
  refund_of_security_deposit: number | null;
  round_off: number | null;
}

export interface SecurityDeposit {
  opening_balance: number | null;
  collected_during_year: number | null;
  interest_credited: number | null;
  refund_made: number | null;
  collected_after_year_end: number | null;
  closing_balance: number | null;
  minimum_consumer_deposit: number | null;
}

export interface AdvanceCCAccount {
  opening_balance: number | null;
  collection_during_period: number | null;
  interest_allowed: number | null;
  adjusted_including_this_bill: number | null;
  closing_balance: number | null;
}

export interface DetailedInvoice {
  issuer: string | null;
  consumer_name: string | null;
  service_connection_number: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  billing_month: string | null;
  tariff: string | null;
  sanctioned_load_kw: number | null;
  distribution: string | null;
  section: string | null;
  circle: string | null;
  phase: string | null;
  consumer_address: string | null;
  meter_number: string | null;
  supply_type: string | null;
  billing_cycle: string | null;
  bill_period_start: string | null;
  bill_period_end: string | null;
  due_date: string | null;
  solar_rts: string | null;
  reverse_charge: string | null;
  welding: string | null;
  ct_type: string | null;
  meter_readings: MeterReadings;
  charges: InvoiceCharges;
  government_subsidy: number | null;
  net_payable_amount: number | null;
  amount_in_words: string | null;
  security_deposit: SecurityDeposit;
  advance_cc_account: AdvanceCCAccount;
  validation_notes: string[];
}

export interface BillUploadResult {
  filename: string;
  method: string;
  ocr_confidence: number | null;
  readings: ParsedReading[];
  invoice: DetailedInvoice | null;
  raw_text_preview: string;
  error: string | null;
}

export interface BillUploadResponse {
  files: BillUploadResult[];
  ai_vision_used: boolean;
}

export interface BillReadingInput {
  period_end: string;
  period_days: number;
  units_kwh: number;
  amount_inr: number | null;
  bill_issued_date?: string | null;
}

// ------------------------------------------------------------------
// Manual historical billing

export interface ManualBillEntryInput {
  period_start: string;
  period_end: string;
  units_kwh: number;
  amount_inr: number;
}

export interface ManualBillHistoryRequest {
  entries: ManualBillEntryInput[];
  tariff_category?: string | null;
}

export interface ManualBillHistoryResponse {
  readings: BillReadingInput[];
  tariff_category: string | null;
  entries_received: number;
  message: string;
}

export async function submitManualBillHistory(
  payload: ManualBillHistoryRequest
): Promise<ManualBillHistoryResponse> {
  const res = await api.post<ManualBillHistoryResponse>(
    "/bills/manual-history",
    payload
  );
  return res.data;
}

// ------------------------------------------------------------------
// Historical trend and monthly forecast

export interface MonthPoint {
  label: string;
  month: number;
  year: number;
  kwh: number;
  daily_kwh: number;
  amount_inr: number | null;
  estimated_cost: number;
  is_anomaly: boolean;
  anomaly_score: number;
}

export interface ForecastPoint {
  label: string;
  month: number;
  year: number;
  kwh: number;
  lower: number;
  upper: number;
  estimated_cost: number;
}

export interface AdviceCard {
  kind: "ok" | "warn" | "info";
  title: string;
  body: string;
}

export interface OptimalTarget {
  target_monthly_kwh: number;
  target_daily_kwh: number;
  current_monthly_kwh: number;
  monthly_saving_inr: number;
  reason: string;
}

// ------------------------------------------------------------------
// Historical tariff estimates

export interface TariffEstimate {
  period_start: string;
  period_end: string;
  bill_issued_date: string | null;
  tariff_category: string;
  tariff_schedule: string;
  period_days: number;
  consumption_kwh: number;
  free_units: number;
  chargeable_units: number;
  commission_energy_charges_inr: number;
  government_subsidy_inr: number;
  estimated_consumer_energy_charges_inr: number;
  confidence: string;
  notes: string[];
}

// ------------------------------------------------------------------
// Upcoming bi-monthly billing-cycle forecasts

export interface BillingCycleForecast {
  cycle_number: number;
  period_start: string;
  period_end: string;
  period_days: number;
  consumption_kwh: number;
  lower_kwh: number;
  upper_kwh: number;
  tariff_category: string | null;
  tariff_schedule: string | null;
  free_units: number | null;
  chargeable_units: number | null;
  commission_energy_charges_inr: number | null;
  government_subsidy_inr: number | null;
  estimated_consumer_energy_charges_inr: number | null;
  estimated_other_charges_inr: number | null;
  estimated_total_payable_inr: number | null;
  confidence: string;
  notes: string[];
}

// ------------------------------------------------------------------
// Bill analysis response

export interface BillAnalysis {
  history: MonthPoint[];
  forecast: ForecastPoint[];
  model_used: string;
  model_scores: Record<string, number>;
  trend_pct_per_month: number;
  trend_direction: "rising" | "falling" | "stable";
  avg_monthly_kwh: number;
  avg_monthly_cost: number;
  baseload_kwh_per_day: number;
  peak_month: string;
  low_month: string;
  billing_cycle_days: number;
  advice: AdviceCard[];
  optimal_target: OptimalTarget;
  tariff_estimates: TariffEstimate[];
  billing_cycle_forecast: BillingCycleForecast[];
  notes: string[];
}

// ------------------------------------------------------------------
// Bill API functions

export async function uploadBills(files: File[]): Promise<BillUploadResponse> {
  const form = new FormData();
  files.forEach((f) => form.append("files", f));

  const res = await api.post<BillUploadResponse>("/bills/upload", form, {
    timeout: 120_000,
  });

  return res.data;
}

export async function analyzeBills(
  readings: BillReadingInput[],
  horizonMonths = 3,
  tariffCategory?: string | null
): Promise<BillAnalysis> {
  const res = await api.post<BillAnalysis>("/bills/analyze", {
    readings,
    horizon_months: horizonMonths,
    tariff_category: tariffCategory || null,
  });

  return res.data;
}

// ------------------------------------------------------------------
// Scenario

export interface ApplianceChangeInput {
  action: "add" | "remove";
  category: string;
  quantity: number;
  hours_per_day: number;
  specs: ApplianceSpecs;
}

export interface ScenarioRequest {
  changes: ApplianceChangeInput[];
  baseline_monthly_kwh?: number | null;
  baseline_months?: [string, number][] | null;
}

export interface ScenarioResponse {
  baseline_monthly_kwh: number;
  new_monthly_kwh: number;
  baseline_monthly_cost: number;
  new_monthly_cost: number;
  delta_monthly_kwh: number;
  delta_monthly_cost: number;
  delta_pct: number;
  changes: {
    action: string;
    category: string;
    label: string;
    quantity: number;
    hours_per_day: number;
    daily_kwh: number;
    monthly_kwh: number;
  }[];
  months: {
    label: string;
    baseline_kwh: number;
    new_kwh: number;
    baseline_cost: number;
    new_cost: number;
  }[];
  verdict: string;
  tips: string[];
}

export async function runScenario(
  payload: ScenarioRequest
): Promise<ScenarioResponse> {
  const res = await api.post<ScenarioResponse>("/scenario", payload);
  return res.data;
}

// ------------------------------------------------------------------
// Assistant

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ChatResponse {
  reply: string;
  engine: "claude" | "offline";
  tools_used: string[];
}

export async function sendChat(
  messages: ChatMessage[],
  context: Record<string, unknown>
): Promise<ChatResponse> {
  const res = await api.post<ChatResponse>(
    "/chat",
    { messages, context },
    { timeout: 120_000 }
  );

  return res.data;
}

export async function fetchAssistantStatus(): Promise<{ llm_enabled: boolean }> {
  const res = await api.get<{ llm_enabled: boolean }>("/assistant/status");
  return res.data;
}

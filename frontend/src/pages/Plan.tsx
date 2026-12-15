
import { useEffect, useState } from "react";
import {
  createPlan,
  fetchApplianceCatalog,
  whatIf,
  type ApplianceCatalogEntry,
  type ApplianceSpecs,
  type PlanRequest,
  type PlanResponse,
} from "../api/client";

import { ActionPlan } from "../components/ActionPlan";
import { ApplianceCompareBars } from "../components/ApplianceCompareBars";
import {
  ApplianceSelector,
  type SelectedAppliances,
  type SelectedConfiguration,
} from "../components/ApplianceSelector";
import { ApplianceShareChart } from "../components/ApplianceShareChart";
import { BudgetGauge } from "../components/BudgetGauge";
import { ForecastChart } from "../components/ForecastChart";
import { TodShiftCard } from "../components/TodShiftCard";

const STEPS = ["Budget", "Appliances", "Your plan"];

function createConfigurationId(): string {
  return crypto.randomUUID();
}

function defaultSpecs(appliance: ApplianceCatalogEntry): ApplianceSpecs {
  const specs: ApplianceSpecs = {};

  for (const field of appliance.specs) {
    specs[field.key] = field.default;
  }

  return specs;
}

function defaultUsageHours(appliance: ApplianceCatalogEntry): number {
  // Appliances with a fixed min/max range must use that exact duration.
  // Example: refrigerators operate continuously for 24 hours per day.
  if (appliance.min_hours === appliance.max_hours) {
    return appliance.min_hours;
  }

  return Math.min(4, appliance.max_hours);
}

function createCatalogConfiguration(
  appliance: ApplianceCatalogEntry
): SelectedConfiguration {
  return {
    configuration_id: createConfigurationId(),
    quantity: 1,
    hours: defaultUsageHours(appliance),
    specs: defaultSpecs(appliance),
  };
}

function createCustomConfiguration(): SelectedConfiguration {
  return {
    configuration_id: createConfigurationId(),
    quantity: 1,
    hours: 1,
    specs: {},
    custom_name: "",
    custom_watts: undefined,
  };
}

function getApiError(error: unknown): string {
  const apiError = error as {
    response?: {
      data?: {
        detail?: unknown;
        message?: unknown;
      };
    };
    message?: string;
  };

  const detail =
    apiError?.response?.data?.detail ??
    apiError?.response?.data?.message;

  if (typeof detail === "string") {
    return detail;
  }

  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (typeof item === "string") return item;

        if (item && typeof item === "object") {
          const entry = item as {
            msg?: string;
            loc?: (string | number)[];
          };

          const location = entry.loc?.join(" → ");
          return location
            ? `${location}: ${entry.msg ?? "Invalid value"}`
            : entry.msg ?? "Invalid input";
        }

        return String(item);
      })
      .join(" | ");
  }

  if (typeof apiError?.message === "string") {
    return apiError.message;
  }

  return "Something went wrong generating the plan. Check the backend logs.";
}

export function Plan() {
  const [step, setStep] = useState(0);

  const [catalog, setCatalog] = useState<ApplianceCatalogEntry[]>([]);
  const [selected, setSelected] = useState<SelectedAppliances>({});

  const [budget, setBudget] = useState(3000);
  const [durationDays, setDurationDays] = useState(30);

  const [plan, setPlan] = useState<PlanResponse | null>(null);
  const [loading, setLoading] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [catalogError, setCatalogError] = useState<string | null>(null);

  useEffect(() => {
    fetchApplianceCatalog()
      .then((data) => {
        setCatalog(data);
      })
      .catch(() => {
        setCatalogError(
          "Could not reach the backend API. Is it running at http://localhost:8000?"
        );
      });
  }, []);

  function handleAddConfiguration(category: string) {
    if (category === "other") {
      const config = createCustomConfiguration();

      setSelected((prev) => ({
        ...prev,
        other: [...(prev.other ?? []), config],
      }));

      setError(null);
      return;
    }

    const appliance = catalog.find(
      (item) => item.category === category
    );

    if (!appliance) return;

    const config = createCatalogConfiguration(appliance);

    setSelected((prev) => ({
      ...prev,
      [category]: [...(prev[category] ?? []), config],
    }));

    setError(null);
  }

  function handleRemoveConfiguration(category: string, id: string) {
    setSelected((prev) => {
      const remaining = (prev[category] ?? []).filter(
        (config) => config.configuration_id !== id
      );

      const next = { ...prev };

      if (remaining.length === 0) {
        delete next[category];
      } else {
        next[category] = remaining;
      }

      return next;
    });
  }

  function handleRemoveCategory(category: string) {
    setSelected((prev) => {
      const next = { ...prev };
      delete next[category];
      return next;
    });
  }

  function updateConfiguration(
    category: string,
    id: string,
    updater: (config: SelectedConfiguration) => SelectedConfiguration
  ) {
    setSelected((prev) => ({
      ...prev,
      [category]: (prev[category] ?? []).map((config) =>
        config.configuration_id === id ? updater(config) : config
      ),
    }));
  }

  function handleQuantityChange(
    category: string,
    id: string,
    quantity: number
  ) {
    updateConfiguration(category, id, (config) => ({
      ...config,
      quantity,
    }));
  }

  function handleHoursChange(
    category: string,
    id: string,
    hours: number
  ) {
    updateConfiguration(category, id, (config) => ({
      ...config,
      hours,
    }));
  }

  function handleSpecChange(
    category: string,
    id: string,
    key: string,
    value: string | number | boolean
  ) {
    updateConfiguration(category, id, (config) => ({
      ...config,
      specs: {
        ...config.specs,
        [key]: value,
      },
    }));
  }

  function handleCustomNameChange(id: string, name: string) {
    updateConfiguration("other", id, (config) => ({
      ...config,
      custom_name: name,
    }));
  }

  function handleCustomWattsChange(id: string, watts: number) {
    updateConfiguration("other", id, (config) => ({
      ...config,
      custom_watts: watts > 0 ? watts : undefined,
    }));
  }

  function buildPlanPayload(): PlanRequest | null {
    const appliances: PlanRequest["appliances"] = [];

    for (const [category, configurations] of Object.entries(selected)) {
      for (const config of configurations) {
        if (
          !Number.isFinite(config.quantity) ||
          config.quantity < 1 ||
          config.quantity > 100
        ) {
          setError("Appliance quantity must be between 1 and 100.");
          return null;
        }

        if (
          !Number.isFinite(config.hours) ||
          config.hours < 0 ||
          config.hours > 24
        ) {
          setError("Appliance usage hours must be between 0 and 24.");
          return null;
        }

        if (category === "other") {
          const customName = config.custom_name?.trim();

          if (!customName) {
            setError("Please enter a name for every custom appliance.");
            return null;
          }

          if (
            config.custom_watts === undefined ||
            !Number.isFinite(config.custom_watts) ||
            config.custom_watts <= 0 ||
            config.custom_watts > 50000
          ) {
            setError(
              `Please enter a valid wattage between 1 and 50000 W for ${customName}.`
            );
            return null;
          }

          appliances.push({
            configuration_id: config.configuration_id,
            category: "other",
            quantity: config.quantity,
            hours_per_day: config.hours,
            specs: {},
            custom_name: customName,
            custom_watts: config.custom_watts,
          });
        } else {
          if (category === "lighting") {
            const lightingWatts = Number(config.specs.wattage);

            if (
              !Number.isFinite(lightingWatts) ||
              lightingWatts <= 0 ||
              lightingWatts > 50000
            ) {
              setError(
                "Please enter a valid lighting wattage between 1 and 50000 W."
              );
              return null;
            }
          }

          if (category === "refrigerator") {
            if (config.hours !== 24) {
              setError(
                "Refrigerator usage must be 24 hours per day."
              );
              return null;
            }

            const capacity = Number(config.specs.capacity_liters);

            if (
              !Number.isFinite(capacity) ||
              capacity <= 0 ||
              capacity > 2000
            ) {
              setError(
                "Enter a valid refrigerator capacity between 1 and 2000 litres."
              );
              return null;
            }
          }

          if (category === "television") {
            const screenSize = Number(
              config.specs.screen_size_inches
            );

            if (
              !Number.isFinite(screenSize) ||
              screenSize <= 0 ||
              screenSize > 200
            ) {
              setError(
                "Enter a valid TV screen size between 1 and 200 inches."
              );
              return null;
            }
          }

          appliances.push({
            configuration_id: config.configuration_id,
            category,
            quantity: config.quantity,
            hours_per_day: config.hours,
            specs: config.specs,
          });
        }
      }
    }

    if (appliances.length === 0) {
      setError("Please add at least one appliance configuration.");
      return null;
    }

    if (
      !Number.isFinite(budget) ||
      budget <= 0 ||
      !Number.isFinite(durationDays) ||
      durationDays < 1 ||
      durationDays > 90
    ) {
      setError("Enter a valid budget and duration between 1 and 90 days.");
      return null;
    }

    return {
      budget,
      duration_days: durationDays,
      appliances,
    };
  }

  async function runPlan(useWhatIf: boolean) {
    const payload = buildPlanPayload();

    if (!payload) return;

    setError(null);
    setLoading(true);

    try {
      const result = useWhatIf
        ? await whatIf(payload)
        : await createPlan(payload);

      setPlan(result);
      setStep(2);
    } catch (error: unknown) {
      setError(getApiError(error));
    } finally {
      setLoading(false);
    }
  }

  const selectedCount = Object.values(selected).reduce(
    (total, configurations) => total + configurations.length,
    0
  );

  return (
    <div className="app-shell">
      <header className="app-header">
        <span className="eyebrow">The planner</span>

        <h1>Build your personalized energy plan</h1>

        <p className="subtitle">
          Predict consumption, estimate electricity cost, and get a
          budget-constrained appliance usage plan.
        </p>
      </header>

      {catalogError && (
        <div className="banner error">{catalogError}</div>
      )}

      <div className="stepper">
        {STEPS.map((label, index) => (
          <button
            key={label}
            className={`step-pill ${index === step ? "active" : ""
              } ${index < step ? "done" : ""}`}
            onClick={() =>
              (index <= step || plan) &&
              index !== 2 &&
              setStep(index)
            }
            disabled={index === 2 && !plan}
          >
            <span className="step-pill-n">{index + 1}</span>
            {label}
          </button>
        ))}
      </div>

      {step === 0 && (
        <section className="panel wizard-panel">
          <h2>Your budget &amp; duration</h2>

          <div className="field-row">
            <label>
              Budget (₹)
              <input
                type="number"
                min={1}
                value={budget}
                onChange={(e) => setBudget(Number(e.target.value))}
              />
            </label>

            <label>
              Duration (days)
              <input
                type="number"
                min={1}
                max={90}
                value={durationDays}
                onChange={(e) =>
                  setDurationDays(Number(e.target.value))
                }
              />
            </label>
          </div>

          <div className="actions">
            <button
              className="primary"
              onClick={() => setStep(1)}
            >
              Next: Select appliances
            </button>
          </div>
        </section>
      )}

      {step === 1 && (
        <section className="panel wizard-panel wizard-panel-wide">
          <h2>Select your appliances</h2>

          <p className="hint">
            No appliances are selected automatically. Add the appliances
            you actually use, configure their quantity and usage hours,
            and enter their specifications for better estimates.
          </p>

          <p className="hint">
            Selected configurations: {selectedCount}
          </p>

          <ApplianceSelector
            catalog={catalog}
            selected={selected}
            onAddConfiguration={handleAddConfiguration}
            onRemoveConfiguration={handleRemoveConfiguration}
            onRemoveCategory={handleRemoveCategory}
            onQuantityChange={handleQuantityChange}
            onHoursChange={handleHoursChange}
            onSpecChange={handleSpecChange}
            onCustomNameChange={handleCustomNameChange}
            onCustomWattsChange={handleCustomWattsChange}
          />

          {error && (
            <div className="banner error">{error}</div>
          )}

          <div className="actions">
            <button
              className="secondary"
              onClick={() => setStep(0)}
            >
              Back
            </button>

            <button
              className="primary"
              disabled={loading || selectedCount === 0}
              onClick={() => runPlan(false)}
            >
              {loading ? "Calculating..." : "Generate Plan"}
            </button>
          </div>
        </section>
      )}

      {step === 2 && plan && (
        <section className="results-grid">
          <div className="panel">
            <h2>Budget outcome</h2>

            <BudgetGauge
              projectedCost={plan.projected_cost}
              budget={plan.budget}
              originalCost={plan.original_cost}
            />

            <div className="stat-row" style={{ marginTop: 20 }}>
              <div className="stat-card">
                <span className="stat-label">Total energy</span>

                <span className="stat-value">
                  {plan.projected_total_kwh.toFixed(1)} kWh
                </span>

                <span className="stat-sub">
                  over {plan.duration_days} days
                </span>
              </div>

              <div className="stat-card">
                <span className="stat-label">Original estimate</span>

                <span className="stat-value">
                  ₹{plan.original_cost.toFixed(2)}
                </span>

                {plan.original_cost > plan.projected_cost && (
                  <span className="stat-sub savings">
                    Saved ₹
                    {(plan.original_cost - plan.projected_cost).toFixed(2)}
                  </span>
                )}
              </div>
            </div>

            <h2 style={{ marginTop: 28 }}>
              Forecast (next {plan.duration_days} days)
            </h2>

            <ForecastChart
              forecastDailyKwh={plan.forecast_daily_kwh}
            />
          </div>

          <div className="panel">
            <h2>Energy share by appliance</h2>

            <ApplianceShareChart
              appliances={plan.appliances}
            />
          </div>

          <div className="panel span-2">
            <h2>Your action plan</h2>
            <ActionPlan lines={plan.action_plan} />
          </div>

          <div className="panel span-2">
            <h2>Recommended hours — before &amp; after</h2>

            <ApplianceCompareBars
              appliances={plan.appliances}
            />
          </div>

          {plan.tod_shift_opportunities.length > 0 && (
            <div className="panel span-2">
              <TodShiftCard
                opportunities={plan.tod_shift_opportunities}
                totalSaving={plan.tod_total_saving_for_period}
                durationDays={plan.duration_days}
              />
            </div>
          )}

          {!plan.budget_met && (
            <p className="banner warn span-2">
              Even at minimum hours for essential appliances, the
              projected cost exceeds your budget. Consider increasing
              the budget or removing a high-consumption appliance.
            </p>
          )}

          <div className="actions span-2">
            <button
              className="secondary"
              onClick={() => setStep(1)}
            >
              Edit appliances
            </button>

            <button
              className="primary"
              disabled={loading}
              onClick={() => runPlan(true)}
            >
              {loading ? "Recalculating..." : "Re-run What-If"}
            </button>
          </div>
        </section>
      )}
    </div>
  );
}

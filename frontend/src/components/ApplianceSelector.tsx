
import type { ApplianceCatalogEntry, ApplianceSpecs } from "../api/client";
import { ApplianceIcon } from "./ApplianceIcons";

export interface SelectedConfiguration {
  configuration_id: string;
  quantity: number;
  hours: number;
  specs: ApplianceSpecs;
  custom_name?: string;
  custom_watts?: number;
}

export type SelectedAppliances = Record<string, SelectedConfiguration[]>;

interface Props {
  catalog: ApplianceCatalogEntry[];
  selected: SelectedAppliances;

  onAddConfiguration: (category: string) => void;
  onRemoveConfiguration: (category: string, id: string) => void;
  onRemoveCategory: (category: string) => void;

  onQuantityChange: (category: string, id: string, quantity: number) => void;
  onHoursChange: (category: string, id: string, hours: number) => void;
  onSpecChange: (
    category: string,
    id: string,
    key: string,
    value: string | number | boolean
  ) => void;

  onCustomNameChange: (id: string, name: string) => void;
  onCustomWattsChange: (id: string, watts: number) => void;
}

const FLEXIBILITY_COLOR: Record<string, string> = {
  none: "#8a8f98",
  low: "#4c8bf5",
  medium: "#f5c542",
  high: "#e5484d",
};

export function ApplianceSelector({
  catalog,
  selected,
  onAddConfiguration,
  onRemoveConfiguration,
  onRemoveCategory,
  onQuantityChange,
  onHoursChange,
  onSpecChange,
  onCustomNameChange,
  onCustomWattsChange,
}: Props) {
  const customAppliances = selected.other ?? [];

  return (
    <div className="appliance-grid">
      {catalog.map((appliance) => {
        const configurations = selected[appliance.category] ?? [];
        const isSelected = configurations.length > 0;

        const hasFixedHours =
          appliance.min_hours === appliance.max_hours;

        return (
          <div
            key={appliance.category}
            className={`appliance-card ${isSelected ? "active" : ""}`}
          >
            <div className="appliance-card-header">
              <ApplianceIcon category={appliance.category} />

              <div className="appliance-card-title">
                <span className="appliance-label">
                  {appliance.label}
                </span>

                <span className="appliance-meta">
                  {appliance.avg_watts} W avg
                </span>
              </div>

              <span
                className="flex-badge"
                style={{
                  background: FLEXIBILITY_COLOR[appliance.flexibility],
                }}
                title={`${appliance.flexibility} flexibility`}
              >
                {appliance.flexibility}
              </span>

              {isSelected && (
                <button
                  type="button"
                  className="remove-btn"
                  onClick={() =>
                    onRemoveCategory(appliance.category)
                  }
                  aria-label={`Remove all ${appliance.label} configurations`}
                  title="Remove this category and all its configurations"
                >
                  ×
                </button>
              )}
            </div>

            {configurations.map((config, index) => (
              <div
                className="configuration-block"
                key={config.configuration_id}
              >
                <div className="configuration-header">
                  <strong>Configuration {index + 1}</strong>

                  <button
                    type="button"
                    className="remove-btn"
                    onClick={() =>
                      onRemoveConfiguration(
                        appliance.category,
                        config.configuration_id
                      )
                    }
                    aria-label={`Remove configuration ${index + 1}`}
                    title="Remove this configuration"
                  >
                    ×
                  </button>
                </div>

                <div className="configuration-controls">
                  <label className="spec-field">
                    <span>Quantity</span>

                    <input
                      type="number"
                      min={1}
                      max={100}
                      value={config.quantity}
                      onChange={(e) =>
                        onQuantityChange(
                          appliance.category,
                          config.configuration_id,
                          Math.max(
                            1,
                            Math.min(100, Number(e.target.value) || 1)
                          )
                        )
                      }
                    />
                  </label>

                  {hasFixedHours ? (
                    <div className="appliance-hours fixed-hours">
                      <span className="hours-value">
                        <strong>{appliance.min_hours} hrs/day</strong>
                        {" · Fixed usage"}
                      </span>
                    </div>
                  ) : (
                    <div className="appliance-hours">
                      <input
                        type="range"
                        min={appliance.min_hours}
                        max={appliance.max_hours}
                        step={0.5}
                        value={config.hours}
                        onChange={(e) =>
                          onHoursChange(
                            appliance.category,
                            config.configuration_id,
                            Number(e.target.value)
                          )
                        }
                      />

                      <span className="hours-value">
                        {config.hours} hrs/day
                      </span>
                    </div>
                  )}
                </div>

                {appliance.specs.length > 0 && (
                  <div className="spec-fields">
                    {appliance.specs.map((field) => {
                      const isManualDimension =
                        (appliance.category === "television" &&
                          field.key === "screen_size_inches") ||
                        (appliance.category === "refrigerator" &&
                          field.key === "capacity_liters");

                      return (
                        <label className="spec-field" key={field.key}>
                          <span>
                            {field.label}
                            {field.unit ? ` (${field.unit})` : ""}
                          </span>

                          {field.type === "boolean" ? (
                            <select
                              value={String(
                                config.specs[field.key] ?? field.default
                              )}
                              onChange={(e) =>
                                onSpecChange(
                                  appliance.category,
                                  config.configuration_id,
                                  field.key,
                                  e.target.value === "true"
                                )
                              }
                            >
                              <option value="true">Yes</option>
                              <option value="false">No</option>
                            </select>
                          ) : field.type === "number" ? (
                            <input
                              type="number"
                              min={1}
                              max={
                                appliance.category === "television"
                                  ? 200
                                  : appliance.category === "refrigerator"
                                    ? 2000
                                    : 50000
                              }
                              step={1}
                              placeholder={
                                isManualDimension
                                  ? `Enter ${field.label.toLowerCase()}`
                                  : "Enter value"
                              }
                              value={String(
                                config.specs[field.key] ?? field.default
                              )}
                              onChange={(e) =>
                                onSpecChange(
                                  appliance.category,
                                  config.configuration_id,
                                  field.key,
                                  e.target.value === ""
                                    ? 0
                                    : Number(e.target.value)
                                )
                              }
                            />
                          ) : (
                            <select
                              value={String(
                                config.specs[field.key] ?? field.default
                              )}
                              onChange={(e) => {
                                const raw = e.target.value;
                                const numeric = Number(raw);

                                onSpecChange(
                                  appliance.category,
                                  config.configuration_id,
                                  field.key,
                                  raw.trim() !== "" &&
                                    !Number.isNaN(numeric)
                                    ? numeric
                                    : raw
                                );
                              }}
                            >
                              {field.options.map((option) => (
                                <option
                                  key={String(option)}
                                  value={String(option)}
                                >
                                  {String(option).replace(/_/g, " ")}
                                  {field.unit ? ` ${field.unit}` : ""}
                                </option>
                              ))}
                            </select>
                          )}
                        </label>
                      );
                    })}
                  </div>
                )}
              </div>
            ))}

            <button
              type="button"
              className="secondary"
              onClick={() =>
                onAddConfiguration(appliance.category)
              }
            >
              + Add {appliance.label} configuration
            </button>
          </div>
        );
      })}

      {/* Custom appliances */}
      <div
        className={`appliance-card ${customAppliances.length ? "active" : ""
          }`}
      >
        <div className="appliance-card-header">
          <ApplianceIcon category="other" />

          <div className="appliance-card-title">
            <span className="appliance-label">Others</span>
            <span className="appliance-meta">
              Custom appliances
            </span>
          </div>

          {customAppliances.length > 0 && (
            <button
              type="button"
              className="remove-btn"
              onClick={() => onRemoveCategory("other")}
              title="Remove all custom appliances"
              aria-label="Remove all custom appliances"
            >
              ×
            </button>
          )}
        </div>

        {customAppliances.map((config, index) => (
          <div
            className="configuration-block"
            key={config.configuration_id}
          >
            <div className="configuration-header">
              <strong>Custom appliance {index + 1}</strong>

              <button
                type="button"
                className="remove-btn"
                onClick={() =>
                  onRemoveConfiguration("other", config.configuration_id)
                }
                aria-label={`Remove custom appliance ${index + 1}`}
              >
                ×
              </button>
            </div>

            <div className="spec-fields">
              <label className="spec-field">
                <span>Appliance name</span>

                <input
                  type="text"
                  placeholder="e.g. Iron Box"
                  maxLength={100}
                  value={config.custom_name ?? ""}
                  onChange={(e) =>
                    onCustomNameChange(
                      config.configuration_id,
                      e.target.value
                    )
                  }
                />
              </label>

              <label className="spec-field">
                <span>Power (Watts)</span>

                <input
                  type="number"
                  min={1}
                  max={50000}
                  placeholder="e.g. 1000"
                  value={config.custom_watts ?? ""}
                  onChange={(e) =>
                    onCustomWattsChange(
                      config.configuration_id,
                      Math.max(
                        0,
                        Math.min(50000, Number(e.target.value) || 0)
                      )
                    )
                  }
                />
              </label>

              <label className="spec-field">
                <span>Quantity</span>

                <input
                  type="number"
                  min={1}
                  max={100}
                  value={config.quantity}
                  onChange={(e) =>
                    onQuantityChange(
                      "other",
                      config.configuration_id,
                      Math.max(
                        1,
                        Math.min(100, Number(e.target.value) || 1)
                      )
                    )
                  }
                />
              </label>
            </div>

            <div className="appliance-hours">
              <input
                type="range"
                min={0}
                max={24}
                step={0.5}
                value={config.hours}
                onChange={(e) =>
                  onHoursChange(
                    "other",
                    config.configuration_id,
                    Number(e.target.value)
                  )
                }
              />

              <span className="hours-value">
                {config.hours} hrs/day
              </span>
            </div>
          </div>
        ))}

        <button
          type="button"
          className="secondary"
          onClick={() => onAddConfiguration("other")}
        >
          + Add custom appliance
        </button>
      </div>
    </div>
  );
}

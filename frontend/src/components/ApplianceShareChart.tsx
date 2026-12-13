
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import type { ApplianceResult } from "../api/client";

interface Props {
  appliances: ApplianceResult[];
}

const COLORS = [
  "#e50914",
  "#f6121d",
  "#ff6b57",
  "#ff9770",
  "#ffb562",
  "#ffd166",
  "#8a0611",
  "#c9184a",
];

export function ApplianceShareChart({ appliances }: Props) {
  const data = appliances
    .filter((a) => a.daily_kwh > 0)
    .map((a) => ({
      id: a.configuration_id,
      name: a.label,
      quantity: a.quantity,
      value: Number(a.daily_kwh.toFixed(3)),
    }));

  if (data.length === 0) {
    return (
      <p className="empty-state">
        No consumption to visualize yet.
      </p>
    );
  }

  return (
    <div className="donut-wrap">
      <ResponsiveContainer width="100%" height={220}>
        <PieChart>
          <Pie
            data={data}
            dataKey="value"
            nameKey="name"
            innerRadius={55}
            outerRadius={85}
            paddingAngle={2}
            strokeWidth={0}
          >
            {data.map((item, index) => (
              <Cell
                key={item.id}
                fill={COLORS[index % COLORS.length]}
              />
            ))}
          </Pie>

          <Tooltip
            formatter={(value, name) => [`${value} kWh/day`, name]}
            contentStyle={{ fontSize: 12 }}
          />
        </PieChart>
      </ResponsiveContainer>

      <div className="donut-legend">
        {data.map((item, index) => (
          <div className="donut-legend-item" key={item.id}>
            <span
              className="donut-swatch"
              style={{
                background: COLORS[index % COLORS.length],
              }}
            />

            <span className="donut-legend-label">
              {item.name}
              {item.quantity > 1 && ` × ${item.quantity}`}
            </span>

            <span className="donut-legend-value">
              {item.value} kWh/day
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

"use client";
import { useTheme } from "next-themes";
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts";
import { statusColor, toStatusSlices } from "../status-colors";

/**
 * One stage's status share as a donut with the stage total in the
 * center and a name+count legend below — the legend carries identity,
 * never color alone. Slices keep a 2px surface gap.
 */
export function StatusDonut({
  title,
  counts,
}: {
  title: string;
  counts: Record<string, number>;
}) {
  const { resolvedTheme } = useTheme();
  const mode = resolvedTheme === "dark" ? "dark" : "light";
  const slices = toStatusSlices(counts);
  const total = slices.reduce((sum, s) => sum + s.count, 0);

  return (
    <div className="rounded-lg border bg-card p-4">
      <h3 className="text-sm font-medium">{title}</h3>
      {total === 0 ? (
        <p className="flex h-40 items-center justify-center text-sm text-muted-foreground">
          No data
        </p>
      ) : (
        <div className="relative h-40" data-testid={`donut-${title}`}>
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <Pie
                data={slices}
                dataKey="count"
                nameKey="status"
                innerRadius="62%"
                outerRadius="90%"
                strokeWidth={2}
                stroke="hsl(var(--card))"
                isAnimationActive={false}
              >
                {slices.map((slice) => (
                  <Cell
                    key={slice.status}
                    fill={statusColor(slice.status, mode)}
                  />
                ))}
              </Pie>
              <Tooltip
                formatter={(value: number, name: string) => [value, name]}
                contentStyle={{
                  background: "hsl(var(--popover))",
                  border: "1px solid hsl(var(--border))",
                  borderRadius: 8,
                  color: "hsl(var(--popover-foreground))",
                  fontSize: 12,
                }}
              />
            </PieChart>
          </ResponsiveContainer>
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
            <span className="text-xl font-semibold tabular-nums">{total}</span>
          </div>
        </div>
      )}
      <ul className="mt-3 space-y-1 text-xs">
        {slices.map((slice) => (
          <li key={slice.status} className="flex items-center gap-2">
            <span
              aria-hidden
              className="h-2.5 w-2.5 shrink-0 rounded-sm"
              style={{ background: statusColor(slice.status, mode) }}
            />
            <span className="text-muted-foreground">
              {slice.status.replaceAll("_", " ")}
            </span>
            <span className="ml-auto tabular-nums">{slice.count}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

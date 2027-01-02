"use client";
import { useTheme } from "next-themes";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { PageStat } from "../api";

/**
 * New listings per discovery page for one run — a magnitude job, so a
 * single sequential hue. Page order follows the walk (array order).
 */
export function PagesPanel({ pages }: { pages: PageStat[] }) {
  const { resolvedTheme } = useTheme();
  const barColor = resolvedTheme === "dark" ? "#3987e5" : "#2a78d6";
  if (pages.length === 0) {
    return (
      <p className="py-8 text-center text-sm text-muted-foreground">
        No page data for this run (recorded for runs started after M24).
      </p>
    );
  }
  const data = pages.map((page, i) => ({
    label: `p${page.index ?? i}`,
    url: page.url ?? "",
    listings_new: page.listings_new,
  }));
  return (
    <div className="rounded-lg border bg-card p-4">
      <h3 className="text-sm font-medium">New listings per page</h3>
      <div className="mt-2 h-56">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            data={data}
            margin={{ top: 8, right: 8, bottom: 0, left: -24 }}
          >
            <CartesianGrid vertical={false} stroke="hsl(var(--border))" />
            <XAxis
              dataKey="label"
              tickLine={false}
              axisLine={false}
              fontSize={11}
            />
            <YAxis
              allowDecimals={false}
              tickLine={false}
              axisLine={false}
              fontSize={11}
            />
            <Tooltip
              cursor={{ fill: "hsl(var(--accent))" }}
              formatter={(value: number) => [value, "new listings"]}
              labelFormatter={(label: string, payload) =>
                payload?.[0]?.payload?.url || label
              }
              contentStyle={{
                background: "hsl(var(--popover))",
                border: "1px solid hsl(var(--border))",
                borderRadius: 8,
                color: "hsl(var(--popover-foreground))",
                fontSize: 12,
                maxWidth: 360,
                overflowWrap: "anywhere",
              }}
            />
            <Bar
              dataKey="listings_new"
              fill={barColor}
              radius={[4, 4, 0, 0]}
              maxBarSize={28}
              isAnimationActive={false}
            />
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

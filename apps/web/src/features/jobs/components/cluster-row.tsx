import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { PortalIcon } from "./portal-icon";
import { formatSalary, relativeTime } from "@/lib/format";
import { countryByCode } from "@/lib/countries";
import type { ClusterSummary } from "../api";

export function ClusterRow({ data }: { data: ClusterSummary }) {
  const portals = data.source_portals ?? [];
  const visible = portals.slice(0, 3);
  const overflow = Math.max(0, data.member_count - visible.length);
  const primaryLoc =
    data.locations.find((l) => l.is_primary) ?? data.locations[0];
  const country = primaryLoc
    ? countryByCode(primaryLoc.country_iso2 ?? undefined)
    : undefined;
  const salary = formatSalary(
    data.salary_min,
    data.salary_max,
    data.salary_currency,
    data.salary_period,
  );
  const posted = relativeTime(data.posted_at);

  return (
    <Link
      href={`/jobs/${data.id}`}
      className={cn(
        "block rounded-lg border bg-card p-4 sm:p-5 transition-shadow",
        "hover:shadow-md hover:border-primary/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
      )}
    >
      <div className="grid gap-3 sm:grid-cols-[auto_1fr_auto] items-start">
        <div className="flex items-center">
          {visible.map((p) => (
            <span key={p.portal_id} className="-ml-2 first:ml-0">
              <PortalIcon
                filename={p.portal_icon_filename}
                portalId={p.portal_id}
                portalName={p.portal_name}
              />
            </span>
          ))}
          {overflow > 0 && (
            <span
              aria-label={`${overflow} more sources`}
              className="-ml-2 inline-flex items-center justify-center rounded-full bg-muted text-muted-foreground text-[10px] font-semibold border-2 border-white"
              style={{ width: 28, height: 28 }}
            >
              +{overflow}
            </span>
          )}
        </div>
        <div className="min-w-0">
          <p className="font-semibold truncate">{data.title}</p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {data.employment_type && (
              <Badge variant="secondary">
                {labelEmployment(data.employment_type)}
              </Badge>
            )}
            {data.remote_policy && (
              <Badge variant="secondary">
                {labelRemote(data.remote_policy)}
              </Badge>
            )}
            {data.seniority && (
              <Badge variant="secondary">
                {labelSeniority(data.seniority)}
              </Badge>
            )}
            {country && (
              <Badge variant="secondary">
                {country.flag} {country.code}
              </Badge>
            )}
          </div>
        </div>
        <div className="text-right sm:text-right text-sm">
          {salary && <p className="font-semibold">{salary}</p>}
          <p className="text-muted-foreground text-xs">
            {data.member_count} source{data.member_count === 1 ? "" : "s"}
            {posted ? ` · ${posted}` : ""}
          </p>
        </div>
      </div>
    </Link>
  );
}

function labelEmployment(v: string) {
  return v.replace("_", "-");
}
function labelRemote(v: string) {
  return v.charAt(0).toUpperCase() + v.slice(1);
}
function labelSeniority(v: string) {
  return v.charAt(0).toUpperCase() + v.slice(1);
}

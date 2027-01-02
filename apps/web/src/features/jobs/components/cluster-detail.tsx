"use client";
import { useQuery } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeSanitize, { defaultSchema } from "rehype-sanitize";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import Link from "next/link";
import { ChevronLeft } from "lucide-react";
import { getCluster } from "../api";
import { ApiError } from "@/lib/api-client";
import { labelOf } from "../filter-chips";
import { EDUCATION_OPTIONS } from "../filter-options";
import { PortalLink } from "./portal-link";
import { Button } from "@/components/ui/button";
import { formatSalary, relativeTime, absoluteDate } from "@/lib/format";
import { countryByCode } from "@/lib/countries";

const sanitizeSchema = {
  ...defaultSchema,
  tagNames: [
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "p",
    "ul",
    "ol",
    "li",
    "strong",
    "em",
    "code",
    "pre",
    "a",
    "blockquote",
    "hr",
    "br",
  ],
  attributes: { ...defaultSchema.attributes, a: ["href", "title"] },
};

export function ClusterDetail({
  id,
  withBack = false,
}: {
  id: string;
  withBack?: boolean;
}) {
  const { data, isLoading, isError, error, refetch } = useQuery({
    queryKey: ["cluster", id],
    queryFn: () => getCluster(id),
  });

  if (isLoading) return <SkeletonView />;
  if (isError) {
    const status = error instanceof ApiError ? error.status : undefined;
    if (status !== 404) return <ErrorView onRetry={() => refetch()} />;
  }
  if (!data) return <NotFoundView />;

  const salary = formatSalary(
    data.salary_min,
    data.salary_max,
    data.salary_currency,
    data.salary_period,
  );
  const primaryLoc =
    data.locations.find((l) => l.is_primary) ?? data.locations[0];
  const country = primaryLoc
    ? countryByCode(primaryLoc.country_iso2 ?? undefined)
    : undefined;
  const languagesSummary = data.languages.length
    ? data.languages.map((l) => l.language_iso639_1.toUpperCase()).join(", ")
    : null;
  const postedAbsolute = absoluteDate(data.posted_at);
  const educationMin =
    data.education_min && data.education_min !== "none"
      ? labelOf(EDUCATION_OPTIONS, data.education_min)
      : null;

  return (
    <article className="mx-auto max-w-3xl px-4 sm:px-6 py-8 space-y-6">
      {withBack && (
        <Link
          href="/jobs"
          className="inline-flex items-center text-sm text-muted-foreground hover:text-foreground"
        >
          <ChevronLeft className="h-4 w-4 mr-1" /> Back to results
        </Link>
      )}
      <header>
        <h1 className="text-2xl font-semibold">{data.title}</h1>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {data.employment_type && (
            <Badge variant="secondary">
              {data.employment_type.replace("_", "-")}
            </Badge>
          )}
          {data.remote_policy && (
            <Badge variant="secondary">{data.remote_policy}</Badge>
          )}
          {data.seniority && (
            <Badge variant="secondary">{data.seniority}</Badge>
          )}
          {educationMin && <Badge variant="secondary">{educationMin}+</Badge>}
        </div>
        <p className="mt-2 text-sm text-muted-foreground">
          {[salary, primaryLoc?.city, country?.name, languagesSummary]
            .filter(Boolean)
            .join(" · ")}
        </p>
        <p className="mt-1 text-xs text-muted-foreground">
          {data.member_count} source{data.member_count === 1 ? "" : "s"}
          {data.posted_at
            ? ` · Posted ${relativeTime(data.posted_at)}${postedAbsolute ? ` (${postedAbsolute})` : ""}`
            : ""}
        </p>
      </header>

      <section>
        <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">
          Sources
        </h2>
        <div className="space-y-2">
          {data.members.map((m) => (
            <PortalLink
              key={m.job_id}
              portalId={m.portal_id}
              portalName={m.portal_name}
              filename={m.portal_icon_filename}
              url={m.canonical_url}
            />
          ))}
        </div>
      </section>

      {data.description_markdown && (
        <section>
          <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">
            About this role
          </h2>
          <div className="prose prose-sm max-w-none">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              rehypePlugins={[[rehypeSanitize, sanitizeSchema]]}
              components={{
                a: (p) => <a {...p} target="_blank" rel="noopener nofollow" />,
              }}
            >
              {data.description_markdown}
            </ReactMarkdown>
          </div>
        </section>
      )}

      {(salary ||
        data.salary_equity != null ||
        data.salary_commission != null) && (
        <section>
          <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">
            Compensation
          </h2>
          <ul className="text-sm space-y-1">
            {salary && <li>{salary}</li>}
            {data.salary_equity != null && (
              <li>Equity: {data.salary_equity ? "yes" : "no"}</li>
            )}
            {data.salary_commission != null && (
              <li>Commission: {data.salary_commission ? "yes" : "no"}</li>
            )}
          </ul>
        </section>
      )}

      {data.locations.length > 0 && (
        <section>
          <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">
            Location
          </h2>
          <ul className="text-sm space-y-1">
            {data.locations.map((l, i) => {
              const c = countryByCode(l.country_iso2 ?? undefined);
              const parts = [l.city, l.region, c?.name]
                .filter(Boolean)
                .join(", ");
              return (
                <li key={i}>
                  {l.is_primary ? <strong>Primary: </strong> : null}
                  {parts || l.raw_text}
                </li>
              );
            })}
            {data.relocation_offered != null && (
              <li>
                Relocation:{" "}
                {data.relocation_offered ? "offered" : "not offered"}
              </li>
            )}
            {data.visa_sponsorship && (
              <li>
                Visa sponsorship: {data.visa_sponsorship.replace("_", " ")}
              </li>
            )}
          </ul>
        </section>
      )}

      {(data.experience_min_years ||
        data.experience_max_years ||
        educationMin) && (
        <section>
          <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">
            Requirements
          </h2>
          <ul className="text-sm space-y-1">
            {(data.experience_min_years || data.experience_max_years) && (
              <li>
                Experience: {data.experience_min_years ?? "?"}
                {data.experience_max_years
                  ? `–${data.experience_max_years}`
                  : "+"}{" "}
                years
              </li>
            )}
            {educationMin && <li>Education minimum: {educationMin}</li>}
          </ul>
        </section>
      )}

      {data.skills && data.skills.length > 0 && (
        <section>
          <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">
            Skills
          </h2>
          <div className="flex flex-wrap gap-1.5">
            {data.skills.map((s) => (
              <Badge key={s} variant="outline">
                {s}
              </Badge>
            ))}
          </div>
        </section>
      )}

      {data.languages.length > 0 && (
        <section>
          <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">
            Languages
          </h2>
          <ul className="text-sm space-y-1">
            {data.languages.map((l, i) => (
              <li key={i}>
                {l.language_iso639_1.toUpperCase()} — {l.requirement}
                {l.level ? ` (${l.level})` : ""}
              </li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}

function NotFoundView() {
  return (
    <div className="p-8 text-center">
      <p className="text-muted-foreground">We couldn&apos;t find this job.</p>
      <Link href="/jobs" className="text-primary underline">
        Go back to results
      </Link>
    </div>
  );
}

function ErrorView({ onRetry }: { onRetry: () => void }) {
  return (
    <div className="p-8 text-center space-y-3">
      <p role="alert" className="text-muted-foreground">
        Something went wrong loading this job.
      </p>
      <Button variant="outline" size="sm" onClick={onRetry}>
        Retry
      </Button>
    </div>
  );
}

function SkeletonView() {
  return (
    <div className="mx-auto max-w-3xl px-4 sm:px-6 py-8 space-y-4">
      <Skeleton className="h-8 w-2/3" />
      <Skeleton className="h-5 w-1/3" />
      <Skeleton className="h-24 w-full" />
      <Skeleton className="h-32 w-full" />
    </div>
  );
}

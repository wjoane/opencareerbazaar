import type { ClusterFilters, IncludeUnknownField } from "./api";
import {
  EMPLOYMENT_OPTIONS,
  REMOTE_OPTIONS,
  SENIORITY_OPTIONS,
  CONTRACT_OPTIONS,
  VISA_OPTIONS,
  EDUCATION_OPTIONS,
} from "./filter-options";
import { countryByCode } from "@/lib/countries";
import { languageLabel } from "@/lib/languages";
import { formatSalary } from "@/lib/format";

type FilterChip = {
  id: string;
  label: string;
  remove: (f: ClusterFilters) => ClusterFilters;
};

export function labelOf<T extends string>(
  opts: readonly { value: T; label: string }[],
  value: string,
): string {
  return opts.find((o) => o.value === value)?.label ?? value;
}

function dropValue(
  f: ClusterFilters,
  key: keyof ClusterFilters,
  value: string,
): ClusterFilters {
  const rest = ((f[key] as unknown as string[] | undefined) ?? []).filter(
    (x) => x !== value,
  );
  const next = { ...f } as Record<string, unknown>;
  if (rest.length) next[key] = rest;
  else delete next[key];
  return next as ClusterFilters;
}

function dropLanguage(f: ClusterFilters, iso: string): ClusterFilters {
  const rest = (f.languages ?? []).filter((l) => l.language_iso639_1 !== iso);
  const next = { ...f };
  if (rest.length) next.languages = rest;
  else delete next.languages;
  return next;
}

function dropKeys(
  f: ClusterFilters,
  keys: (keyof ClusterFilters)[],
): ClusterFilters {
  const next: ClusterFilters = { ...f };
  for (const k of keys) delete next[k];
  return next;
}

const INCLUDE_UNKNOWN_LABEL: Record<IncludeUnknownField, string> = {
  employment_type: "+unknown employment type",
  seniority: "+unknown seniority",
  remote_policy: "+unknown remote policy",
  contract_term: "+unknown contract term",
  visa_sponsorship: "+unknown visa",
  education_min: "+unknown education",
  salary: "+no salary",
  country: "+no country",
  skills: "+no skills",
  language: "+no language",
};

/**
 * Flattens the active filter set into individually removable chips for the
 * active-filters row. Multi-value filters yield one chip per value; salary is a
 * single chip that clears all four salary fields together.
 */
export function toFilterChips(f: ClusterFilters): FilterChip[] {
  const chips: FilterChip[] = [];
  const arrayChips = <T extends string>(
    key: keyof ClusterFilters,
    values: T[] | undefined,
    label: (v: T) => string,
  ) => {
    (values ?? []).forEach((v) =>
      chips.push({
        id: `${String(key)}:${v}`,
        label: label(v),
        remove: (cur) => dropValue(cur, key, v),
      }),
    );
  };

  if (f.q) {
    chips.push({
      id: "q",
      label: `“${f.q}”`,
      remove: (cur) => dropKeys(cur, ["q"]),
    });
  }
  arrayChips("portal_ids", f.portal_ids, (v) => `Portal: ${v}`);
  arrayChips("employment_type", f.employment_type, (v) =>
    labelOf(EMPLOYMENT_OPTIONS, v),
  );
  arrayChips("remote_policy", f.remote_policy, (v) =>
    labelOf(REMOTE_OPTIONS, v),
  );
  arrayChips("seniority", f.seniority, (v) => labelOf(SENIORITY_OPTIONS, v));
  arrayChips("contract_term", f.contract_term, (v) =>
    labelOf(CONTRACT_OPTIONS, v),
  );
  arrayChips(
    "visa_sponsorship",
    f.visa_sponsorship,
    (v) => `Visa: ${labelOf(VISA_OPTIONS, v)}`,
  );
  arrayChips("country_iso2", f.country_iso2, (v) => {
    const c = countryByCode(v);
    return c ? `${c.flag} ${c.code}` : v;
  });

  if (f.education_min) {
    chips.push({
      id: "education_min",
      label: `${labelOf(EDUCATION_OPTIONS, f.education_min)}+`,
      remove: (cur) => dropKeys(cur, ["education_min"]),
    });
  }

  if (f.salary_currency && f.salary_period) {
    chips.push({
      id: "salary",
      label:
        formatSalary(
          f.salary_min ?? null,
          f.salary_max ?? null,
          f.salary_currency,
          f.salary_period,
        ) ?? `${f.salary_currency} · ${f.salary_period}`,
      remove: (cur) =>
        dropKeys(cur, [
          "salary_min",
          "salary_max",
          "salary_currency",
          "salary_period",
        ]),
    });
  }

  arrayChips("skills", f.skills, (v) => v);
  arrayChips("skills_exclude", f.skills_exclude, (v) => `not ${v}`);
  (f.languages ?? []).forEach((l) =>
    chips.push({
      id: `languages:${l.language_iso639_1}`,
      label: languageLabel(l.language_iso639_1, l.level),
      remove: (cur) => dropLanguage(cur, l.language_iso639_1),
    }),
  );
  arrayChips(
    "include_unknown",
    f.include_unknown,
    (v) => INCLUDE_UNKNOWN_LABEL[v as IncludeUnknownField],
  );

  return chips;
}

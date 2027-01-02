import type {
  ClusterFilters,
  EmploymentType,
  Seniority,
  RemotePolicy,
  ContractTerm,
  VisaSponsorship,
  EducationLevel,
  SalaryPeriod,
  CefrLevel,
  LanguageFilter,
  SortField,
  SortDirection,
  IncludeUnknownField,
} from "./api";

const csv = (s: string | null) =>
  s
    ? s
        .split(",")
        .map((v) => v.trim())
        .filter(Boolean)
    : undefined;

const EMPLOYMENT_TYPES: EmploymentType[] = [
  "full_time",
  "part_time",
  "contract",
  "internship",
  "temporary",
  "freelance",
  "volunteer",
];
const SENIORITIES: Seniority[] = [
  "intern",
  "junior",
  "mid",
  "senior",
  "lead",
  "principal",
  "staff",
  "director",
  "executive",
];
const REMOTE_POLICIES: RemotePolicy[] = ["remote", "hybrid", "onsite"];
const CONTRACT_TERMS: ContractTerm[] = [
  "permanent",
  "fixed_term",
  "temporary",
  "seasonal",
  "apprenticeship",
];
const VISA: VisaSponsorship[] = ["offered", "not_offered", "case_by_case"];
const EDUCATION: EducationLevel[] = [
  "none",
  "high_school",
  "associate",
  "bachelor",
  "master",
  "phd",
];
const PERIODS: SalaryPeriod[] = [
  "yearly",
  "monthly",
  "weekly",
  "daily",
  "hourly",
  "one_time",
];
const CEFR_LEVELS: CefrLevel[] = ["a1", "a2", "b1", "b2", "c1", "c2", "native"];
const INCLUDE_UNKNOWN: IncludeUnknownField[] = [
  "employment_type",
  "seniority",
  "remote_policy",
  "contract_term",
  "visa_sponsorship",
  "education_min",
  "salary",
  "country",
  "skills",
  "language",
];
const SORT_FIELDS: SortField[] = [
  "posted_at",
  "member_count",
  "salary_min",
  "created_at",
];

const filterEnum = <T extends string>(
  allowed: readonly T[],
  vals: string[] | undefined,
): T[] | undefined => {
  if (!vals) return undefined;
  const ok = vals.filter((v): v is T =>
    (allowed as readonly string[]).includes(v),
  );
  return ok.length ? ok : undefined;
};

/**
 * Codec for the `lang` URL param: comma-separated `<iso>[:<level>]` segments
 * (e.g. `en,de:b2`). Malformed segments — bad ISO code, unknown CEFR level, or
 * extra colons — are dropped rather than rejecting the whole param, and a
 * language may appear at most once (first occurrence wins).
 */
function parseLanguages(raw: string | null): LanguageFilter[] | undefined {
  const segments = csv(raw);
  if (!segments) return undefined;
  const out: LanguageFilter[] = [];
  const seen = new Set<string>();
  for (const segment of segments) {
    const [isoRaw, levelRaw, ...extra] = segment.split(":");
    if (extra.length) continue;
    const iso = isoRaw.trim().toLowerCase();
    if (!/^[a-z]{2}$/.test(iso) || seen.has(iso)) continue;
    let level: CefrLevel | undefined;
    if (levelRaw !== undefined) {
      const candidate = levelRaw.trim().toLowerCase();
      if (!(CEFR_LEVELS as string[]).includes(candidate)) continue;
      level = candidate as CefrLevel;
    }
    seen.add(iso);
    out.push(
      level ? { language_iso639_1: iso, level } : { language_iso639_1: iso },
    );
  }
  return out.length ? out : undefined;
}

function serializeLanguages(
  languages: LanguageFilter[] | undefined,
): string | undefined {
  if (!languages?.length) return undefined;
  return languages
    .map((l) =>
      l.level ? `${l.language_iso639_1}:${l.level}` : l.language_iso639_1,
    )
    .join(",");
}

export type FilterState = {
  filters: ClusterFilters;
  sort: { field: SortField; direction: SortDirection };
  page: number;
};

export const defaultState: FilterState = {
  filters: {},
  sort: { field: "posted_at", direction: "desc" },
  page: 1,
};

/**
 * Drops incomplete salary context. The backend applies a salary predicate only
 * when both salary_currency and salary_period are set, so a lone currency or
 * period (e.g. from a hand-edited URL or a half-filled form) must not survive
 * into URL state, the API request, or the active-filter chips — otherwise the UI
 * shows a salary filter that has no effect.
 */
function normalizeFilters(f: ClusterFilters): ClusterFilters {
  const next = { ...f };
  const hasSalaryContext =
    f.salary_currency != null ||
    f.salary_period != null ||
    f.salary_min != null ||
    f.salary_max != null;
  if (hasSalaryContext && !(f.salary_currency && f.salary_period)) {
    delete next.salary_currency;
    delete next.salary_period;
    delete next.salary_min;
    delete next.salary_max;
  }
  if (next.include_unknown?.length) {
    const activeFields = new Set<IncludeUnknownField>();
    if (next.employment_type?.length) activeFields.add("employment_type");
    if (next.seniority?.length) activeFields.add("seniority");
    if (next.remote_policy?.length) activeFields.add("remote_policy");
    if (next.contract_term?.length) activeFields.add("contract_term");
    if (next.visa_sponsorship?.length) activeFields.add("visa_sponsorship");
    if (next.education_min != null) activeFields.add("education_min");
    if (next.salary_currency && next.salary_period) activeFields.add("salary");
    if (next.country_iso2?.length) activeFields.add("country");
    if (next.skills?.length) activeFields.add("skills");
    if (next.languages?.length) activeFields.add("language");
    const filtered = next.include_unknown.filter((f) => activeFields.has(f));
    if (filtered.length) next.include_unknown = filtered;
    else delete next.include_unknown;
  }
  return next;
}

export type FilterErrors = { salary?: string; skills?: string };

/**
 * Field-level validation for the advanced filters form. Mirrors the backend
 * guards (salary min ≤ max; a skill may not appear in both skills and
 * skills_exclude) so Apply can be blocked before an invalid URL is generated.
 */
export function validateFilters(f: ClusterFilters): FilterErrors {
  const errors: FilterErrors = {};
  if (
    f.salary_min != null &&
    f.salary_max != null &&
    f.salary_min > f.salary_max
  ) {
    errors.salary = "Minimum salary must be less than or equal to maximum.";
  }
  if (f.skills && f.skills_exclude) {
    const inc = new Set(f.skills);
    const overlap = f.skills_exclude.filter((s) => inc.has(s));
    if (overlap.length) {
      errors.skills = `A skill can't be in both must-have and must-not-have: ${overlap.join(", ")}`;
    }
  }
  return errors;
}

export function parseSearchParams(sp: URLSearchParams): FilterState {
  const f: ClusterFilters = {};
  f.q = sp.get("q")?.trim() || undefined;
  f.portal_ids = csv(sp.get("portal"));
  f.employment_type = filterEnum(
    EMPLOYMENT_TYPES,
    csv(sp.get("employment_type")),
  );
  f.seniority = filterEnum(SENIORITIES, csv(sp.get("seniority")));
  f.remote_policy = filterEnum(REMOTE_POLICIES, csv(sp.get("remote_policy")));
  f.contract_term = filterEnum(CONTRACT_TERMS, csv(sp.get("contract_term")));
  f.visa_sponsorship = filterEnum(VISA, csv(sp.get("visa_sponsorship")));
  const edu = sp.get("education_min");
  if (edu && (EDUCATION as string[]).includes(edu))
    f.education_min = edu as EducationLevel;
  f.country_iso2 = csv(sp.get("country_iso2"))?.map((c) => c.toUpperCase());
  f.skills = csv(sp.get("skills"))?.map((s) => s.toLowerCase());
  f.skills_exclude = csv(sp.get("skills_exclude"))?.map((s) => s.toLowerCase());
  f.languages = parseLanguages(sp.get("lang"));
  f.include_unknown = filterEnum(
    INCLUDE_UNKNOWN,
    csv(sp.get("include_unknown")),
  );

  const min = sp.get("salary_min");
  if (min) f.salary_min = Number(min);
  const max = sp.get("salary_max");
  if (max) f.salary_max = Number(max);
  const cur = sp.get("salary_currency");
  if (cur) f.salary_currency = cur.toUpperCase();
  const per = sp.get("salary_period");
  if (per && (PERIODS as string[]).includes(per))
    f.salary_period = per as SalaryPeriod;

  if (f.skills && f.skills_exclude) {
    const inc = new Set(f.skills);
    const overlap = f.skills_exclude.filter((s) => inc.has(s));
    if (overlap.length)
      throw new Error(`skills/skills_exclude overlap: ${overlap.join(", ")}`);
  }

  const sortRaw = sp.get("sort") ?? "posted_at.desc";
  const [field, dir] = sortRaw.split(".") as [SortField, SortDirection];
  const sort =
    (SORT_FIELDS as string[]).includes(field) &&
    (dir === "asc" || dir === "desc")
      ? { field, direction: dir }
      : defaultState.sort;

  const pageRaw = Number(sp.get("page"));
  const page =
    Number.isFinite(pageRaw) && pageRaw >= 1 ? Math.floor(pageRaw) : 1;

  (Object.keys(f) as (keyof ClusterFilters)[]).forEach(
    (k) => f[k] === undefined && delete f[k],
  );

  return { filters: normalizeFilters(f), sort, page };
}

export function toSearchParams(state: FilterState): URLSearchParams {
  const sp = new URLSearchParams();
  const f = normalizeFilters(state.filters);
  const setList = (key: string, val?: string[]) =>
    val && val.length && sp.set(key, val.join(","));
  if (f.q) sp.set("q", f.q);
  setList("portal", f.portal_ids);
  setList("employment_type", f.employment_type);
  setList("seniority", f.seniority);
  setList("remote_policy", f.remote_policy);
  setList("contract_term", f.contract_term);
  setList("visa_sponsorship", f.visa_sponsorship);
  setList("country_iso2", f.country_iso2);
  setList("skills", f.skills);
  setList("skills_exclude", f.skills_exclude);
  const lang = serializeLanguages(f.languages);
  if (lang) sp.set("lang", lang);
  setList("include_unknown", f.include_unknown);
  if (f.education_min) sp.set("education_min", f.education_min);
  if (f.salary_min != null) sp.set("salary_min", String(f.salary_min));
  if (f.salary_max != null) sp.set("salary_max", String(f.salary_max));
  if (f.salary_currency) sp.set("salary_currency", f.salary_currency);
  if (f.salary_period) sp.set("salary_period", f.salary_period);
  if (state.sort.field !== "posted_at" || state.sort.direction !== "desc") {
    sp.set("sort", `${state.sort.field}.${state.sort.direction}`);
  }
  if (state.page !== 1) sp.set("page", String(state.page));
  return sp;
}

export function toApiRequest(state: FilterState, limit = 20) {
  return {
    filters: state.filters,
    sort: state.sort,
    page: { limit, offset: (state.page - 1) * limit },
  };
}

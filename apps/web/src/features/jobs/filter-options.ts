import type {
  EmploymentType,
  RemotePolicy,
  Seniority,
  ContractTerm,
  VisaSponsorship,
  EducationLevel,
  CefrLevel,
  SalaryPeriod,
  SortField,
  SortDirection,
} from "./api";

type Option<T extends string> = { value: T; label: string };

/**
 * Derives a display-ordered option list from an exhaustive label map. Because
 * each map is typed as `Record<Enum, string>`, a value the backend enum gains
 * or drops becomes a compile error here rather than silent UI drift.
 */
const toOptions = <T extends string>(labels: Record<T, string>): Option<T>[] =>
  (Object.entries(labels) as [T, string][]).map(([value, label]) => ({
    value,
    label,
  }));

const EMPLOYMENT_LABELS: Record<EmploymentType, string> = {
  full_time: "Full-time",
  part_time: "Part-time",
  contract: "Contract",
  internship: "Internship",
  temporary: "Temporary",
  freelance: "Freelance",
  volunteer: "Volunteer",
};
export const EMPLOYMENT_OPTIONS = toOptions(EMPLOYMENT_LABELS);

const REMOTE_LABELS: Record<RemotePolicy, string> = {
  remote: "Remote",
  hybrid: "Hybrid",
  onsite: "Onsite",
};
export const REMOTE_OPTIONS = toOptions(REMOTE_LABELS);

const SENIORITY_LABELS: Record<Seniority, string> = {
  intern: "Intern",
  junior: "Junior",
  mid: "Mid",
  senior: "Senior",
  lead: "Lead",
  principal: "Principal",
  staff: "Staff",
  director: "Director",
  executive: "Executive",
};
export const SENIORITY_OPTIONS = toOptions(SENIORITY_LABELS);

const CONTRACT_LABELS: Record<ContractTerm, string> = {
  permanent: "Permanent",
  fixed_term: "Fixed term",
  temporary: "Temporary",
  seasonal: "Seasonal",
  apprenticeship: "Apprenticeship",
};
export const CONTRACT_OPTIONS = toOptions(CONTRACT_LABELS);

const VISA_LABELS: Record<VisaSponsorship, string> = {
  offered: "Offered",
  not_offered: "Not offered",
  case_by_case: "Case by case",
};
export const VISA_OPTIONS = toOptions(VISA_LABELS);

/**
 * Education is a *minimum* filter, so the `none` sentinel ("no requirement") is
 * intentionally excluded: selecting it would match every job and act as no
 * filter at all. The `Exclude` keeps drift protection for every real level.
 */
const EDUCATION_LABELS: Record<Exclude<EducationLevel, "none">, string> = {
  high_school: "High school",
  associate: "Associate",
  bachelor: "Bachelor",
  master: "Master",
  phd: "PhD",
};
export const EDUCATION_OPTIONS = toOptions(EDUCATION_LABELS);

const LANGUAGE_LEVEL_LABELS: Record<CefrLevel, string> = {
  a1: "A1",
  a2: "A2",
  b1: "B1",
  b2: "B2",
  c1: "C1",
  c2: "C2",
  native: "Native",
};
export const LANGUAGE_LEVEL_OPTIONS = toOptions(LANGUAGE_LEVEL_LABELS);

export const CURRENCY_OPTIONS = [
  "EUR",
  "USD",
  "GBP",
  "CAD",
  "CHF",
  "AUD",
  "JPY",
];

/**
 * The salary-period filter dropdown lists recurring periods only; `one_time`
 * exists in the backend enum (and so in the union) but a one-off payout is not
 * a meaningful salary-range filter. The `Exclude` still guards recurring drift.
 */
const PERIOD_LABELS: Record<Exclude<SalaryPeriod, "one_time">, string> = {
  yearly: "yearly",
  monthly: "monthly",
  weekly: "weekly",
  daily: "daily",
  hourly: "hourly",
};
export const PERIOD_OPTIONS = Object.keys(PERIOD_LABELS) as SalaryPeriod[];

export const SORT_OPTIONS: {
  value: `${SortField}.${SortDirection}`;
  label: string;
}[] = [
  { value: "posted_at.desc", label: "Newest" },
  { value: "member_count.desc", label: "Most sources" },
  { value: "salary_min.desc", label: "Highest salary" },
];

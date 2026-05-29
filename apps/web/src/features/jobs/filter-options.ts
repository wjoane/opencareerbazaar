import type {
  EmploymentType, RemotePolicy, Seniority, ContractTerm,
  VisaSponsorship, EducationLevel, SalaryPeriod, SortField, SortDirection,
} from "./api";

export type Option<T extends string> = { value: T; label: string };

export const EMPLOYMENT_OPTIONS: Option<EmploymentType>[] = [
  { value: "full_time", label: "Full-time" },
  { value: "part_time", label: "Part-time" },
  { value: "contract", label: "Contract" },
  { value: "internship", label: "Internship" },
  { value: "freelance", label: "Freelance" },
  { value: "temporary", label: "Temporary" },
  { value: "apprenticeship", label: "Apprenticeship" },
  { value: "seasonal", label: "Seasonal" },
];

export const REMOTE_OPTIONS: Option<RemotePolicy>[] = [
  { value: "remote", label: "Remote" },
  { value: "hybrid", label: "Hybrid" },
  { value: "onsite", label: "Onsite" },
];

export const SENIORITY_OPTIONS: Option<Seniority>[] = [
  { value: "intern", label: "Intern" }, { value: "junior", label: "Junior" }, { value: "mid", label: "Mid" },
  { value: "senior", label: "Senior" }, { value: "lead", label: "Lead" }, { value: "principal", label: "Principal" },
  { value: "staff", label: "Staff" }, { value: "manager", label: "Manager" }, { value: "director", label: "Director" },
  { value: "executive", label: "Executive" },
];

export const CONTRACT_OPTIONS: Option<ContractTerm>[] = [
  { value: "permanent", label: "Permanent" }, { value: "fixed_term", label: "Fixed term" },
  { value: "apprenticeship", label: "Apprenticeship" }, { value: "seasonal", label: "Seasonal" },
];

export const VISA_OPTIONS: Option<VisaSponsorship>[] = [
  { value: "offered", label: "Offered" }, { value: "not_offered", label: "Not offered" },
];

export const EDUCATION_OPTIONS: Option<EducationLevel>[] = [
  { value: "high_school", label: "High school" }, { value: "associate", label: "Associate" },
  { value: "bachelor", label: "Bachelor" }, { value: "master", label: "Master" }, { value: "phd", label: "PhD" },
];

export const CURRENCY_OPTIONS = ["EUR", "USD", "GBP", "CAD", "CHF", "AUD", "JPY"];

export const PERIOD_OPTIONS: SalaryPeriod[] = ["yearly", "monthly", "weekly", "daily", "hourly"];

export const SORT_OPTIONS: { value: `${SortField}.${SortDirection}`; label: string }[] = [
  { value: "posted_at.desc", label: "Newest" },
  { value: "member_count.desc", label: "Most sources" },
  { value: "salary_min.desc", label: "Highest salary" },
];

import { apiFetch } from "@/lib/api-client";

export type EmploymentType =
  | "full_time"
  | "part_time"
  | "contract"
  | "internship"
  | "temporary"
  | "freelance"
  | "volunteer";
export type Seniority =
  | "intern"
  | "junior"
  | "mid"
  | "senior"
  | "lead"
  | "principal"
  | "staff"
  | "director"
  | "executive";
export type RemotePolicy = "remote" | "hybrid" | "onsite";
export type ContractTerm =
  | "permanent"
  | "fixed_term"
  | "temporary"
  | "seasonal"
  | "apprenticeship";
export type VisaSponsorship = "offered" | "not_offered" | "case_by_case";
export type EducationLevel =
  | "none"
  | "high_school"
  | "associate"
  | "bachelor"
  | "master"
  | "phd";
export type SalaryPeriod =
  | "yearly"
  | "monthly"
  | "weekly"
  | "daily"
  | "hourly"
  | "one_time";
export type CefrLevel = "a1" | "a2" | "b1" | "b2" | "c1" | "c2" | "native";

export type IncludeUnknownField =
  | "employment_type"
  | "seniority"
  | "remote_policy"
  | "contract_term"
  | "visa_sponsorship"
  | "education_min"
  | "salary"
  | "country"
  | "skills"
  | "language";

export type SortField =
  | "posted_at"
  | "member_count"
  | "salary_min"
  | "created_at";
export type SortDirection = "asc" | "desc";

export interface LanguageFilter {
  language_iso639_1: string;
  level?: CefrLevel;
}

export interface ClusterFilters {
  q?: string;
  portal_ids?: string[];
  employment_type?: EmploymentType[];
  seniority?: Seniority[];
  remote_policy?: RemotePolicy[];
  contract_term?: ContractTerm[];
  visa_sponsorship?: VisaSponsorship[];
  education_min?: EducationLevel;
  salary_min?: number;
  salary_max?: number;
  salary_currency?: string;
  salary_period?: SalaryPeriod;
  country_iso2?: string[];
  skills?: string[];
  skills_exclude?: string[];
  languages?: LanguageFilter[];
  include_unknown?: IncludeUnknownField[];
}

interface ClusterSearchRequest {
  filters?: ClusterFilters;
  sort?: { field: SortField; direction: SortDirection };
  page?: { limit: number; offset: number };
}

export interface ClusterLocationSummary {
  country_iso2: string | null;
  city: string | null;
  is_primary: boolean;
}

export interface ClusterSourcePortalSummary {
  portal_id: string;
  portal_name: string;
  portal_icon_filename: string | null;
}

export interface ClusterSummary {
  id: string;
  title: string;
  member_count: number;
  posted_at: string | null;
  employment_type: EmploymentType | null;
  seniority: Seniority | null;
  remote_policy: RemotePolicy | null;
  salary_min: string | null;
  salary_max: string | null;
  salary_currency: string | null;
  salary_period: SalaryPeriod | null;
  locations: ClusterLocationSummary[];
  skills: string[] | null;
  source_portals: ClusterSourcePortalSummary[];
}

interface ClusterSearchResponse {
  total: number;
  limit: number;
  offset: number;
  items: ClusterSummary[];
}

interface ClusterMemberJob {
  job_id: string;
  canonical_url: string;
  portal_id: string;
  portal_name: string;
  portal_icon_filename: string | null;
}

interface ClusterLocationDetail {
  country_iso2: string | null;
  region: string | null;
  city: string | null;
  raw_text: string;
  is_primary: boolean;
}

interface ClusterLanguageDetail {
  language_iso639_1: string;
  level: CefrLevel | null;
  requirement: string;
  raw_text: string;
}

interface ClusterDetailResponse {
  id: string;
  title: string;
  description_markdown: string;
  description_plain: string | null;
  posted_at: string | null;
  valid_through: string | null;
  language_of_listing: string | null;
  employment_type: EmploymentType | null;
  contract_term: ContractTerm | null;
  seniority: Seniority | null;
  category: string | null;
  job_team: string | null;
  job_department: string | null;
  remote_policy: RemotePolicy | null;
  salary_min: string | null;
  salary_max: string | null;
  salary_currency: string | null;
  salary_period: SalaryPeriod | null;
  salary_equity: boolean | null;
  salary_commission: boolean | null;
  experience_min_years: string | null;
  experience_max_years: string | null;
  education_min: EducationLevel | null;
  skills: string[] | null;
  member_count: number;
  members: ClusterMemberJob[];
  locations: ClusterLocationDetail[];
  languages: ClusterLanguageDetail[];
  visa_sponsorship: VisaSponsorship | null;
  relocation_offered: boolean | null;
  created_at: string;
  updated_at: string;
}

export function searchClusters(
  req: ClusterSearchRequest,
): Promise<ClusterSearchResponse> {
  return apiFetch<ClusterSearchResponse>("/api/v1/clusters/search", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

export function listClusterPortals(): Promise<{
  portals: ClusterSourcePortalSummary[];
}> {
  return apiFetch("/api/v1/clusters/portals");
}

export function getCluster(id: string): Promise<ClusterDetailResponse> {
  return apiFetch<ClusterDetailResponse>(`/api/v1/clusters/${id}`);
}

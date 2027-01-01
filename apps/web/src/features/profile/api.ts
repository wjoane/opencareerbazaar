import { apiFetch } from "@/lib/api-client";

export interface ContactInfo {
  name: string | null;
  email: string | null;
  phone: string | null;
  location: string | null;
  links: string[];
}

export interface WorkExperience {
  employer: string | null;
  title: string | null;
  start_date: string | null;
  end_date: string | null;
  description: string | null;
  skills: string[];
}

export interface EducationEntry {
  institution: string | null;
  degree: string | null;
  field_of_study: string | null;
  start_year: number | null;
  end_year: number | null;
  notes: string | null;
}

export interface Certification {
  name: string | null;
  issuer: string | null;
  year: number | null;
}

export interface LanguageSkill {
  language: string | null;
  level: string | null;
}

export interface ProfileData {
  contact: ContactInfo | null;
  summary: string | null;
  work_experience: WorkExperience[];
  education: EducationEntry[];
  certifications: Certification[];
  languages: LanguageSkill[];
  skills: string[];
}

type ResumeParseStatus = "uploaded" | "parsed" | "parse_failed";
export type ProfileStatus =
  | "empty"
  | "extracting"
  | "extraction_failed"
  | "ready"
  | "finalized";

interface ResumeResponse {
  id: string;
  original_filename: string;
  content_type: string;
  file_size_bytes: number;
  parse_status: ResumeParseStatus;
  parse_error: string | null;
  created_at: string;
}

export interface ProfileResponse {
  id: string;
  name: string;
  status: ProfileStatus;
  version: number | null;
  data: ProfileData | null;
  finalized_at: string | null;
  updated_at: string;
}

interface UploadResumeResponse {
  resume: ResumeResponse;
  profile: ProfileResponse;
}

export function uploadResume(
  file: File,
  profileId?: string,
): Promise<UploadResumeResponse> {
  const form = new FormData();
  form.append("file", file);
  if (profileId) form.append("profile_id", profileId);
  return apiFetch("/api/v1/resumes", { method: "POST", body: form });
}

export function listProfiles(): Promise<{ profiles: ProfileResponse[] }> {
  return apiFetch("/api/v1/profiles");
}

export function getProfile(id: string): Promise<ProfileResponse> {
  return apiFetch(`/api/v1/profiles/${id}`);
}

export function patchProfile(
  id: string,
  data: ProfileData,
): Promise<ProfileResponse> {
  return apiFetch(`/api/v1/profiles/${id}`, {
    method: "PATCH",
    body: JSON.stringify({ data }),
  });
}

export function extractProfile(id: string): Promise<{ status: string }> {
  return apiFetch(`/api/v1/profiles/${id}/extract`, { method: "POST" });
}

export function finalizeProfile(id: string): Promise<ProfileResponse> {
  return apiFetch(`/api/v1/profiles/${id}/finalize`, { method: "POST" });
}

export function duplicateProfile(id: string): Promise<ProfileResponse> {
  return apiFetch(`/api/v1/profiles/${id}/duplicate`, { method: "POST" });
}

export function deleteProfile(id: string): Promise<void> {
  return apiFetch(`/api/v1/profiles/${id}`, { method: "DELETE" });
}

export const EMPTY_PROFILE_DATA: ProfileData = {
  contact: null,
  summary: null,
  work_experience: [],
  education: [],
  certifications: [],
  languages: [],
  skills: [],
};

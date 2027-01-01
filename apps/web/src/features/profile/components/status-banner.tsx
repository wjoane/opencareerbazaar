import type { ProfileStatus } from "../api";

const MESSAGES: Record<ProfileStatus, string> = {
  empty: "No extracted data yet — upload a resume to get started.",
  extracting:
    "Extracting your profile from the resume… this page updates automatically.",
  extraction_failed:
    "Extraction failed. You can retry, or fill the profile in manually below.",
  ready:
    "Your profile is ready. Review the data below and correct anything that is off.",
  finalized:
    "This profile is finalized and read-only. Duplicate it to keep iterating.",
};

export function StatusBanner({ status }: { status: ProfileStatus }) {
  return (
    <p className="rounded-md border px-4 py-2 text-sm" data-status={status}>
      {MESSAGES[status]}
    </p>
  );
}

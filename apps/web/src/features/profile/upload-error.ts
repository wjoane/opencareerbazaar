import { ApiError } from "@/lib/api-client";

/**
 * User-facing message for a failed resume upload.
 *
 * Only 422 is the user's file being rejected; 409 means the target profile is
 * finalized, and 503 means the document store or the extraction queue is down.
 * Telling the user to check their file there sends them to fix something that
 * is not broken.
 */
export function uploadErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 422) {
      return "Upload failed — check the file type and size, then try again.";
    }
    if (error.status === 409) {
      return "This profile is finalized and can no longer change. Duplicate it, then upload to the copy.";
    }
    if (error.status === 503) {
      return "Upload failed — the service is temporarily unavailable. Please try again in a moment.";
    }
  }
  return "Upload failed — please try again.";
}

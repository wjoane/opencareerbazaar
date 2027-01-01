const PARSE_ERROR_MESSAGES: Record<string, string> = {
  corrupt_file:
    "That file looks corrupted and could not be read. Re-export it and try uploading again.",
  encrypted_pdf:
    "That PDF is password-protected. Remove the password and upload it again.",
  no_extractable_text:
    "No readable text was found in that file — it may be a scanned image. Upload a text-based PDF or DOCX.",
};

const FALLBACK_MESSAGE =
  "That resume could not be parsed. Try a different PDF or DOCX file.";

/** Maps a stable backend `parse_error` reason code to a user-presentable message. */
export function parseFailureMessage(reason: string | null): string {
  return (
    (reason ? PARSE_ERROR_MESSAGES[reason] : undefined) ?? FALLBACK_MESSAGE
  );
}

export function ParseFailureNotice({ reason }: { reason: string | null }) {
  return <p className="text-sm text-red-600">{parseFailureMessage(reason)}</p>;
}

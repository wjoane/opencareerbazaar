type Language = { code: string; name: string };

export const LANGUAGES: readonly Language[] = [
  { code: "en", name: "English" },
  { code: "de", name: "German" },
  { code: "fr", name: "French" },
  { code: "es", name: "Spanish" },
  { code: "pt", name: "Portuguese" },
  { code: "it", name: "Italian" },
  { code: "nl", name: "Dutch" },
  { code: "pl", name: "Polish" },
  { code: "sv", name: "Swedish" },
  { code: "no", name: "Norwegian" },
  { code: "fi", name: "Finnish" },
  { code: "da", name: "Danish" },
  { code: "cs", name: "Czech" },
  { code: "ro", name: "Romanian" },
  { code: "el", name: "Greek" },
  { code: "ru", name: "Russian" },
  { code: "uk", name: "Ukrainian" },
  { code: "tr", name: "Turkish" },
  { code: "ar", name: "Arabic" },
  { code: "hi", name: "Hindi" },
  { code: "zh", name: "Chinese" },
  { code: "ja", name: "Japanese" },
  { code: "ko", name: "Korean" },
];

function languageByCode(code: string | null | undefined): Language | undefined {
  if (!code) return undefined;
  return LANGUAGES.find((l) => l.code === code.toLowerCase());
}

/**
 * Human label for a language filter entry, e.g. `German ≥ B2`. Falls back to the
 * raw ISO code for languages outside the curated list and omits the level suffix
 * when no minimum level is set. Shared by the filter chips and the filter sheet.
 */
export function languageLabel(code: string, level?: string | null): string {
  const name = languageByCode(code)?.name ?? code;
  return level ? `${name} ≥ ${level.toUpperCase()}` : name;
}

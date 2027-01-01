import { describe, it, expect } from "vitest";
import { toFilterChips } from "@/features/jobs/filter-chips";

describe("toFilterChips", () => {
  it("returns no chips for empty filters", () => {
    expect(toFilterChips({})).toEqual([]);
  });

  it("creates a chip per enum value with friendly labels", () => {
    const chips = toFilterChips({
      employment_type: ["full_time"],
      remote_policy: ["remote"],
    });
    expect(chips.map((c) => c.label)).toEqual(["Full-time", "Remote"]);
  });

  it("removes a single value from a multi-value filter", () => {
    const chips = toFilterChips({ employment_type: ["full_time", "contract"] });
    expect(
      chips[0].remove({ employment_type: ["full_time", "contract"] })
        .employment_type,
    ).toEqual(["contract"]);
  });

  it("drops the key entirely when removing the last value", () => {
    const chips = toFilterChips({ seniority: ["senior"] });
    expect(chips[0].remove({ seniority: ["senior"] })).toEqual({});
  });

  it("labels excluded skills distinctly and removes them", () => {
    const chips = toFilterChips({ skills_exclude: ["php"] });
    expect(chips[0].label).toMatch(/php/);
    expect(chips[0].remove({ skills_exclude: ["php"] })).toEqual({});
  });

  it("represents salary as one chip that clears every salary field", () => {
    const f = {
      salary_min: 50000,
      salary_max: 90000,
      salary_currency: "EUR",
      salary_period: "yearly",
    };
    const chip = toFilterChips(f).find((c) => c.id === "salary");
    expect(chip).toBeTruthy();
    expect(chip!.remove(f)).toEqual({});
  });

  it("labels include_unknown entries and removes them", () => {
    const chips = toFilterChips({ include_unknown: ["salary"] });
    expect(chips[0].label).toMatch(/salary/i);
    expect(chips[0].remove({ include_unknown: ["salary"] })).toEqual({});
  });

  it("omits the salary chip when only currency or only period is set", () => {
    expect(
      toFilterChips({ salary_currency: "EUR" }).find((c) => c.id === "salary"),
    ).toBeUndefined();
    expect(
      toFilterChips({ salary_period: "yearly" }).find((c) => c.id === "salary"),
    ).toBeUndefined();
  });

  it("shows a labeled salary chip when currency and period are both set without min/max", () => {
    const chip = toFilterChips({
      salary_currency: "EUR",
      salary_period: "yearly",
    }).find((c) => c.id === "salary");
    expect(chip).toBeTruthy();
    expect(chip!.label).toMatch(/EUR/);
  });

  it("preserves sibling values when removing one chip", () => {
    const next = toFilterChips({ skills: ["python", "go"] })[0].remove({
      skills: ["python", "go"],
    });
    expect(next.skills).toEqual(["go"]);
  });

  it("labels a language with its curated name and minimum level", () => {
    const chip = toFilterChips({
      languages: [{ language_iso639_1: "de", level: "b2" }],
    }).find((c) => c.id === "languages:de");
    expect(chip?.label).toBe("German ≥ B2");
  });

  it("omits the level suffix when a language has no minimum level", () => {
    const chip = toFilterChips({
      languages: [{ language_iso639_1: "en" }],
    }).find((c) => c.id === "languages:en");
    expect(chip?.label).toBe("English");
  });

  it("falls back to the raw ISO code for a language outside the curated list", () => {
    const chip = toFilterChips({
      languages: [{ language_iso639_1: "xx", level: "c1" }],
    }).find((c) => c.id === "languages:xx");
    expect(chip?.label).toBe("xx ≥ C1");
  });

  it("removes a single language while preserving the others", () => {
    const f = {
      languages: [
        { language_iso639_1: "de", level: "b2" as const },
        { language_iso639_1: "fr" },
      ],
    };
    const chip = toFilterChips(f).find((c) => c.id === "languages:de");
    expect(chip!.remove(f).languages).toEqual([{ language_iso639_1: "fr" }]);
  });

  it("drops the languages key entirely when removing the last language", () => {
    const f = {
      languages: [{ language_iso639_1: "de", level: "b2" as const }],
    };
    const chip = toFilterChips(f).find((c) => c.id === "languages:de");
    expect(chip!.remove(f)).toEqual({});
  });
});

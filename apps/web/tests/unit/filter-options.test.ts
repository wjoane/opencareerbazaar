import { describe, it, expect } from "vitest";
import {
  EMPLOYMENT_OPTIONS,
  REMOTE_OPTIONS,
  SENIORITY_OPTIONS,
  CONTRACT_OPTIONS,
  VISA_OPTIONS,
  EDUCATION_OPTIONS,
  LANGUAGE_LEVEL_OPTIONS,
  PERIOD_OPTIONS,
} from "@/features/jobs/filter-options";

const values = (opts: readonly { value: string }[]) => opts.map((o) => o.value);

/**
 * The `Record<Enum, string>` label maps in filter-options.ts make coverage a
 * compile-time guarantee. These runtime checks guard the `Object.entries`
 * derivation and pin the value sets to the backend `opencareerbazaar_shared.enums`
 * vocabulary so drift (like the historical apprenticeship/seasonal/manager
 * strays) fails loudly.
 */
describe("filter-options coverage", () => {
  it("EMPLOYMENT_OPTIONS matches EmploymentType exactly", () => {
    expect(new Set(values(EMPLOYMENT_OPTIONS))).toEqual(
      new Set([
        "full_time",
        "part_time",
        "contract",
        "internship",
        "temporary",
        "freelance",
        "volunteer",
      ]),
    );
    expect(values(EMPLOYMENT_OPTIONS)).not.toContain("apprenticeship");
    expect(values(EMPLOYMENT_OPTIONS)).not.toContain("seasonal");
  });

  it("SENIORITY_OPTIONS matches Seniority exactly (no 'manager')", () => {
    expect(new Set(values(SENIORITY_OPTIONS))).toEqual(
      new Set([
        "intern",
        "junior",
        "mid",
        "senior",
        "lead",
        "principal",
        "staff",
        "director",
        "executive",
      ]),
    );
    expect(values(SENIORITY_OPTIONS)).not.toContain("manager");
  });

  it("CONTRACT_OPTIONS matches ContractTerm exactly (includes 'temporary')", () => {
    expect(new Set(values(CONTRACT_OPTIONS))).toEqual(
      new Set([
        "permanent",
        "fixed_term",
        "temporary",
        "seasonal",
        "apprenticeship",
      ]),
    );
    expect(values(CONTRACT_OPTIONS)).toContain("temporary");
  });

  it("REMOTE_OPTIONS matches RemotePolicy exactly", () => {
    expect(new Set(values(REMOTE_OPTIONS))).toEqual(
      new Set(["remote", "hybrid", "onsite"]),
    );
  });

  it("VISA_OPTIONS matches VisaSponsorship exactly (includes 'case_by_case')", () => {
    expect(new Set(values(VISA_OPTIONS))).toEqual(
      new Set(["offered", "not_offered", "case_by_case"]),
    );
  });

  it("EDUCATION_OPTIONS covers every level except the 'none' sentinel", () => {
    expect(new Set(values(EDUCATION_OPTIONS))).toEqual(
      new Set(["high_school", "associate", "bachelor", "master", "phd"]),
    );
    expect(values(EDUCATION_OPTIONS)).not.toContain("none");
  });

  it("LANGUAGE_LEVEL_OPTIONS matches CefrLevel exactly", () => {
    expect(new Set(values(LANGUAGE_LEVEL_OPTIONS))).toEqual(
      new Set(["a1", "a2", "b1", "b2", "c1", "c2", "native"]),
    );
  });

  it("PERIOD_OPTIONS lists recurring periods, excluding 'one_time'", () => {
    expect(new Set(PERIOD_OPTIONS)).toEqual(
      new Set(["yearly", "monthly", "weekly", "daily", "hourly"]),
    );
    expect(PERIOD_OPTIONS).not.toContain("one_time");
  });

  it("every option list is non-empty with unique values and non-empty labels", () => {
    const lists = [
      EMPLOYMENT_OPTIONS,
      REMOTE_OPTIONS,
      SENIORITY_OPTIONS,
      CONTRACT_OPTIONS,
      VISA_OPTIONS,
      EDUCATION_OPTIONS,
      LANGUAGE_LEVEL_OPTIONS,
    ];
    for (const opts of lists) {
      expect(opts.length).toBeGreaterThan(0);
      expect(new Set(values(opts)).size).toBe(opts.length);
      for (const o of opts) expect(o.label.length).toBeGreaterThan(0);
    }
  });
});

import { describe, it, expect } from "vitest";
import {
  parseSearchParams,
  toSearchParams,
  defaultState,
} from "@/features/jobs/filter-schema";

describe("filter-schema URL codec", () => {
  it("defaults to empty filters, newest sort, page 1", () => {
    const s = parseSearchParams(new URLSearchParams());
    expect(s).toEqual(defaultState);
  });

  it("round-trips employment_type and remote_policy", () => {
    const s = parseSearchParams(
      new URLSearchParams(
        "employment_type=full_time,contract&remote_policy=remote",
      ),
    );
    expect(s.filters.employment_type).toEqual(["full_time", "contract"]);
    expect(s.filters.remote_policy).toEqual(["remote"]);
    expect(toSearchParams(s).toString()).toContain(
      "employment_type=full_time%2Ccontract",
    );
  });

  it("round-trips keywords and portals", () => {
    const s = parseSearchParams(
      new URLSearchParams("q=+python+kafka+&portal=remotive,lever"),
    );
    expect(s.filters).toEqual({
      q: "python kafka",
      portal_ids: ["remotive", "lever"],
    });
    expect(toSearchParams(s).toString()).toBe(
      "q=python+kafka&portal=remotive%2Clever",
    );
  });

  it("round-trips skills and skills_exclude", () => {
    const s = parseSearchParams(
      new URLSearchParams("skills=python,fastapi&skills_exclude=django"),
    );
    expect(s.filters.skills).toEqual(["python", "fastapi"]);
    expect(s.filters.skills_exclude).toEqual(["django"]);
  });

  it("rejects overlapping skills/skills_exclude (case-insensitive)", () => {
    expect(() =>
      parseSearchParams(
        new URLSearchParams("skills=Python&skills_exclude=python"),
      ),
    ).toThrow(/overlap/i);
  });

  it("parses page number and clamps to 1+", () => {
    expect(parseSearchParams(new URLSearchParams("page=3")).page).toBe(3);
    expect(parseSearchParams(new URLSearchParams("page=0")).page).toBe(1);
    expect(parseSearchParams(new URLSearchParams("page=-2")).page).toBe(1);
  });

  it("parses sort field and direction", () => {
    const s = parseSearchParams(new URLSearchParams("sort=member_count.desc"));
    expect(s.sort).toEqual({ field: "member_count", direction: "desc" });
  });

  it("parses include_unknown list", () => {
    const s = parseSearchParams(
      new URLSearchParams(
        "include_unknown=salary,seniority&seniority=senior&salary_currency=EUR&salary_period=yearly",
      ),
    );
    expect(s.filters.include_unknown).toEqual(["salary", "seniority"]);
  });

  it("omits defaults from serialized URL", () => {
    const s = defaultState;
    expect(toSearchParams(s).toString()).toBe("");
  });

  it("strips a currency-only salary context (backend applies salary only when both set)", () => {
    const s = parseSearchParams(new URLSearchParams("salary_currency=EUR"));
    expect(s.filters.salary_currency).toBeUndefined();
    expect(toSearchParams(s).toString()).toBe("");
  });

  it("strips a period-only salary context", () => {
    const s = parseSearchParams(new URLSearchParams("salary_period=yearly"));
    expect(s.filters.salary_period).toBeUndefined();
  });

  it("keeps a complete salary context", () => {
    const s = parseSearchParams(
      new URLSearchParams(
        "salary_currency=EUR&salary_period=yearly&salary_min=50000",
      ),
    );
    expect(s.filters.salary_currency).toBe("EUR");
    expect(s.filters.salary_period).toBe("yearly");
    expect(s.filters.salary_min).toBe(50000);
    expect(toSearchParams(s).toString()).toContain("salary_currency=EUR");
  });
});

describe("lang URL codec", () => {
  it("round-trips languages with and without levels", () => {
    const s = parseSearchParams(new URLSearchParams("lang=en,de:b2"));
    expect(s.filters.languages).toEqual([
      { language_iso639_1: "en" },
      { language_iso639_1: "de", level: "b2" },
    ]);
    expect(decodeURIComponent(toSearchParams(s).toString())).toContain(
      "lang=en,de:b2",
    );
  });

  it("normalizes ISO code and level casing", () => {
    const s = parseSearchParams(new URLSearchParams("lang=DE:B2"));
    expect(s.filters.languages).toEqual([
      { language_iso639_1: "de", level: "b2" },
    ]);
  });

  it("accepts the 'native' level", () => {
    const s = parseSearchParams(new URLSearchParams("lang=fr:native"));
    expect(s.filters.languages).toEqual([
      { language_iso639_1: "fr", level: "native" },
    ]);
  });

  it("drops malformed segments (bad ISO, unknown level, extra colons)", () => {
    const s = parseSearchParams(
      new URLSearchParams("lang=eng,de:z9,fr::b2,es:c1"),
    );
    expect(s.filters.languages).toEqual([
      { language_iso639_1: "es", level: "c1" },
    ]);
  });

  it("returns undefined when no valid language segment survives", () => {
    const s = parseSearchParams(new URLSearchParams("lang=zzz,de:z9"));
    expect(s.filters.languages).toBeUndefined();
  });

  it("de-duplicates a repeated language, keeping the first occurrence", () => {
    const s = parseSearchParams(new URLSearchParams("lang=de:b2,de:c1"));
    expect(s.filters.languages).toEqual([
      { language_iso639_1: "de", level: "b2" },
    ]);
  });

  it("omits lang from the serialized URL when no languages are set", () => {
    expect(
      toSearchParams(parseSearchParams(new URLSearchParams())).toString(),
    ).not.toContain("lang");
  });

  it("keeps include_unknown=language only while languages are active", () => {
    const active = parseSearchParams(
      new URLSearchParams("lang=de:b2&include_unknown=language"),
    );
    expect(active.filters.include_unknown).toEqual(["language"]);

    const orphaned = parseSearchParams(
      new URLSearchParams("include_unknown=language"),
    );
    expect(orphaned.filters.include_unknown).toBeUndefined();
  });
});

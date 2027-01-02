import { describe, it, expect } from "vitest";
import { validateFilters } from "@/features/jobs/filter-schema";

describe("validateFilters", () => {
  it("returns no errors for a valid filter set", () => {
    expect(
      validateFilters({
        salary_min: 1000,
        salary_max: 2000,
        skills: ["python"],
        skills_exclude: ["php"],
      }),
    ).toEqual({});
  });

  it("flags salary min greater than max", () => {
    expect(
      validateFilters({ salary_min: 5000, salary_max: 1000 }).salary,
    ).toMatch(/less than or equal/i);
  });

  it("allows min equal to max", () => {
    expect(
      validateFilters({ salary_min: 1000, salary_max: 1000 }).salary,
    ).toBeUndefined();
  });

  it("ignores salary when only one bound is set", () => {
    expect(validateFilters({ salary_min: 5000 }).salary).toBeUndefined();
    expect(validateFilters({ salary_max: 5000 }).salary).toBeUndefined();
  });

  it("flags skills that appear in both must-have and must-not-have", () => {
    expect(
      validateFilters({
        skills: ["python", "react"],
        skills_exclude: ["react"],
      }).skills,
    ).toMatch(/react/);
  });

  it("does not flag disjoint skill lists", () => {
    expect(
      validateFilters({ skills: ["python"], skills_exclude: ["php"] }).skills,
    ).toBeUndefined();
  });
});

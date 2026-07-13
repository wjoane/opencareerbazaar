import type { MatchItem, MatchListResponse } from "@/features/matching/api";

export function matchItem(overrides: Partial<MatchItem> = {}): MatchItem {
  return {
    id: "cluster-1",
    title: "Backend Engineer",
    member_count: 1,
    posted_at: null,
    employment_type: null,
    seniority: null,
    remote_policy: null,
    salary_min: null,
    salary_max: null,
    salary_currency: null,
    salary_period: null,
    locations: [],
    skills: null,
    source_portals: [],
    score: "0.800",
    subscores: { skills: 0.9, experience: 0.7 },
    rationale: "Strong skills overlap.",
    source: "llm",
    feedback: null,
    scored_at: "2026-07-01T00:00:00Z",
    ...overrides,
  };
}

export function matchList(
  items: MatchItem[],
  overrides: Partial<Omit<MatchListResponse, "items">> = {},
): MatchListResponse {
  return {
    total: items.length,
    limit: 100,
    offset: 0,
    threshold: 0.6,
    items,
    ...overrides,
  };
}

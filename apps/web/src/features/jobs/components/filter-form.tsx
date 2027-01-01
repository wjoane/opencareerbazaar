"use client";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Badge } from "@/components/ui/badge";
import { useState } from "react";
import { COUNTRIES, countryByCode } from "@/lib/countries";
import { LANGUAGES, languageLabel } from "@/lib/languages";
import { cn } from "@/lib/utils";
import { X } from "lucide-react";
import type { FilterErrors } from "../filter-schema";
import type {
  ClusterFilters,
  EmploymentType,
  RemotePolicy,
  Seniority,
  ContractTerm,
  VisaSponsorship,
  EducationLevel,
  SalaryPeriod,
  CefrLevel,
  LanguageFilter,
  IncludeUnknownField,
} from "../api";
import {
  EMPLOYMENT_OPTIONS,
  REMOTE_OPTIONS,
  SENIORITY_OPTIONS,
  CONTRACT_OPTIONS,
  VISA_OPTIONS,
  EDUCATION_OPTIONS,
  LANGUAGE_LEVEL_OPTIONS,
  CURRENCY_OPTIONS,
  PERIOD_OPTIONS,
} from "../filter-options";

/**
 * The complete set of cluster-filter form fields, shared between the job-browse
 * advanced filters sheet and the profile match-filter editor. Purely controlled:
 * the owner holds the ClusterFilters buffer and validation state.
 */
export function FilterFields({
  filters,
  errors,
  onChange,
}: {
  filters: ClusterFilters;
  errors: FilterErrors;
  onChange: (next: ClusterFilters) => void;
}) {
  const setF = <K extends keyof ClusterFilters>(k: K, v: ClusterFilters[K]) => {
    const next = { ...filters };
    if (v == null || (Array.isArray(v) && v.length === 0)) delete next[k];
    else next[k] = v;
    onChange(next);
  };
  const toggleEnum = <T extends string>(k: keyof ClusterFilters, val: T) => {
    const cur =
      ((filters as Record<string, unknown>)[k as string] as T[] | undefined) ??
      [];
    const next = cur.includes(val)
      ? cur.filter((x) => x !== val)
      : [...cur, val];
    setF(k, next.length ? (next as ClusterFilters[typeof k]) : undefined);
  };
  const toggleIncludeUnknown = (k: IncludeUnknownField, checked: boolean) => {
    const cur = filters.include_unknown ?? [];
    const next = checked
      ? Array.from(new Set([...cur, k]))
      : cur.filter((x) => x !== k);
    setF("include_unknown", next.length ? next : undefined);
  };

  return (
    <>
      <Group title="Job basics">
        <FieldLabel>Employment type</FieldLabel>
        <ChipGroup
          options={EMPLOYMENT_OPTIONS}
          value={filters.employment_type ?? []}
          onToggle={(v) => toggleEnum("employment_type", v as EmploymentType)}
        />
        <IncludeUnknownCheckbox
          field="employment_type"
          filters={filters}
          onToggle={toggleIncludeUnknown}
        />

        <FieldLabel className="mt-4">Seniority</FieldLabel>
        <ChipGroup
          options={SENIORITY_OPTIONS}
          value={filters.seniority ?? []}
          onToggle={(v) => toggleEnum("seniority", v as Seniority)}
        />
        <IncludeUnknownCheckbox
          field="seniority"
          filters={filters}
          onToggle={toggleIncludeUnknown}
        />

        <FieldLabel className="mt-4">Contract term</FieldLabel>
        <ChipGroup
          options={CONTRACT_OPTIONS}
          value={filters.contract_term ?? []}
          onToggle={(v) => toggleEnum("contract_term", v as ContractTerm)}
        />
        <IncludeUnknownCheckbox
          field="contract_term"
          filters={filters}
          onToggle={toggleIncludeUnknown}
        />
      </Group>

      <Group title="Location & work mode">
        <FieldLabel>Remote policy</FieldLabel>
        <ChipGroup
          options={REMOTE_OPTIONS}
          value={filters.remote_policy ?? []}
          onToggle={(v) => toggleEnum("remote_policy", v as RemotePolicy)}
        />
        <IncludeUnknownCheckbox
          field="remote_policy"
          filters={filters}
          onToggle={toggleIncludeUnknown}
        />

        <FieldLabel className="mt-4">Country</FieldLabel>
        <CountryField
          value={filters.country_iso2 ?? []}
          onChange={(v) => setF("country_iso2", v.length ? v : undefined)}
        />
        <IncludeUnknownCheckbox
          field="country"
          filters={filters}
          onToggle={toggleIncludeUnknown}
          label="Include jobs with no country"
        />

        <FieldLabel className="mt-4">Visa sponsorship</FieldLabel>
        <ChipGroup
          options={VISA_OPTIONS}
          value={filters.visa_sponsorship ?? []}
          onToggle={(v) => toggleEnum("visa_sponsorship", v as VisaSponsorship)}
        />
        <IncludeUnknownCheckbox
          field="visa_sponsorship"
          filters={filters}
          onToggle={toggleIncludeUnknown}
        />
      </Group>

      <Group title="Compensation">
        <div className="grid grid-cols-2 gap-3 mb-3">
          <div>
            <Label>Currency</Label>
            <Select
              value={filters.salary_currency ?? ""}
              onValueChange={(v) => setF("salary_currency", v || undefined)}
            >
              <SelectTrigger>
                <SelectValue placeholder="—" />
              </SelectTrigger>
              <SelectContent>
                {CURRENCY_OPTIONS.map((c) => (
                  <SelectItem key={c} value={c}>
                    {c}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div>
            <Label>Period</Label>
            <Select
              value={filters.salary_period ?? ""}
              onValueChange={(v) =>
                setF(
                  "salary_period",
                  (v || undefined) as SalaryPeriod | undefined,
                )
              }
            >
              <SelectTrigger>
                <SelectValue placeholder="—" />
              </SelectTrigger>
              <SelectContent>
                {PERIOD_OPTIONS.map((p) => (
                  <SelectItem key={p} value={p}>
                    {p}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <Label>Min</Label>
            <Input
              type="number"
              inputMode="numeric"
              disabled={!filters.salary_currency || !filters.salary_period}
              value={filters.salary_min ?? ""}
              onChange={(e) =>
                setF(
                  "salary_min",
                  e.target.value ? Number(e.target.value) : undefined,
                )
              }
            />
          </div>
          <div>
            <Label>Max</Label>
            <Input
              type="number"
              inputMode="numeric"
              disabled={!filters.salary_currency || !filters.salary_period}
              value={filters.salary_max ?? ""}
              onChange={(e) =>
                setF(
                  "salary_max",
                  e.target.value ? Number(e.target.value) : undefined,
                )
              }
            />
          </div>
        </div>
        {(!filters.salary_currency || !filters.salary_period) && (
          <p className="mt-2 text-xs text-muted-foreground">
            Set currency and period to apply salary filters.
          </p>
        )}
        {errors.salary && (
          <p role="alert" className="mt-2 text-xs text-destructive">
            {errors.salary}
          </p>
        )}
        <IncludeUnknownCheckbox
          field="salary"
          filters={filters}
          onToggle={toggleIncludeUnknown}
        />
      </Group>

      <Group title="Education (minimum)">
        <ChipGroup
          options={EDUCATION_OPTIONS}
          value={filters.education_min ? [filters.education_min] : []}
          onToggle={(v) =>
            setF(
              "education_min",
              filters.education_min === v ? undefined : (v as EducationLevel),
            )
          }
          single
        />
        <IncludeUnknownCheckbox
          field="education_min"
          filters={filters}
          onToggle={toggleIncludeUnknown}
        />
      </Group>

      <Group title="Skills — must have">
        <TagInput
          value={filters.skills ?? []}
          onChange={(v) => setF("skills", v.length ? v : undefined)}
          placeholder="e.g. python"
        />
      </Group>
      <Group title="Skills — must not have">
        <TagInput
          tone="danger"
          value={filters.skills_exclude ?? []}
          onChange={(v) => setF("skills_exclude", v.length ? v : undefined)}
          placeholder="e.g. salesforce"
        />
        {errors.skills && (
          <p role="alert" className="mt-1 text-xs text-destructive">
            {errors.skills}
          </p>
        )}
        <IncludeUnknownCheckbox
          field="skills"
          filters={filters}
          onToggle={toggleIncludeUnknown}
          label="Include jobs with no skills"
        />
      </Group>

      <Group title="Languages">
        <LanguageField
          value={filters.languages ?? []}
          onChange={(v) => setF("languages", v.length ? v : undefined)}
        />
        <IncludeUnknownCheckbox
          field="language"
          filters={filters}
          onToggle={toggleIncludeUnknown}
          label="Include jobs with no language requirement"
        />
      </Group>
    </>
  );
}

function Group({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section>
      <h3 className="text-sm font-semibold mb-2">{title}</h3>
      <div>{children}</div>
      <Separator className="mt-4" />
    </section>
  );
}

function FieldLabel({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <p
      className={cn(
        "text-xs font-medium text-muted-foreground mb-1.5",
        className,
      )}
    >
      {children}
    </p>
  );
}

function ChipGroup<T extends string>({
  options,
  value,
  onToggle,
  single,
}: {
  options: { value: T; label: string }[];
  value: T[];
  onToggle: (v: T) => void;
  single?: boolean;
}) {
  void single;
  return (
    <div role="group" className="flex flex-wrap gap-2">
      {options.map((o) => {
        const active = value.includes(o.value);
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={active}
            onClick={() => onToggle(o.value)}
            className={`px-2.5 py-1 rounded-full border text-xs ${active ? "bg-primary text-primary-foreground border-primary" : "bg-background"}`}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

function CountryField({
  value,
  onChange,
}: {
  value: string[];
  onChange: (v: string[]) => void;
}) {
  const [query, setQuery] = useState("");
  const toggle = (code: string) =>
    onChange(
      value.includes(code) ? value.filter((x) => x !== code) : [...value, code],
    );
  const q = query.trim().toLowerCase();
  const matches = COUNTRIES.filter(
    (c) => !q || `${c.name} ${c.code}`.toLowerCase().includes(q),
  ).slice(0, 60);

  return (
    <div>
      {value.length > 0 && (
        <div className="flex flex-wrap gap-1.5 mb-2">
          {value.map((code) => {
            const c = countryByCode(code);
            return (
              <Badge key={code} variant="secondary">
                {c ? `${c.flag} ${c.code}` : code}
                <button
                  type="button"
                  aria-label={`Remove ${code}`}
                  className="ml-1"
                  onClick={() => toggle(code)}
                >
                  <X className="h-3 w-3" />
                </button>
              </Badge>
            );
          })}
        </div>
      )}
      <Input
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        placeholder="Search countries…"
        aria-label="Search countries"
      />
      <div className="mt-2 max-h-40 overflow-auto grid gap-0.5">
        {matches.map((c) => {
          const active = value.includes(c.code);
          return (
            <button
              key={c.code}
              type="button"
              role="checkbox"
              aria-checked={active}
              onClick={() => toggle(c.code)}
              className={`text-left text-sm rounded px-2 py-1.5 hover:bg-accent ${active ? "bg-accent font-medium" : ""}`}
            >
              {c.flag} {c.name}
            </button>
          );
        })}
      </div>
    </div>
  );
}

const ANY_LEVEL = "any";

function LanguageField({
  value,
  onChange,
}: {
  value: LanguageFilter[];
  onChange: (v: LanguageFilter[]) => void;
}) {
  const [iso, setIso] = useState("");
  const [level, setLevel] = useState<string>(ANY_LEVEL);
  const chosen = new Set(value.map((l) => l.language_iso639_1));
  const available = LANGUAGES.filter((l) => !chosen.has(l.code));

  const add = () => {
    if (!iso) return;
    const entry: LanguageFilter =
      level === ANY_LEVEL
        ? { language_iso639_1: iso }
        : { language_iso639_1: iso, level: level as CefrLevel };
    onChange([...value.filter((l) => l.language_iso639_1 !== iso), entry]);
    setIso("");
    setLevel(ANY_LEVEL);
  };
  const removeLang = (code: string) =>
    onChange(value.filter((l) => l.language_iso639_1 !== code));

  return (
    <div>
      {value.length > 0 && (
        <div className="flex flex-wrap gap-1.5 mb-2">
          {value.map((l) => (
            <Badge key={l.language_iso639_1} variant="secondary">
              {languageLabel(l.language_iso639_1, l.level)}
              <button
                type="button"
                aria-label={`Remove ${languageLabel(l.language_iso639_1, l.level)}`}
                className="ml-1"
                onClick={() => removeLang(l.language_iso639_1)}
              >
                <X className="h-3 w-3" />
              </button>
            </Badge>
          ))}
        </div>
      )}
      <div className="flex gap-2">
        <Select value={iso} onValueChange={setIso}>
          <SelectTrigger aria-label="Language">
            <SelectValue placeholder="Language" />
          </SelectTrigger>
          <SelectContent>
            {available.map((l) => (
              <SelectItem key={l.code} value={l.code}>
                {l.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select value={level} onValueChange={setLevel}>
          <SelectTrigger aria-label="Minimum level">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={ANY_LEVEL}>Any level</SelectItem>
            {LANGUAGE_LEVEL_OPTIONS.map((o) => (
              <SelectItem key={o.value} value={o.value}>
                {o.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Button type="button" variant="secondary" disabled={!iso} onClick={add}>
          Add
        </Button>
      </div>
    </div>
  );
}

function IncludeUnknownCheckbox({
  field,
  filters,
  onToggle,
  label = "Include unknown",
}: {
  field: IncludeUnknownField;
  filters: ClusterFilters;
  onToggle: (k: IncludeUnknownField, checked: boolean) => void;
  label?: string;
}) {
  const f = filters;
  const hasValue = (() => {
    switch (field) {
      case "employment_type":
        return !!f.employment_type?.length;
      case "seniority":
        return !!f.seniority?.length;
      case "remote_policy":
        return !!f.remote_policy?.length;
      case "contract_term":
        return !!f.contract_term?.length;
      case "visa_sponsorship":
        return !!f.visa_sponsorship?.length;
      case "education_min":
        return f.education_min != null;
      case "salary":
        return !!(f.salary_currency && f.salary_period);
      case "country":
        return !!f.country_iso2?.length;
      case "skills":
        return !!f.skills?.length;
      case "language":
        return !!f.languages?.length;
    }
  })();
  if (!hasValue) return null;
  const checked = !!filters.include_unknown?.includes(field);
  return (
    <div className="mt-2 flex items-center gap-2">
      <Checkbox
        id={`include-unknown-${field}`}
        checked={checked}
        onCheckedChange={(v) => onToggle(field, !!v)}
      />
      <Label htmlFor={`include-unknown-${field}`} className="text-xs">
        {label}
      </Label>
    </div>
  );
}

function TagInput({
  value,
  onChange,
  placeholder,
  tone,
}: {
  value: string[];
  onChange: (v: string[]) => void;
  placeholder?: string;
  tone?: "danger";
}) {
  const [draft, setDraft] = useState("");
  const add = () => {
    const t = draft.trim().toLowerCase();
    if (!t) return;
    if (!value.includes(t)) onChange([...value, t]);
    setDraft("");
  };
  return (
    <div>
      <div className="flex flex-wrap gap-1.5 mb-2">
        {value.map((t) => (
          <Badge
            key={t}
            variant={tone === "danger" ? "destructive" : "secondary"}
          >
            {t}
            <button
              type="button"
              aria-label={`Remove ${t}`}
              className="ml-1"
              onClick={() => onChange(value.filter((x) => x !== t))}
            >
              <X className="h-3 w-3" />
            </button>
          </Badge>
        ))}
      </div>
      <Input
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            add();
          }
        }}
        onBlur={add}
        placeholder={placeholder}
        className={tone === "danger" ? "border-destructive/60" : undefined}
      />
    </div>
  );
}

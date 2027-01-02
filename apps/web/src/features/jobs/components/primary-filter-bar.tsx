"use client";
import { Button } from "@/components/ui/button";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Badge } from "@/components/ui/badge";
import { COUNTRIES } from "@/lib/countries";
import { ChevronDown, SlidersHorizontal } from "lucide-react";
import type { FilterState } from "../filter-schema";
import type {
  EmploymentType,
  RemotePolicy,
  Seniority,
  SortField,
  SortDirection,
} from "../api";
import {
  EMPLOYMENT_OPTIONS,
  REMOTE_OPTIONS,
  SENIORITY_OPTIONS,
  SORT_OPTIONS,
} from "../filter-options";

export function PrimaryFilterBar({
  state,
  advancedCount,
  onChange,
  onOpenAdvanced,
}: {
  state: FilterState;
  advancedCount: number;
  onChange: (next: FilterState) => void;
  onOpenAdvanced: () => void;
}) {
  const totalCount = Object.keys(state.filters).length;
  const setFilter = <K extends keyof FilterState["filters"]>(
    key: K,
    value: FilterState["filters"][K],
  ) => {
    const filters = { ...state.filters, [key]: value };
    if (!value || (Array.isArray(value) && value.length === 0))
      delete filters[key];
    onChange({ ...state, filters, page: 1 });
  };

  return (
    <div className="sticky top-14 z-30 border-b bg-background/95 backdrop-blur">
      <div className="mx-auto max-w-6xl px-4 sm:px-6 flex items-center gap-2 h-14">
        <div className="hidden sm:flex items-center gap-2">
          <MultiSelect
            label="Employment"
            options={EMPLOYMENT_OPTIONS}
            value={state.filters.employment_type ?? []}
            onChange={(v) =>
              setFilter(
                "employment_type",
                v.length ? (v as EmploymentType[]) : undefined,
              )
            }
          />
          <MultiSelect
            label="Remote"
            options={REMOTE_OPTIONS}
            value={state.filters.remote_policy ?? []}
            onChange={(v) =>
              setFilter(
                "remote_policy",
                v.length ? (v as RemotePolicy[]) : undefined,
              )
            }
          />
          <MultiSelect
            label="Country"
            options={COUNTRIES.map((c) => ({
              value: c.code,
              label: `${c.flag} ${c.name}`,
            }))}
            value={state.filters.country_iso2 ?? []}
            onChange={(v) =>
              setFilter("country_iso2", v.length ? v : undefined)
            }
          />
          <MultiSelect
            label="Seniority"
            options={SENIORITY_OPTIONS}
            value={state.filters.seniority ?? []}
            onChange={(v) =>
              setFilter("seniority", v.length ? (v as Seniority[]) : undefined)
            }
          />
          <Button
            variant="outline"
            size="sm"
            onClick={onOpenAdvanced}
            className="ml-2"
          >
            <SlidersHorizontal className="h-4 w-4 mr-2" /> More filters
            {advancedCount > 0 && (
              <Badge variant="secondary" className="ml-2">
                {advancedCount}
              </Badge>
            )}
          </Button>
        </div>

        <Button
          variant="outline"
          size="sm"
          onClick={onOpenAdvanced}
          className="sm:hidden"
        >
          <SlidersHorizontal className="h-4 w-4 mr-2" /> Filters
          {totalCount > 0 && (
            <Badge variant="secondary" className="ml-2">
              {totalCount}
            </Badge>
          )}
        </Button>

        <div className="ml-auto">
          <Select
            value={`${state.sort.field}.${state.sort.direction}`}
            onValueChange={(v) => {
              const [field, direction] = v.split(".") as [
                SortField,
                SortDirection,
              ];
              onChange({ ...state, sort: { field, direction } });
            }}
          >
            <SelectTrigger className="w-[150px] sm:w-[170px]">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {SORT_OPTIONS.map((s) => (
                <SelectItem key={s.value} value={s.value}>
                  {s.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>
    </div>
  );
}

export function MultiSelect({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: { value: string; label: string }[];
  value: string[];
  onChange: (v: string[]) => void;
}) {
  const toggle = (v: string) =>
    onChange(value.includes(v) ? value.filter((x) => x !== v) : [...value, v]);
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm" className="whitespace-nowrap">
          {label}
          {value.length > 0 ? ` (${value.length})` : ""}{" "}
          <ChevronDown className="ml-1 h-3 w-3" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-64 p-2 max-h-72 overflow-auto" align="start">
        <div className="grid gap-1">
          {options.map((o) => {
            const active = value.includes(o.value);
            return (
              <button
                key={o.value}
                type="button"
                role="checkbox"
                aria-checked={active}
                onClick={() => toggle(o.value)}
                className={`text-left text-sm rounded px-2 py-1.5 hover:bg-accent ${active ? "bg-accent font-medium" : ""}`}
              >
                {o.label}
              </button>
            );
          })}
        </div>
      </PopoverContent>
    </Popover>
  );
}

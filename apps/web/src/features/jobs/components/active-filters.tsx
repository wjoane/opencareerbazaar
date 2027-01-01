"use client";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { X } from "lucide-react";
import { toFilterChips } from "../filter-chips";
import type { FilterState } from "../filter-schema";

export function ActiveFilters({
  state,
  onChange,
}: {
  state: FilterState;
  onChange: (next: FilterState) => void;
}) {
  const chips = toFilterChips(state.filters);
  if (chips.length === 0) return null;

  return (
    <div className="flex flex-wrap items-center gap-1.5 sm:justify-end">
      {chips.map((chip) => (
        <Badge key={chip.id} variant="secondary" className="gap-1 pr-1">
          {chip.label}
          <button
            type="button"
            aria-label={`Remove ${chip.label}`}
            className="rounded hover:bg-background/60"
            onClick={() =>
              onChange({
                ...state,
                filters: chip.remove(state.filters),
                page: 1,
              })
            }
          >
            <X className="h-3 w-3" />
          </button>
        </Badge>
      ))}
      <Button
        variant="link"
        size="sm"
        className="h-auto px-1 text-xs"
        onClick={() => onChange({ filters: {}, sort: state.sort, page: 1 })}
      >
        Clear all
      </Button>
    </div>
  );
}

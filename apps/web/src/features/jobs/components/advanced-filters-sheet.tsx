"use client";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetDescription,
  SheetFooter,
} from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { useEffect, useMemo, useState } from "react";
import { useIsMobile } from "@/lib/use-is-mobile";
import { cn } from "@/lib/utils";
import { validateFilters, type FilterState } from "../filter-schema";
import { FilterFields } from "./filter-form";

export function AdvancedFiltersSheet({
  open,
  state,
  onOpenChange,
  onApply,
}: {
  open: boolean;
  state: FilterState;
  onOpenChange: (v: boolean) => void;
  onApply: (next: FilterState) => void;
}) {
  const isMobile = useIsMobile();
  const [buf, setBuf] = useState<FilterState>(state);
  useEffect(() => {
    if (open) setBuf(state);
  }, [open, state]);

  const dirty = useMemo(
    () => JSON.stringify(buf) !== JSON.stringify(state),
    [buf, state],
  );
  const errors = validateFilters(buf.filters);
  const isValid = !errors.salary && !errors.skills;

  return (
    <Sheet
      open={open}
      onOpenChange={(v) => {
        if (!v && dirty && !confirm("Discard unsaved filter changes?")) return;
        onOpenChange(v);
      }}
    >
      <SheetContent
        side={isMobile ? "bottom" : "right"}
        className={cn(
          "p-0 flex flex-col",
          isMobile ? "h-[85dvh] rounded-t-xl" : "w-full sm:max-w-md",
        )}
      >
        <SheetHeader className="px-6 py-4 border-b">
          <SheetTitle>Filters</SheetTitle>
          <SheetDescription className="sr-only">
            Refine job results by employment, location, compensation, education,
            and skills.
          </SheetDescription>
        </SheetHeader>
        <div className="flex-1 overflow-auto px-6 py-4 space-y-6">
          <FilterFields
            filters={buf.filters}
            errors={errors}
            onChange={(filters) => setBuf({ ...buf, filters })}
          />
        </div>
        <SheetFooter className="border-t px-6 py-4 flex items-center justify-between">
          <Button
            variant="ghost"
            onClick={() => setBuf({ filters: {}, sort: buf.sort, page: 1 })}
          >
            Clear all
          </Button>
          <Button
            disabled={!isValid}
            onClick={() => isValid && onApply({ ...buf, page: 1 })}
          >
            Apply
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}

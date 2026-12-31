"use client";

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { ProfileResponse } from "@/features/profile/api";

/**
 * Picker over the user's profiles. Presentational: the caller supplies the list
 * (the matches page passes finalized profiles only) and owns the selection.
 */
export function ProfileSelect({
  profiles,
  value,
  onChange,
}: {
  profiles: ProfileResponse[];
  value: string | null;
  onChange: (profileId: string) => void;
}) {
  return (
    <Select value={value ?? undefined} onValueChange={onChange}>
      <SelectTrigger className="w-64" aria-label="Profile">
        <SelectValue placeholder="Select a profile" />
      </SelectTrigger>
      <SelectContent>
        {profiles.map((profile) => (
          <SelectItem key={profile.id} value={profile.id}>
            {profile.name}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

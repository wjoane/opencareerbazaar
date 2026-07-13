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
 * Picker over the user's finalized profiles (only finalized profiles have match
 * scores). Presentational: the caller supplies the already-filtered list and
 * owns the selection state, which the matches page keeps in the URL.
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

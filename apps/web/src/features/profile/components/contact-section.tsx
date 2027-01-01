import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

import type { ContactInfo } from "../api";
import { CsvInput } from "./csv-input";

const EMPTY_CONTACT: ContactInfo = {
  name: null,
  email: null,
  phone: null,
  location: null,
  links: [],
};

interface ContactSectionProps {
  contact: ContactInfo | null;
  onChange: (contact: ContactInfo) => void;
}

export function ContactSection({ contact, onChange }: ContactSectionProps) {
  const value = contact ?? EMPTY_CONTACT;

  function patch(update: Partial<ContactInfo>) {
    onChange({ ...value, ...update });
  }

  return (
    <section className="space-y-2">
      <h3 className="font-semibold">Contact</h3>
      <div className="grid gap-2 sm:grid-cols-2">
        <Input
          placeholder="Name"
          value={value.name ?? ""}
          onChange={(e) => patch({ name: e.target.value || null })}
        />
        <Input
          placeholder="Email"
          value={value.email ?? ""}
          onChange={(e) => patch({ email: e.target.value || null })}
        />
        <Input
          placeholder="Phone"
          value={value.phone ?? ""}
          onChange={(e) => patch({ phone: e.target.value || null })}
        />
        <Input
          placeholder="Location"
          value={value.location ?? ""}
          onChange={(e) => patch({ location: e.target.value || null })}
        />
      </div>
      <Label htmlFor="links">Links (comma-separated)</Label>
      <CsvInput
        id="links"
        values={value.links}
        onChange={(links) => patch({ links })}
      />
    </section>
  );
}

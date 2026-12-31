import { Input } from "@/components/ui/input";

interface DateInputProps {
  placeholder: string;
  value: string | null;
  onChange: (date: string | null) => void;
}

/** Text field for a resume date: a year and, when known, a month. */
export function DateInput({ placeholder, value, onChange }: DateInputProps) {
  return (
    <Input
      placeholder={placeholder}
      pattern="[0-9]{4}(-(0[1-9]|1[0-2]))?"
      title="Use YYYY-MM or YYYY, for example 2020-03"
      value={value ?? ""}
      onChange={(e) => onChange(e.target.value || null)}
    />
  );
}

import { Input } from "@/components/ui/input";

interface YearInputProps {
  placeholder: string;
  value: number | null;
  onChange: (year: number | null) => void;
}

export function YearInput({ placeholder, value, onChange }: YearInputProps) {
  return (
    <Input
      type="number"
      min={1900}
      max={2100}
      placeholder={placeholder}
      value={value ?? ""}
      onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}
    />
  );
}

"use client";

import { useState } from "react";

import { Input } from "@/components/ui/input";

interface CsvInputProps {
  id: string;
  values: string[];
  onChange: (values: string[]) => void;
}

function splitCsv(text: string): string[] {
  return text
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

/**
 * Edits a list as comma-separated text.
 *
 * The typed text is kept as is: rebuilding it from the parsed list on every
 * keystroke would delete the comma or space the user just typed.
 */
export function CsvInput({ id, values, onChange }: CsvInputProps) {
  const [text, setText] = useState(values.join(", "));

  return (
    <Input
      id={id}
      value={text}
      onChange={(event) => {
        setText(event.target.value);
        onChange(splitCsv(event.target.value));
      }}
    />
  );
}

"use client";

import { useRef, useState } from "react";

import { Button } from "@/components/ui/button";

const ACCEPTED = ".pdf,.docx";
const MAX_MB = 10;

interface UploadCardProps {
  onUpload: (file: File) => void;
  uploading: boolean;
}

export function UploadCard({ onUpload, uploading }: UploadCardProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);

  function handleFile(file: File | undefined) {
    setError(null);
    if (!file) return;
    if (!/\.(pdf|docx)$/i.test(file.name)) {
      setError("Only PDF and DOCX files are supported.");
      return;
    }
    if (file.size > MAX_MB * 1024 * 1024) {
      setError(`File is larger than ${MAX_MB} MB.`);
      return;
    }
    onUpload(file);
  }

  return (
    <div className="rounded-lg border p-6">
      <h2 className="text-lg font-semibold">Upload your resume</h2>
      <p className="mt-1 text-sm text-muted-foreground">
        PDF or DOCX, up to {MAX_MB} MB. We extract a structured profile you can
        review and edit before it is used for anything else.
      </p>
      <p className="mt-1 text-sm text-muted-foreground">
        To extract it, the full text of your resume — including your name and
        contact details — is sent to external LLM providers via the free-LLM
        pool.
      </p>
      <input
        ref={inputRef}
        type="file"
        accept={ACCEPTED}
        className="hidden"
        onChange={(event) => {
          handleFile(event.target.files?.[0]);
          event.target.value = "";
        }}
      />
      <Button
        className="mt-4"
        disabled={uploading}
        onClick={() => inputRef.current?.click()}
      >
        {uploading ? "Uploading…" : "Choose file"}
      </Button>
      {error ? <p className="mt-2 text-sm text-red-600">{error}</p> : null}
    </div>
  );
}

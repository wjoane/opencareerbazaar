"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

import type { EducationEntry, ProfileData, WorkExperience } from "../api";
import { EMPTY_PROFILE_DATA } from "../api";

interface ProfileEditorProps {
  initial: ProfileData | null;
  saving: boolean;
  readOnly?: boolean;
  onSave: (data: ProfileData) => void;
}

const EMPTY_EXPERIENCE: WorkExperience = {
  employer: null, title: null, start_date: null, end_date: null,
  description: null, skills: [],
};

const EMPTY_EDUCATION: EducationEntry = {
  institution: null, degree: null, field_of_study: null,
  start_year: null, end_year: null, notes: null,
};

function splitCsv(value: string): string[] {
  return value.split(",").map((item) => item.trim()).filter(Boolean);
}

export function ProfileEditor({
  initial,
  saving,
  readOnly = false,
  onSave,
}: ProfileEditorProps) {
  const [data, setData] = useState<ProfileData>(initial ?? EMPTY_PROFILE_DATA);

  function patch(update: Partial<ProfileData>) {
    setData((current) => ({ ...current, ...update }));
  }

  function patchExperience(index: number, update: Partial<WorkExperience>) {
    setData((current) => ({
      ...current,
      work_experience: current.work_experience.map((entry, i) =>
        i === index ? { ...entry, ...update } : entry,
      ),
    }));
  }

  function patchEducation(index: number, update: Partial<EducationEntry>) {
    setData((current) => ({
      ...current,
      education: current.education.map((entry, i) =>
        i === index ? { ...entry, ...update } : entry,
      ),
    }));
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        onSave(data);
      }}
    >
      <fieldset disabled={readOnly} className="space-y-6">
      <section className="space-y-2">
        <h3 className="font-semibold">Contact</h3>
        <div className="grid gap-2 sm:grid-cols-2">
          <Input
            placeholder="Name"
            value={data.contact?.name ?? ""}
            onChange={(e) =>
              patch({
                contact: {
                  name: e.target.value || null,
                  email: data.contact?.email ?? null,
                  phone: data.contact?.phone ?? null,
                  location: data.contact?.location ?? null,
                  links: data.contact?.links ?? [],
                },
              })
            }
          />
          <Input
            placeholder="Email"
            value={data.contact?.email ?? ""}
            onChange={(e) =>
              patch({
                contact: {
                  name: data.contact?.name ?? null,
                  email: e.target.value || null,
                  phone: data.contact?.phone ?? null,
                  location: data.contact?.location ?? null,
                  links: data.contact?.links ?? [],
                },
              })
            }
          />
        </div>
      </section>

      <section className="space-y-2">
        <Label htmlFor="summary">Summary</Label>
        <textarea
          id="summary"
          className="min-h-24 w-full rounded-md border p-2 text-sm"
          value={data.summary ?? ""}
          onChange={(e) => patch({ summary: e.target.value || null })}
        />
      </section>

      <section className="space-y-2">
        <h3 className="font-semibold">Work experience</h3>
        {data.work_experience.map((entry, index) => (
          <div key={index} className="space-y-2 rounded-md border p-3">
            <div className="grid gap-2 sm:grid-cols-2">
              <Input placeholder="Employer" value={entry.employer ?? ""}
                onChange={(e) => patchExperience(index, { employer: e.target.value || null })} />
              <Input placeholder="Title" value={entry.title ?? ""}
                onChange={(e) => patchExperience(index, { title: e.target.value || null })} />
              <Input placeholder="Start (YYYY-MM)" value={entry.start_date ?? ""}
                onChange={(e) => patchExperience(index, { start_date: e.target.value || null })} />
              <Input placeholder="End (YYYY-MM or empty = current)" value={entry.end_date ?? ""}
                onChange={(e) => patchExperience(index, { end_date: e.target.value || null })} />
            </div>
            <textarea
              className="min-h-16 w-full rounded-md border p-2 text-sm"
              placeholder="Description"
              value={entry.description ?? ""}
              onChange={(e) => patchExperience(index, { description: e.target.value || null })}
            />
            <Button type="button" variant="outline" size="sm"
              onClick={() =>
                patch({ work_experience: data.work_experience.filter((_, i) => i !== index) })
              }>
              Remove
            </Button>
          </div>
        ))}
        <Button type="button" variant="outline" size="sm"
          onClick={() => patch({ work_experience: [...data.work_experience, EMPTY_EXPERIENCE] })}>
          Add experience
        </Button>
      </section>

      <section className="space-y-2">
        <h3 className="font-semibold">Education</h3>
        {data.education.map((entry, index) => (
          <div key={index} className="grid gap-2 rounded-md border p-3 sm:grid-cols-2">
            <Input placeholder="Institution" value={entry.institution ?? ""}
              onChange={(e) => patchEducation(index, { institution: e.target.value || null })} />
            <Input placeholder="Degree" value={entry.degree ?? ""}
              onChange={(e) => patchEducation(index, { degree: e.target.value || null })} />
            <Button type="button" variant="outline" size="sm"
              onClick={() => patch({ education: data.education.filter((_, i) => i !== index) })}>
              Remove
            </Button>
          </div>
        ))}
        <Button type="button" variant="outline" size="sm"
          onClick={() => patch({ education: [...data.education, EMPTY_EDUCATION] })}>
          Add education
        </Button>
      </section>

      <section className="space-y-2">
        <Label htmlFor="skills">Skills (comma-separated)</Label>
        <Input
          id="skills"
          value={data.skills.join(", ")}
          onChange={(e) => patch({ skills: splitCsv(e.target.value) })}
        />
      </section>

      {!readOnly && (
        <Button type="submit" disabled={saving}>
          {saving ? "Saving…" : "Save profile"}
        </Button>
      )}
      </fieldset>
    </form>
  );
}

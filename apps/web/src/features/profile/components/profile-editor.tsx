"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

import type {
  Certification,
  EducationEntry,
  LanguageSkill,
  ProfileData,
  WorkExperience,
} from "../api";
import { EMPTY_PROFILE_DATA } from "../api";
import { ContactSection } from "./contact-section";
import { CsvInput } from "./csv-input";
import { DateInput } from "./date-input";
import { YearInput } from "./year-input";

interface ProfileEditorProps {
  initial: ProfileData | null;
  saving: boolean;
  readOnly?: boolean;
  onSave: (data: ProfileData) => void;
}

const EMPTY_EXPERIENCE: WorkExperience = {
  employer: null,
  title: null,
  start_date: null,
  end_date: null,
  description: null,
  skills: [],
};

const EMPTY_EDUCATION: EducationEntry = {
  institution: null,
  degree: null,
  field_of_study: null,
  start_year: null,
  end_year: null,
  notes: null,
};

const EMPTY_LANGUAGE: LanguageSkill = { language: null, level: null };

const EMPTY_CERTIFICATION: Certification = {
  name: null,
  issuer: null,
  year: null,
};

function updateAt<T>(items: T[], index: number, update: Partial<T>): T[] {
  return items.map((item, i) => (i === index ? { ...item, ...update } : item));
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
    patch({ work_experience: updateAt(data.work_experience, index, update) });
  }

  function patchEducation(index: number, update: Partial<EducationEntry>) {
    patch({ education: updateAt(data.education, index, update) });
  }

  function patchLanguage(index: number, update: Partial<LanguageSkill>) {
    patch({ languages: updateAt(data.languages, index, update) });
  }

  function patchCertification(index: number, update: Partial<Certification>) {
    patch({ certifications: updateAt(data.certifications, index, update) });
  }

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        onSave(data);
      }}
    >
      <fieldset disabled={readOnly} className="space-y-6">
        <ContactSection
          contact={data.contact}
          onChange={(contact) => patch({ contact })}
        />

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
                <Input
                  placeholder="Employer"
                  value={entry.employer ?? ""}
                  onChange={(e) =>
                    patchExperience(index, { employer: e.target.value || null })
                  }
                />
                <Input
                  placeholder="Title"
                  value={entry.title ?? ""}
                  onChange={(e) =>
                    patchExperience(index, { title: e.target.value || null })
                  }
                />
                <DateInput
                  placeholder="Start (YYYY-MM)"
                  value={entry.start_date}
                  onChange={(start_date) =>
                    patchExperience(index, { start_date })
                  }
                />
                <DateInput
                  placeholder="End (YYYY-MM or empty = current)"
                  value={entry.end_date}
                  onChange={(end_date) => patchExperience(index, { end_date })}
                />
              </div>
              <textarea
                className="min-h-16 w-full rounded-md border p-2 text-sm"
                placeholder="Description"
                value={entry.description ?? ""}
                onChange={(e) =>
                  patchExperience(index, {
                    description: e.target.value || null,
                  })
                }
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() =>
                  patch({
                    work_experience: data.work_experience.filter(
                      (_, i) => i !== index,
                    ),
                  })
                }
              >
                Remove
              </Button>
            </div>
          ))}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() =>
              patch({
                work_experience: [...data.work_experience, EMPTY_EXPERIENCE],
              })
            }
          >
            Add experience
          </Button>
        </section>

        <section className="space-y-2">
          <h3 className="font-semibold">Education</h3>
          {data.education.map((entry, index) => (
            <div
              key={index}
              className="grid gap-2 rounded-md border p-3 sm:grid-cols-2"
            >
              <Input
                placeholder="Institution"
                value={entry.institution ?? ""}
                onChange={(e) =>
                  patchEducation(index, { institution: e.target.value || null })
                }
              />
              <Input
                placeholder="Degree"
                value={entry.degree ?? ""}
                onChange={(e) =>
                  patchEducation(index, { degree: e.target.value || null })
                }
              />
              <Input
                placeholder="Field of study"
                value={entry.field_of_study ?? ""}
                onChange={(e) =>
                  patchEducation(index, {
                    field_of_study: e.target.value || null,
                  })
                }
              />
              <Input
                placeholder="Notes"
                value={entry.notes ?? ""}
                onChange={(e) =>
                  patchEducation(index, { notes: e.target.value || null })
                }
              />
              <YearInput
                placeholder="Start year"
                value={entry.start_year}
                onChange={(start_year) => patchEducation(index, { start_year })}
              />
              <YearInput
                placeholder="End year"
                value={entry.end_year}
                onChange={(end_year) => patchEducation(index, { end_year })}
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() =>
                  patch({
                    education: data.education.filter((_, i) => i !== index),
                  })
                }
              >
                Remove
              </Button>
            </div>
          ))}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() =>
              patch({ education: [...data.education, EMPTY_EDUCATION] })
            }
          >
            Add education
          </Button>
        </section>

        <section className="space-y-2">
          <h3 className="font-semibold">Languages</h3>
          {data.languages.map((entry, index) => (
            <div
              key={index}
              className="grid gap-2 rounded-md border p-3 sm:grid-cols-2"
            >
              <Input
                placeholder="Language"
                value={entry.language ?? ""}
                onChange={(e) =>
                  patchLanguage(index, { language: e.target.value || null })
                }
              />
              <Input
                placeholder="Level (e.g. B2 or native)"
                value={entry.level ?? ""}
                onChange={(e) =>
                  patchLanguage(index, { level: e.target.value || null })
                }
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() =>
                  patch({
                    languages: data.languages.filter((_, i) => i !== index),
                  })
                }
              >
                Remove
              </Button>
            </div>
          ))}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() =>
              patch({ languages: [...data.languages, EMPTY_LANGUAGE] })
            }
          >
            Add language
          </Button>
        </section>

        <section className="space-y-2">
          <h3 className="font-semibold">Certifications</h3>
          {data.certifications.map((entry, index) => (
            <div
              key={index}
              className="grid gap-2 rounded-md border p-3 sm:grid-cols-2"
            >
              <Input
                placeholder="Certification"
                value={entry.name ?? ""}
                onChange={(e) =>
                  patchCertification(index, { name: e.target.value || null })
                }
              />
              <Input
                placeholder="Issuer"
                value={entry.issuer ?? ""}
                onChange={(e) =>
                  patchCertification(index, { issuer: e.target.value || null })
                }
              />
              <YearInput
                placeholder="Year"
                value={entry.year}
                onChange={(year) => patchCertification(index, { year })}
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() =>
                  patch({
                    certifications: data.certifications.filter(
                      (_, i) => i !== index,
                    ),
                  })
                }
              >
                Remove
              </Button>
            </div>
          ))}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() =>
              patch({
                certifications: [...data.certifications, EMPTY_CERTIFICATION],
              })
            }
          >
            Add certification
          </Button>
        </section>

        <section className="space-y-2">
          <Label htmlFor="skills">Skills (comma-separated)</Label>
          <CsvInput
            id="skills"
            values={data.skills}
            onChange={(skills) => patch({ skills })}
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

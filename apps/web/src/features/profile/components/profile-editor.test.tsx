import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { EMPTY_PROFILE_DATA, type ProfileData } from "../api";
import { ProfileEditor } from "./profile-editor";

describe("<ProfileEditor>", () => {
  it("keeps commas and spaces while skills are typed", async () => {
    const onSave = vi.fn();
    render(
      <ProfileEditor
        initial={{ ...EMPTY_PROFILE_DATA, skills: ["CI/CD"] }}
        saving={false}
        onSave={onSave}
      />,
    );
    const skills = screen.getByLabelText(/skills/i);

    await userEvent.type(skills, ", Terraform, React Native");
    expect(skills).toHaveValue("CI/CD, Terraform, React Native");

    await userEvent.click(
      screen.getByRole("button", { name: /save profile/i }),
    );
    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({
        skills: ["CI/CD", "Terraform", "React Native"],
      }),
    );
  });

  it("refuses dates that are not a year or a year and month", async () => {
    const onSave = vi.fn();
    render(
      <ProfileEditor
        initial={{
          ...EMPTY_PROFILE_DATA,
          work_experience: [
            {
              employer: "Acme",
              title: null,
              start_date: "2018",
              end_date: null,
              description: null,
              skills: [],
            },
          ],
        }}
        saving={false}
        onSave={onSave}
      />,
    );
    const end = screen.getByPlaceholderText(/^end/i);
    const save = screen.getByRole("button", { name: /save profile/i });

    for (const invalid of ["2020-13", "last year"]) {
      await userEvent.clear(end);
      await userEvent.type(end, invalid);
      expect(end).toBeInvalid();
      await userEvent.click(save);
    }
    expect(onSave).not.toHaveBeenCalled();

    await userEvent.clear(end);
    await userEvent.type(end, "2020-12");
    await userEvent.click(save);
    expect(onSave).toHaveBeenCalledOnce();
  });

  it("shows and saves every extracted field", async () => {
    const onSave = vi.fn();
    const initial: ProfileData = {
      ...EMPTY_PROFILE_DATA,
      contact: {
        name: "Ada",
        email: "ada@example.com",
        phone: "+33 1 00 00 00 00",
        location: "Paris",
        links: ["https://example.com/ada"],
      },
      education: [
        {
          institution: "Example University",
          degree: "MSc",
          field_of_study: "Computer Science",
          start_year: 2012,
          end_year: 2014,
          notes: "Honours",
        },
      ],
      languages: [{ language: "French", level: "native" }],
      certifications: [
        { name: "Cloud Architect", issuer: "Example Org", year: 2022 },
      ],
    };
    render(<ProfileEditor initial={initial} saving={false} onSave={onSave} />);

    expect(screen.getByPlaceholderText("Phone")).toHaveValue(
      "+33 1 00 00 00 00",
    );
    expect(screen.getByPlaceholderText("Field of study")).toHaveValue(
      "Computer Science",
    );
    expect(screen.getByPlaceholderText("Notes")).toHaveValue("Honours");
    expect(screen.getByPlaceholderText("Start year")).toHaveValue(2012);
    expect(screen.getByPlaceholderText("Certification")).toHaveValue(
      "Cloud Architect",
    );
    expect(screen.getByPlaceholderText("Issuer")).toHaveValue("Example Org");
    expect(screen.getByPlaceholderText("Language")).toHaveValue("French");

    const location = screen.getByPlaceholderText("Location");
    await userEvent.clear(location);
    await userEvent.type(location, "Lyon");
    await userEvent.type(
      screen.getByLabelText(/links/i),
      ", https://example.com/code",
    );
    await userEvent.clear(screen.getByPlaceholderText("End year"));
    await userEvent.click(
      screen.getByRole("button", { name: /add language/i }),
    );
    await userEvent.type(
      screen.getAllByPlaceholderText("Language")[1],
      "English",
    );
    await userEvent.type(screen.getAllByPlaceholderText(/^level/i)[1], "C1");
    await userEvent.click(
      screen.getByRole("button", { name: /save profile/i }),
    );

    expect(onSave).toHaveBeenCalledWith({
      ...initial,
      contact: {
        ...initial.contact,
        location: "Lyon",
        links: ["https://example.com/ada", "https://example.com/code"],
      },
      education: [{ ...initial.education[0], end_year: null }],
      languages: [...initial.languages, { language: "English", level: "C1" }],
    });
  });
});

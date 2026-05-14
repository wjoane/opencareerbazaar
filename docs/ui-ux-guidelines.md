# UI and UX guidelines

## Product principles

- Make match quality understandable, not just numerical.
- Show evidence for every AI recommendation.
- Let users edit extracted profile data before using it for matching.
- Make generated documents reviewable before download or use.
- Avoid implying certainty when scores are model-estimated.

## Primary screens

| Screen | Purpose |
|---|---|
| Dashboard | Show top matches, recent jobs, application pipeline, and system status. |
| Resume upload | Upload, parse, and review resume content. |
| Profile editor | Edit skills, goals, preferences, constraints, and target roles. |
| Job browser | Ranked and filterable job list. |
| Job detail | Match explanation, evidence, gaps, and actions. |
| Application assistant | Generate, audit, edit, and export application materials. |
| Application tracker | Track saved, applied, interview, rejected, and offer states. |

## Match explanation layout

Each job detail page should show:

- Overall score.
- Technical fit.
- Career direction fit.
- Seniority fit.
- Location fit.
- Strong matches.
- Missing requirements.
- Evidence snippets from resume and job description.
- Suggested preparation actions.

## Visual design

- Use a clean dashboard layout.
- Prefer dense but readable tables for job browsing.
- Use badges for skills, seniority, location, and application status.
- Use neutral colors for model explanations.
- Use clear warning states for unsupported generated claims.

## Accessibility

- All controls must be keyboard accessible.
- Keep text contrast high.
- Do not rely only on color for score meaning.
- Provide clear labels for upload and generation actions.

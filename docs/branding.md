# Branding

| | |
|---|---|
| **Name** | OpenCareerBazaar |
| **In code, addresses and settings** | `opencareerbazaar` |
| **Short prefix** (cookie, scripts) | `ocb` |
| **Tagline** | The open-source job market that finds the jobs that fit you. |
| **Main address** | `opencareerbazaar.org` |
| **Chosen** | 1 January 2027, replacing `jobfitengine` |

The old name did not say what the project does.

## What the name means

**Open** has two meanings, and both are intended, like the two meanings of "free" in
free software:

1. **Open source:** anyone can read, run and change it.
2. **Open jobs:** it is about positions you can apply for now.

**Career** covers more than one job search. It leaves room for application help, a
shared network and recruiter access (see the [roadmap](roadmap.md#long-term-vision-a-shared-network)).

**Bazaar** is a lively market with many stalls: many job sources in one place, where
people and employers find each other. "Career bazaar" is already used for job fairs.
The word also carries two references:

- **[OpenBazaar](https://github.com/OpenBazaar)**, the former peer-to-peer marketplace
  without a middleman. It fits our idea of a network of self-hosted instances. This is a
  nod, not a connection: the projects are unrelated, so do not copy its logo or design
  or suggest a link.
- **"The Cathedral and the Bazaar"**, Eric S. Raymond's essay on open, community-driven
  software development.

The name does not say "matching", which is what the product is mainly about. The tagline
does, so show them together wherever people see the project for the first time.

## Writing the name

- Write **OpenCareerBazaar**, as one word with three capitals. Use lowercase only in
  code, addresses and settings.
- **Never shorten it to "OpenCareer".** Other job products use that name.
- "The bazaar" is fine in running text once the full name has appeared.
- It is spelled *bazaar*, with a double *a* at the end.

## Domains

The name avoids a plural *s* and a double *b* (as in "jobbazaar"), because both lead to
typing mistakes.

| Domain | Use |
|---|---|
| `opencareerbazaar.org` | Main address. `.org` suits an open-source project |
| `opencareerbazaar.com` | Redirects to the main address |
| `opencareerbazar.org` | Redirects to the main address; catches the common spelling "bazar" |
| `test.opencareerbazaar.org` | Test server ([M35](specs/M35-ci-cd.md)) |

On 1 January 2027 these were free, but **not yet registered**. The crawler sends the main
address to job sites as its contact page, so register it before collecting jobs.

## Visual ideas

Only the two-color logo text is in use. The rest are starting points for the redesign
([M44](roadmap.md#m44-design-system-and-redesign)).

- **Logo text:** "OpenCareer" in the text color and "Bazaar" in the accent color. This
  stresses the part that sets us apart.
- **Symbol:** a market stall with a striped awning. It stays recognizable at icon size.
  An open archway is an alternative that also shows "open".
- **Market words, used lightly:** a *stall* for a job source, *fresh today* for new jobs.
  Keep buttons and menus plain ("Jobs", "Matches"), because many users are not native
  speakers.
- **Color:** warm awning colors next to the current indigo, as accents only.
- **Tone:** friendly, direct and simple. No hype, and no promise of a job.
- **Avoid** "oriental" clichés such as lamps, carpets and camels. The theme is the
  market, not a culture as decoration.

## Known risks

Quick searches on 1 January 2027, **not legal clearance**:

- **OpenCareer** is a [registered trademark in Japan](https://branddb.wipo.int/en/similarname/brand/JP502024000048485)
  (software and business services). Revelio Labs [applied for it in the US](https://branddb.wipo.int/en/similarname/brand/US502026050109115)
  in September 2026.
- Similar products called OpenCareer exist, including an
  [open-source job search workspace](https://mcpmarket.com/server/opencareer) and an
  [Australian career platform](https://linkedin.com/company/opencareer-com-au).
- No EU trademark was found for "OpenCareer" or "CareerBazaar". The Benelux register was
  not searched.
- In informal French, *bazar* can also mean "a mess".

Before the public launch:

- [ ] Register the three domains
- [ ] Create the GitHub organization `opencareerbazaar`, or decide to use a personal account
- [ ] Search the Benelux trademark register
- [ ] Ask a trademark lawyer

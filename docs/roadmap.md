# Roadmap

Remaining work after M34, as of 31 December 2026. Shipped features are described
in the [README](../README.md) and the component READMEs.

- The order is a proposal. Each milestone needs its own spec before work starts.
- When a milestone ships, remove it here and update the component docs.
- When a spec defers something, add it to the backlog here.

## Next milestones

| # | Milestone | Why now | Depends on |
|---|---|---|---|
| M35 | CI/CD and documentation clean-up | The code has no remote copy and no automatic checks | — |
| M36 | Data deletion and account recovery | Needed before real users: resumes are sensitive data | — |
| M37 | Rescoring of changed jobs | Scores can describe outdated job content | — |
| M44 | Design system and redesign | The web app uses a generic look; later milestones add many screens that would need redoing | — |
| M38 | Saved jobs and application tracking | Base for the application assistant | — |
| M39 | Application assistant | Largest missing part of the product | M38 |
| M40 | Operations hardening | Needed before a public deployment | M35 |
| M41 | Data quality and admin review | Better filters, fewer wrong merges | — |
| M42 | Semantic search | Only if search or matching quality proves too weak | — |

### M35: CI/CD and documentation clean-up

Spec: [M35-ci-cd.md](specs/M35-ci-cd.md)

- [x] Open-source license (AGPL-3.0), contribution and security notes
- [x] Pin the formatters and format the whole repository once
- [x] First push to GitHub, after checking the history for secrets and personal data
- [ ] Checks on every pull request: format (with bot commit), lint, tests and
      integration tests; merging is blocked until they pass
- [ ] Automatic AI review of every new pull request, by CodeRabbit
- [ ] Production-ready images, published to GitHub's registry
- [ ] Test server: automatic deployment after each merge, with automatic restore.
      It collects from all enabled portals until production starts
- [x] Correct outdated docs:
  - `README.md`: diagram shows labeling, training and scoring as planned
  - `README.md`: owner of `packages/matching` is marked as planned
  - `apps/api/README.md`: rankings are listed as planned
  - `apps/web/README.md`: sign-in and sign-up are listed as stubs
  - `config/portals-yml-reference.md`: `contract_term` and `interval_minutes`
  - `docs/matching.md`: the matches view is called planned
- [x] Remove settings from `.env-example` that no code reads, or mark their milestone

### M36: Data deletion and account recovery

- [ ] Delete an account
- [ ] Permanently erase resumes: database rows, parsed text and stored files
- [ ] Email delivery, email verification and self-service password reset
- [ ] Real Privacy, Terms and Cookies pages

### M37: Rescoring of changed jobs

- [ ] Rescore a job when its content changed after it was scored
      (compare `merged_at` with `scored_at`)
- [ ] Keep user feedback when a job is rescored
- [ ] Limit the extra AI calls

### M44: Design system and redesign

Placed before M38 so that new screens are built in the final design. Starts from the
[branding document](branding.md).

Research and direction:

- [ ] List what is wrong with the current screens, including findings from the
      [manual test guide](manual-test-guide.md)
- [ ] Study similar products (job boards, job trackers, matching tools) and one or two
      well-designed products from other fields. Record what to borrow and what to avoid,
      with links; take ideas, not their designs
- [ ] Propose two or three visual directions for the bazaar theme as prototypes of the
      landing page and the matches page. **The owner picks one**

`DESIGN.md` in the repository root, the source of truth for people and AI agents:

- [ ] Colors, type, spacing, shape, icons, motion, and light and dark themes
- [ ] Components with their states, including loading, empty and error
- [ ] Layout rules for phone and desktop, and for dense tables
- [ ] Writing style in the interface, and what to avoid
- [ ] Link it from `AGENTS.md`, `branding.md` and `apps/web/README.md`

Implementation, one commit per step:

- [ ] Theme values in `globals.css` and `tailwind.config.ts`, then the shared components
      in `components/ui`
- [ ] Logo, icon and social preview image
- [ ] Screens: landing and sign-in, jobs, matches, profile, account, admin
- [ ] No change to features or API. Text contrast and keyboard use meet WCAG 2.2 AA,
      checked at phone and desktop width, with before and after screenshots

Agent skills:

| Skill | Use | Status |
|---|---|---|
| `ui-ux-pro-max` | Style, color and font options; UX guidelines | Installed |
| `frontend-design` | Visual direction and building the screens | Installed |
| [`impeccable`](https://github.com/pbakaus/impeccable) | Critique, audit and final polish | To install. It adds a hook that runs after interface edits, so review it first |

The skills can give conflicting advice. `DESIGN.md` decides once it exists.

### M38: Saved jobs and application tracking

- [ ] Save a job
- [ ] Track an application: saved, applied, interview, rejected, offer
- [ ] Import a job by URL

### M39: Application assistant

- [ ] Tailored resume draft, based only on evidence in the user's profile
- [ ] Cover letter, based on profile and job evidence
- [ ] Check for claims the profile does not support
- [ ] ATS keyword check
- [ ] Review, edit, store and export documents

### M40: Operations hardening

- [ ] More free providers in the AI router, if the test server shows that the free limits
      are too low for all portals ([M35 spec, §9.4](specs/M35-ci-cd.md#94-portals))
- [ ] Backups and restore checks
- [ ] Metrics, traces and dashboards
- [ ] Log rotation, retention and shipping
- [ ] Shared (Redis) rate limiting and absolute session limits
- [ ] Browser end-to-end tests (Playwright is configured, without tests)
- [ ] Save a scan that stops early on a page error as incomplete, not `completed`
- [ ] Prevent two processes from resuming the same scan

### M41: Data quality and admin review

- [ ] Standard names for skills, categories, teams and departments
- [ ] Regroup a job when its ad changes
- [ ] Admin tools to merge and split jobs and companies, with decisions remembered
- [ ] Confidence scores and human review for AI-filled fields
- [ ] Move the `actiris-brussels` rules from `pipeline.py` to the portal configuration

### M42: Semantic search

- [ ] Evaluation dataset and baseline first, to show whether this is needed
- [ ] Chunking and embeddings for jobs and profiles, stored in Qdrant
- [ ] Hybrid retrieval that returns source chunk IDs
- [ ] Semantic search for duplicate jobs

## Deferred: production server

Starts after M36 and the backups in M40. Uses the same deployment as the test
server, started by hand. Tasks: [M35 spec, §15](specs/M35-ci-cd.md#15-deferred-production).

## Long-term vision: a shared network

Ideas, not commitments. Each needs its own analysis and spec before it gets a
milestone number. Background on the name: [branding](branding.md).

### Peer-to-peer network of instances

Everyone runs their own instance, and instances share work that is expensive to
repeat: portal configurations, discovered jobs and AI-enhanced job data. Each
participant then pays less for scraping and AI calls, and job sites get fewer
duplicate requests. Resumes, profiles, scores and feedback stay on the user's own
instance.

Possible first step: share portal configurations only, as they hold no job content or
personal data.

To be answered first:

- [ ] Incentive: why would someone share instead of only taking? Can it work without a
      token or payment?
- [ ] Trust: how does an instance detect false, outdated or harmful shared data?
- [ ] Rights: which job content may be passed on, given site terms, copyright and
      database rights?
- [ ] Privacy: can shared data reveal what a user is looking for?
- [ ] Design: fully peer-to-peer, federated servers, or a shared public dataset?

### Recruiter access to candidates

Recruiters get a separate kind of access and can find candidates who agreed to be
found. Candidates stay in control, and matching works in both directions.

Hard requirement: no profile is visible or passed on without the candidate's clear
consent, given per purpose and per recipient, and as easy to withdraw as to give.

To be answered first:

- [ ] Legal analysis (GDPR): legal basis, who is responsible for the data in a network
      of self-hosted instances, and access and deletion requests
- [ ] Consent over time: expiry, renewal, withdrawal, and a record of who saw what
- [ ] Onward sharing: how to prevent recruiters from passing profiles to third parties.
      Technology alone cannot fully stop copying, so contract terms are needed too
- [ ] Anonymous first contact: show skills first, and identity only after the candidate
      accepts
- [ ] Recruiter verification, abuse reports and protection against discrimination
- [ ] Incentives for both sides, without selling candidate data

Depends on M36 (data deletion), M40 (operations hardening) and a third user role
(see the backlog).

## Backlog

Not scheduled. Pick up when there is a concrete need.

| Area | Items |
|---|---|
| Matching | Notifications for new matches; prefer unusual jobs in the daily AI rescoring; embedding-based features; shared models across profiles; incremental training |
| Accounts | Social login; a third role or finer permissions |
| Web | Real About, FAQ, Contact, How it works and For employers pages; portal list page; dark mode switch; translations; live updates; card and table views |
| Collection | More portals, where the site allows it; failed-job replay screen; priority lanes; schedules per portal; several scraper hosts; move Personio and Teamtailor to the per-company ATS setup |
| Normalization | `dateparser` and salary parsers; skill and location dictionaries; trained extraction models; more extraction strategies; rules that reject an extracted value |
| Deduplication | AI tiebreaker for near matches; threshold tuning from labeled pairs |
| Search | Postgres full-text search; cursor pagination; sorting by location or language |
| Documents | OCR for scanned resumes |
| AI | Evaluators for prompts; model serving with vLLM; fine-tuning, starting with extraction and only if evaluations justify it |

## Sources

- [M25 non-goals](specs/M25-user-auth.md) and [M26–M30 non-goals](specs/M26-M30-job-matching.md)
- [Normalization: deferred extractor ideas](../packages/normalization/README.md#deferred-extractor-ideas)
- Known limits in the [manual](manual-test-guide.md) and [portal](portal-test-guide.md) test guides
- Deleted roadmap: `git show 9d1aaec^:docs/future-plans.md`
- Deleted specs: `git ls-tree -r --name-only 9d1aaec^ docs/superpowers/specs`

Some backlog items come from the deleted specs and were not all checked against
the current code. Check an item before planning it.

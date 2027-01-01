<!-- Title: what changes, in one line. It becomes the commit message on main. -->

## Why

<!-- The problem this solves. Link the issue or the spec: "Closes #123", "docs/specs/M35-ci-cd.md". -->

## What changes

<!-- The main changes, most important first. Say what a user or operator will notice. -->

## How it was tested

<!-- What you ran or tried, and the result. For a change in the web app, add a screenshot. -->

## Needs attention

<!-- Delete the lines that do not apply, and explain the others. Write "None" if nothing is left. -->

- **Database:** a migration, and what it does to existing data
- **Settings:** new, renamed or removed environment variables or `portals.yml` fields
- **Public interfaces:** changes to the API, an AI prompt contract or the Docker setup
- **Dependencies or outbound connections:** what was added, why, and its license
- **Steps by hand:** anything to do before or after the merge
- **Known gaps:** what this does not solve

## Checklist

- [ ] It does one thing, and I have read every changed line, including AI-generated ones
- [ ] `make format`, `make lint`, `make test` and `make test-integration` pass
- [ ] Tests and documentation cover the new behavior
- [ ] It contains no secrets, real resumes, personal data or links to AI sessions

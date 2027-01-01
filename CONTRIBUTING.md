# Contributing to OpenCareerBazaar

Thank you for helping. Bug reports, portal configurations, documentation and code are
all welcome.

## Before you start

- **Bug:** open an issue with the steps, what you expected and what happened.
- **New feature:** open an issue first, so that we can agree on it before you build it.
  Planned work is in the [roadmap](docs/roadmap.md).
- **Security problem:** do not open an issue. See [SECURITY.md](SECURITY.md).

Never include real resumes, personal data, API keys or your `portals.yml` in an issue,
a test or a commit. Use invented people.

## Set up

You need Docker with Compose, and `make`. The [README](README.md#getting-started)
explains the setup.

Collect jobs only from sites that allow it. Keep `CRAWLER_RESPECT_ROBOTS_TXT=true` and
use modest request rates.

## Make a change

1. Create a branch from `main`.
2. Keep the change small and about one thing. Do not change unrelated code.
3. Follow the conventions in [AGENTS.md](AGENTS.md). They apply to people and AI agents.
4. Update the tests and the documentation in the same change.
5. Run the checks:

   ```bash
   make format
   make lint
   make test
   make test-integration
   ```

6. Open a pull request and fill in its template. It asks what changes, why, and how you
   tested it.

GitHub runs the same checks, and a pull request can be merged only when all pass. If
the formatting is wrong on a branch of this repository, a bot commits the fix: run
`git pull` before your next push. In a fork, run `make format` yourself.

CodeRabbit, an AI, also reviews each pull request. Fix its findings, or answer why not.

You may use AI tools. You are responsible for the result: read it, understand it and
test it before you submit it.

## License

The project uses the [GNU Affero General Public License, version 3](LICENSE). By
submitting a contribution, you agree that it is published under the same license, and
you confirm that you have the right to submit it.

New dependencies must have a license that is compatible with it. MIT, BSD, Apache-2.0,
ISC, MPL-2.0 and LGPL-3.0 are fine.

# M35 — CI/CD: GitHub, automatic checks and deployment

**Status:** T1 to T3 done on 1 January 2027; T4 to T6 and the files of T7 and T8 are
written and tested locally, and wait for their first run on GitHub and a server (interview of 31 December 2026)
**Branch:** `feature/M35-ci-cd-deployment`, one pull request at the end, see [§12](#12-tasks)

## 1. Context

The repository has never been pushed, no check runs automatically, and the
application has never been deployed. A lost laptop would lose the project, and a
broken change reaches `main` unless someone remembers to run `make lint`,
`make test` and `make test-integration`.

M35 publishes the code on GitHub, checks and formats every pull request, and
deploys every merge to a test server. **Production is deferred**
([§15](#15-deferred-production)): until then, the test server is the only server.

## 2. Goals

- The code is public on GitHub under an open-source license.
- Every pull request is formatted, linted and tested automatically. Formatting
  changes are committed to the branch by a bot.
- A pull request can merge into `main` only when all checks pass.
- Every merge builds the Docker images and deploys them to the test server.
- A failed deployment puts back the previous version and its data without help.

## 3. Non-goals

- **Production:** the server, its workflow and its settings are deferred, see
  [§15](#15-deferred-production).
- **Scheduled off-server backups** and monitoring: M40. The dump taken before a
  deployment only protects that deployment.
- **Deployment without downtime.** Each deployment shows a maintenance page.
- **Preview servers** per pull request.
- **Browser end-to-end tests:** M40.
- **Local models (Ollama) on the test server.** All AI calls go through the router to
  external providers. Qdrant is left out too, because no code uses it.

## 4. Decisions

Choices 1 to 11 were made in the interview. Choices 12 to 18 are defaults that
were approved with the plan.

| # | Decision | Choice |
|---|---|---|
| 1 | Repository | Public, `wjoane/opencareerbazaar`: personal account, GitHub Free |
| 2 | First push | Only `main`. Older branches, including `production`, stay local |
| 3 | License | AGPL, version 3 only (`AGPL-3.0-only`), in place before the first push |
| 4 | Formatting | One commit formats the whole repository, then the bot is switched on |
| 5 | Test server | A new rented VPS with Docker Compose |
| 6 | Production | **Deferred.** Later the same deployment as test, with a manual trigger |
| 7 | Test access | `test.opencareerbazaar.org`, automatic HTTPS, one shared password |
| 8 | Test data | Scheduler on, **all enabled portals** until production starts, separate AI keys |
| 9 | Failed deployment | Previous images and the database dump are restored automatically |
| 10 | Secrets | A separate encrypted `.secrets` file on the server; each later server gets its own |
| 11 | Decryption key | A GitHub environment secret, sent with each deployment. A copy is kept in the owner's password manager |
| 12 | Merge rules | Pull requests only, squash merge, up-to-date branch, no bypass, no approving review (GitHub does not allow approving your own pull request) |
| 13 | Required checks | Format, lint, tests and integration tests |
| 14 | Merged branches | Kept, as [AGENTS.md](../../AGENTS.md) asks |
| 15 | Production trigger | **Deferred.** "Run workflow" button in GitHub Actions, for a version that succeeded on test |
| 16 | Image registry | GitHub Container Registry (GHCR), public images, tagged with the full commit ID |
| 17 | Reverse proxy | Caddy: gets and renews certificates itself |
| 18 | Encryption tool | [age](https://github.com/FiloSottile/age): one small program, reads the key from standard input |

## 5. Overview

```mermaid
flowchart TD
    B[Push to a branch with a pull request] --> F[Format]
    F -->|files changed| BC[Bot commits to the branch] --> B
    F -->|already clean| OK{All checks pass?}
    B --> L[Lint] --> OK
    B --> T[Tests] --> OK
    B --> I[Integration tests] --> OK
    OK -->|no| X[Merge blocked]
    OK -->|yes| M[Squash merge to main]
    M --> IMG[Build images, push to GHCR]
    IMG --> DT[Deploy to test]
    DT -->|success| LIVE[New version runs on test]
    DT -->|failure| OLD[Old version and data restored]
```

New files:

| File | Purpose |
|---|---|
| `LICENSE`, `CONTRIBUTING.md`, `SECURITY.md` | Open-source basics |
| `.github/workflows/ci.yml` | Checks on pull requests |
| `.github/rulesets/main.json` | Rules for `main`, to import in the GitHub settings |
| `docker-compose.ci.yml` | Runs the checks on the code inside the images |
| `.github/workflows/ai-review.yml` | AI review of each new pull request (T9) |
| `.github/workflows/deploy.yml` | Build, deploy to test after a merge |
| `docker-compose.server.yml` | Server overrides: registry images, proxy, no public service ports |
| `infra/caddy/Caddyfile` | HTTPS, password, maintenance page |
| `infra/deploy/ocb-deploy` | Small fixed entry point installed on the server |
| `infra/deploy/deploy.sh` | The deployment itself |
| `infra/deploy/server.env.example`, `infra/deploy/secrets.example` | Templates of the server settings; every name in them is required |
| `docs/operations.md` | Server setup and runbook |

## 6. Repository setup

### 6.1 Before the first push

1. Add `LICENSE` with the unmodified AGPL-3.0 text and a `license` entry in every
   `pyproject.toml` and in `apps/web/package.json`.
2. Check that the licenses of all Python and npm dependencies are compatible with
   AGPL-3.0.
3. Scan the history of `main` with gitleaks.

Results on 1 January 2027:

- **Licenses:** every installed Python and npm dependency is compatible.
- **Secrets:** gitleaks reports 13 findings, all false: prompt names (`prompt_key`) and
  test values. Repeat the scan right before the push.
- **Addresses:** all commits on `main` use `git@wjoane.me`.

Two things need no action, but must be known:

- `apps/api/tests/test_error_utils.py` contains a fake AWS key as test data.
- Some default passwords from `.env-example` are in the history. **No server may
  use them.**

Only `main` is pushed: `git push -u origin main`. Never use `--mirror` or
`--all`: the other branches stay local.

All commits use `git@wjoane.me`. In the GitHub
account, this must also be the address for web-based commits, because GitHub
writes the squash merges. Check before the push that no other personal address
appears: `git log main --format='%ae%n%ce' | sort -u`.

### 6.2 Rules for `main`

A repository ruleset, available for public repositories on GitHub Free:

- Changes only through a pull request, with 0 required approvals.
- Required checks: `format`, `images`, `lint`, `test`, `test-deploy`, `test-integration`.
- The branch must be up to date with `main`.
- Only squash merges. Force pushes and deletion are blocked.
- The bypass list is empty, so the rules also apply to the owner.

Further settings: automatic branch deletion off; workflows from outside
contributors need approval; the default `GITHUB_TOKEN` is read-only; secret
scanning with push protection is on.

### 6.3 GitHub secrets

| Secret | Scope | Purpose |
|---|---|---|
| `FORMAT_DEPLOY_KEY` | Repository | Write deploy key for the format bot |
| `DEPLOY_SSH_KEY` | Environment `test` | May only start the deploy entry point |
| `SECRETS_AGE_KEY` | Environment `test` | Decrypts `.secrets` on the server |

The environment also has the variables `DEPLOY_HOST` and `DEPLOY_KNOWN_HOSTS`
(the server's SSH fingerprint, so that the connection cannot be redirected). It
accepts only workflows started from `main`.

## 7. Checks on pull requests (`ci.yml`)

The workflow runs for each pull request against `main`. A newer commit cancels
the older run. The deleted workflow is the starting point:
`git show 9d1aaec^:.github/workflows/ci.yml`.

| Check | What runs | Services |
|---|---|---|
| `format` | `make format-local` | None |
| `test-deploy` | `make test-deploy` and ShellCheck on the deployment scripts | None |
| `images` | Builds the API and web images into the build cache | None |
| `lint` | `make lint` | API and web containers |
| `test` | `make test` | API and web containers |
| `test-integration` | `make db-migrate`, `make test-integration` | API container, Postgres, Redis and MinIO |

The Makefile stays the only place that defines how a check runs. Two changes
are needed:

- `docker compose exec` must work without a terminal: `EXEC_FLAGS=-T`.
- `make format-local` runs the formatters directly, so that the format check does not
  have to build the large backend image.

The checks use the images from `images`. They must not run without it: GitHub counts a
skipped required check as passed, so `images` is a required check itself. A merge to
`main` also builds the images, because a pull request can only read the cache of `main`.

The jobs share a build cache. No check calls a real AI provider or needs a secret.

### 7.1 Format bot

1. Install the pinned formatters: `ruff`, and `prettier` through
   `npm ci --ignore-scripts`.
2. Run `make format-local`.
3. No changes: the check passes.
4. Changes: the check fails and passes them to a second job, `format-bot`. It commits
   them as `style: apply automatic formatting` and pushes to the branch. This starts a
   new run, in which the check passes.

Rules:

- The push uses `FORMAT_DEPLOY_KEY`. GitHub restricts new runs for pushes made
  with the default `GITHUB_TOKEN`, so required checks could stay missing.
- Only `format-bot` has the key. It runs no code from the branch and accepts changes
  in `apps/`, `packages/`, `tests/` and `scripts/` only.
- The bot stops without pushing when the branch received a newer commit.
- **Pull requests from forks** get no secrets, so the bot cannot push there. The
  check fails and names the command to run: `make format`.

After a bot commit, the author must run `git pull` before the next push.

### 7.2 First formatting

On 31 December 2026, 262 of 432 Python files did not match `ruff format`, and
`make format` covered only `apps/api` and `apps/web`.

1. Pin `ruff` and `prettier` to one exact version everywhere.
2. Extend `make format` to `packages/`, `tests/` and `scripts/`.
3. Format everything in one commit that contains nothing else.

The milestone is squash merged, so `main` has no separate formatting commit and `git blame`
shows the M35 commit for the lines it reformatted. Git can hide whole commits only, and
hiding this one would also hide the real changes of M35.

### 7.3 AI review

When a pull request is opened, or changes from draft to ready, an AI reviews it
automatically (T9):

- It follows the "Code review conventions" of `AGENTS.md` and comments on the changed lines.
- It only advises. It is not a required check, cannot approve or merge, and cannot push.
- The owner reads every finding, and fixes it or answers it, before merging.
- Code and comments in a pull request can contain instructions for the AI. It therefore
  gets read access to the code and may write comments, nothing else.
- Code is sent to the provider. It is public anyway.

The provider is still to be chosen:

| Option | For | Against |
|---|---|---|
| [Claude Code Action](https://github.com/anthropics/claude-code-action) (recommended) | Runs in our own workflow with our own rules | Needs a repository secret, and uses the owner's Claude plan or API credit. No review for forks, because they get no secrets |
| [CodeRabbit](https://www.coderabbit.ai/oss) | Free for public repositories; no secret needed | Another company's app gets access to the repository; its limits can change |

## 8. Images

A merge to `main` builds and pushes three images:

| Image | Used by |
|---|---|
| `ghcr.io/wjoane/opencareerbazaar-backend` | API, workers, scheduler, migrations |
| `ghcr.io/wjoane/opencareerbazaar-frontend` | Web |
| `ghcr.io/wjoane/opencareerbazaar-mlflow` | MLflow |

Each image is tagged with the full commit ID. An unchanged image is rebuilt from
the cache, so all three always exist for a version. There is no `latest` tag: a
server always runs one exact version. Nothing in an image depends on the server,
so production can later use the images that were tested.

The images are public, so they must not contain `.env`, `config/portals.yml` or
any key. GitHub builds them from a clean checkout, which has none of these, and
`.dockerignore` excludes the first two in local builds.

### 8.1 Problems to fix first

| Problem | Where | Fix |
|---|---|---|
| Next.js fixes the `/api` target when the image is built, so it would call `localhost:8088` | `apps/web/next.config.mjs` | On servers, Caddy sends `/api/*` directly to the API. Server-side requests keep using `API_BASE_URL` at runtime |
| Login limits see the proxy's address instead of the visitor's | `apps/api/app/routers/auth.py` | The API trusts the forwarded address from Caddy. The API port is not published, so nobody else can set it |
| Production image contains test and lint tools | `apps/api/Dockerfile` | Install `[dev]` and copy `tests/` only in the `development` stage. Their versions are in `constraints-dev.txt` |
| Moving tags for MinIO, LiteLLM, Ollama and Qdrant | `docker-compose.yml` | Pin exact versions; see [`infra/README.md`](../../infra/README.md#image-versions) |
| MinIO deleted its public images | `docker-compose.yml` | Use the maintained fork `pgsty/silo` |
| MLflow server (3.14) is older than the client (3.19) | `infra/mlflow/Dockerfile` | Use 3.19 for both and pin the added packages |
| The web container receives every password and key | `docker-compose.yml` | On servers it gets only `API_BASE_URL` |
| MinIO, LiteLLM and MLflow ports are public | `docker-compose.prod.yml` | `docker-compose.server.yml` opens them on the server itself only, for SSH tunnels |

`docker-compose.server.yml` replaces `docker-compose.prod.yml`, `make prod-up` and
`make prod-down`. It is used together with `docker-compose.yml` and reads `OCB_VERSION`,
`OCB_HOME`, `SITE_ADDRESS`, `SITE_USER` and `SITE_PASSWORD_HASH` from `.env`. The hash
contains `$` signs, so it must be in single quotes.

## 9. Server

### 9.1 Test server

- One VPS with a current Debian or Ubuntu LTS. **Estimate:** 8 GB RAM and 40 GB
  disk. The part of the development stack that was running used about 2 GB,
  without workers, scheduler, Redis and MLflow. Collecting all portals needs more
  disk space over time: measure after the first full scan and watch the growth.
- Open ports: 22, 80 and 443. SSH accepts keys only.
- MinIO, LiteLLM and MLflow are reached through an SSH tunnel.
- Automatic security updates for the operating system.

Folder `/opt/opencareerbazaar`:

| Path | Content |
|---|---|
| `releases/<commit>/` | Compose files and deploy script of a version |
| `config/server.env` | Settings that are not secret |
| `config/portals.yml` | All portals that are enabled in the owner's configuration (§9.4) |
| `config/.secrets` | Encrypted secrets |
| `caddy/` | Caddy configuration and maintenance page, copied from the release. The site is closed while `maintenance.on` exists here |
| `dumps/` | Database dumps, the newest five |
| `logs/` | Application and deployment logs |
| `current` | Commit ID of the running version |

`APP_ENV` is `test`. With `development`, session cookies would
not be limited to HTTPS.

### 9.2 Access

Caddy serves `test.opencareerbazaar.org`. The whole site asks for one shared user name
and password, and tells search engines not to index it.

`opencareerbazaar.org` is assumed to belong to the owner. The DNS entry must exist
before Caddy can get a certificate.

### 9.3 Secrets

`.secrets` has the format of an `.env` file and is encrypted with age. It holds:

- passwords for Postgres, LiteLLM's and MLflow's databases, and MinIO;
- the S3 access keys and the LiteLLM master key;
- the API key of every provider in the AI router, different from the development keys;
- the hash of the shared test password.

All are newly generated for the server.

During a deployment, the key arrives through the SSH connection's standard input.
It is never a command argument, never logged and never written to the server's
disk. The decrypted values exist as a file only in memory (`/run`), and are
removed when the deployment ends, also after an error.

**Limits of this design:**

- Docker keeps the settings of each container on the server's disk. This is why
  containers restart after a reboot without the key, and also why anyone with
  root access can read the values. The encryption protects copies of `.secrets`,
  not a compromised server.
- Someone who controls the GitHub repository settings can deploy changed code,
  which could read the values. The GitHub account needs two-factor authentication.
- Without the copy in the password manager, a lost key means creating all secrets again.

To change a secret, the owner decrypts the file on their own computer, edits and
encrypts it, copies it to the server and starts a deployment.

### 9.4 Portals

Until production starts, the test server collects from **every enabled portal**, so
that the pipeline is tested with real volume. "All" means the 15 portals that are
switched on. The other 19 stay off, mostly because the site refuses crawlers or
no longer answers; see the [portal test guide](../portal-test-guide.md#34-portals-that-are-switched-off).

`config/portals.yml` is not in git. The owner copies it to the server once, and
again after each change. A new version of the application does not change it.

Expect this:

- **Volume:** the last scans found about 6,200 jobs on the ten portals that need no
  registered company. The five company-based portals add more once companies are
  registered.
- **AI calls:** each merged job can cost one call. The free provider refuses
  requests when there are too many. A failed job is retried at most five times and
  then stays `failed`, with gaps in its data, until it is retried by hand.
- **Double load on the job sites** if the development machine scans the same
  portals. Keep its scheduler off while the test server collects.
- **More free providers:** to handle this volume, the `free-llm-pool` in
  `infra/litellm/config.yaml` gets more free providers. Today it has only OpenRouter
  and Gemini. No local model is used.
- **AI limits** are counted per provider account or project. Separate keys only
  help if they belong to a separate project.

When production starts, the test server goes back to two small portals,
`workingnomads` and `jobicy`.

## 10. Deployment

### 10.1 Entry point

The `deploy` user's SSH key can only run `/usr/local/bin/ocb-deploy`. It belongs to
root and is not changed by deployments. It:

1. accepts exactly one argument, a full commit ID, and refuses anything else;
2. takes the lock, so that only one deployment runs;
3. checks that the commit is part of `main` in the public repository, and comes after
   the running version or is the same;
4. fetches that version into `releases/<commit>/`;
5. starts `infra/deploy/deploy.sh` of that version.

The `deploy` user can control Docker, which is equal to root access. The fixed
entry point is therefore what limits this key.

### 10.2 Steps

| # | Step | If it fails |
|---|---|---|
| 1 | Take a lock, so that only one deployment runs | Stop, site unchanged |
| 2 | Check that the new version comes after the running one | Stop, site unchanged |
| 3 | Decrypt `.secrets`; check that every required setting exists, and name missing ones | Stop, site unchanged |
| 4 | Check free disk space; pull all images | Stop, site unchanged |
| 5 | Switch on the maintenance page | Stop, site unchanged |
| 6 | Stop scheduler, workers, web, API, LiteLLM and MLflow. Postgres, Redis, MinIO and Caddy keep running | Restart the old version |
| 7 | Dump the app, LiteLLM and MLflow databases, and check the dumps | Restart the old version |
| 8 | `alembic upgrade head` with the new image | **Restore** |
| 9 | Start LiteLLM, MLflow, API and web | **Restore** |
| 10 | Health check | **Restore** |
| 11 | Write `current`, switch off the maintenance page | Report failure, look by hand |
| 12 | Start workers, then the scheduler; check that they respond | Report failure, look by hand |
| 13 | Delete old images, releases and dumps | Warn only |

**Restore** means: stop the new containers, recreate the three databases from the
dumps, start the previous version, run the health check, and switch off the
maintenance page. The workflow then ends as failed. If the restore itself fails,
the maintenance page stays on and the dump is kept.

**Why no user data is lost:** between the dump (7) and reopening (11), visitors see
only the maintenance page and no worker runs, so nobody can write. Workers start
after reopening because they would otherwise take waiting tasks that a restore
could not give back. The cost is that a worker that fails to start is reported,
but not rolled back. Step 10 therefore also loads the worker code once with the
new image, without starting a worker.

Tasks that were running in step 6 continue later: tasks have leases, and the
outbox tables are drained again by the scheduler.

**Limits:**

- After step 11 nothing is restored automatically.
- Files in MinIO are not rolled back. A restore can leave unused files behind.
- Going back to an older version is not supported, because its code does not know
  the newer database schema. Undo the change in a pull request instead.
- A new major Postgres version needs its own procedure.
- On the very first deployment there is nothing to restore. A failure leaves the
  maintenance page on.

### 10.3 Health check

- `GET /health` of the API answers.
- A read through the API reaches the database.
- `alembic current` equals `alembic heads`.
- The web container serves the landing page.
- LiteLLM and MLflow answer.
- Celery can load its application with the new image.

After reopening, the workflow checks the public address from outside: valid HTTPS,
and on test a request for the password.

### 10.4 Workflow

`deploy.yml` starts after each push to `main`, builds the images and
deploys them to the test server. A running deployment is never cancelled. If several merges
wait, only the newest is deployed.

### 10.5 Public logs

Everyone can read the workflow logs. The deploy script therefore prints only step
names, results and the commit ID. Command output, container logs and errors go to
`/opt/opencareerbazaar/logs/` on the server.

## 11. Security summary

| Risk | Measure |
|---|---|
| A fork's pull request reads secrets | Only `pull_request` is used, never `pull_request_target`; outside runs need approval |
| A changed third-party action runs our jobs | All actions are pinned to a commit ID; the workflow token is read-only unless a job needs more |
| A stolen deploy key gives a shell | The key can only start `ocb-deploy`, with a commit from `main` |
| Build code takes over a server | Checks run on GitHub's machines. No self-hosted runner, which is unsafe for public repositories |
| Known default passwords are used | Step 3 refuses the values from `.env-example` |
| Resume data on the test server | Only fictional resumes on test, as in the [manual test guide](../manual-test-guide.md) |

New outbound connections: servers to GitHub, GHCR, the other image registries and
Let's Encrypt; GitHub Actions to the servers over SSH.

## 12. Tasks

| Task | Content | Done by |
|---|---|---|
| T1 | License, `CONTRIBUTING.md`, `SECURITY.md`; correct the outdated docs and unused settings listed in the [roadmap](../roadmap.md) | Agent |
| T2 | Pin formatters and dependencies, extend `make format`, format everything (§7.2) | Agent |
| T3 | Secret scan, create the GitHub repository, push `main` (§6.1) | Owner, with prepared commands |
| T4 | `ci.yml`, format bot, ruleset (§6.2, §7) | Agent; owner adds key and settings |
| T5 | Images, `docker-compose.server.yml`, Caddy (§8, §9.2); more free providers in the AI router (§9.4) | Agent; owner creates the provider accounts |
| T6 | `ocb-deploy`, `deploy.sh` and their tests (§10) | Agent |
| T7 | Rent the VPS, DNS, server setup, `.secrets` (§9) | Owner, with a guide in `docs/operations.md` |
| T8 | Deploy workflow, runbook, final checks | Agent; owner adds environment secrets |
| T9 | Automatic AI review of new pull requests (§7.3) | Agent; owner chooses the provider and adds its access |

Order: T1 → T2 → T3 → T4 → T5 → T6 → T9 → T7 → T8. T7 can start at any time.

The whole milestone is made on one branch with one commit per task. `main` stays at the
end of M43 until M35 is ready. Then the branch is pushed, one pull request is opened and
reviewed, and it is squash merged. Consequences:

- Proofs 1, 2 and 4 of §13 are shown on that pull request or on test pull requests that
  are closed afterwards.
- The AI review starts to work with the M35 pull request itself, if the chosen provider
  allows a workflow that is not on `main` yet. Otherwise it starts with the next one.
- `deploy.yml` runs for the first time with the merge, so the proofs on the server follow it.

Also update: `README.md` ("There is no CI yet"), `infra/README.md`, `.env-example`,
and the branch rules in `AGENTS.md`, which describe a local squash merge.

## 13. Verification

M35 is done when each of these has been shown once:

Proofs 6 (password), 8, 9 and 10 were rehearsed locally on 1 January 2027 with the real
images and databases: a migration that deleted all users and then failed left the account
and its session intact. A normal update closed the site for about 40 seconds. They are
repeated on the real server.

| # | Proof |
|---|---|
| 1 | A badly formatted pull request gets one bot commit, and all checks run on that commit |
| 2 | A pull request with a failing test cannot be merged, also not by the owner |
| 3 | A direct push to `main` is refused |
| 4 | A pull request from a fork runs without secrets, and the format check only reports |
| 5 | A merge appears on `test.opencareerbazaar.org` without manual steps |
| 6 | The site asks for the password; ports other than 22, 80 and 443 are closed |
| 7 | Sign-up, resume upload and matching work on the test server, and every enabled portal has completed a scan, except company-based portals without a registered company |
| 8 | A deliberately broken migration ends with the old version running and unchanged data |
| 9 | A version that does not start ends the same way |
| 10 | A missing setting stops the deployment while the site stays up |
| 11 | After a server restart the application comes back by itself |
| 12 | The public logs and images contain no secrets |

Proofs 8 to 10 are first run locally against the Compose stack in T6, then once on
the test server.

## 14. Risks and open points

| Risk | Handling |
|---|---|
| CI takes too long because the backend image is about 3 GB | Measure in T4; the smaller production image and the build cache help |
| The server is too small | Measure in T7 before choosing the final size |
| The free AI provider refuses many requests, because all portals are collected | Add more free providers to the router (T5); watch failed rows on the admin dashboard |
| New AI providers receive job ads and resume content | Check each provider's terms on storing and training before adding it; update the egress notes in the docs and the UI; only fictional resumes on test |
| Free models differ in quality | Check structured output with each new model before it joins the pool |
| Collected data fills the disk | Check free space after the first full scan; step 4 stops a deployment when space is low |
| The owner is blocked by the rules in an emergency | The ruleset can be switched off in the settings, which GitHub records |
| Published code cannot be taken back | Secret scan and history check before T3 |

To be confirmed during implementation:

- that the owner controls `opencareerbazaar.org`;
- the VPS provider;
- which free AI providers join the router;
- that a deploy key push starts all required checks (T4);
- that the shared password does not disturb the web app's own requests (T5).

## 15. Deferred: production

Not part of M35. Start it when M36 (data deletion) and the backups in M40 are done,
because real users will then store resumes.

The deployment script, images and Compose file from M35 are reused. Still to do:

- [ ] Rent and set up the production server, with its own `.secrets`, keys and AI accounts
- [ ] GitHub environment `production` with its own secrets
- [ ] Move the deploy job to a shared workflow and add `deploy-production.yml`: a
      "Run workflow" button that takes a commit ID, accepts only a commit that was
      deployed successfully to test, and builds nothing
- [ ] Public address without the shared password, and `APP_ENV=production`
- [ ] Move the collection of all portals to production; reduce test to
      `workingnomads` and `jobicy`

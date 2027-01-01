# Manual test guide — everything shipped up to M31

This guide walks you through testing every feature that exists today, starting
from an empty system. Follow it top to bottom. You do not need to know how the
code works. Every step tells you exactly what to do and what you should see.

- **Time needed:** about 4–6 hours, much of it waiting while the system works.
- **Written against:** branch `bugfix/M31-manual-test-session`, migrations up
  to `0019`.

---

## 0. How to use this guide

### 0.1 Reading a step

Every step looks like this:

- [ ] **X-00 — Short name**
  - **Do:** what to click or type.
  - **Expect:** what you should see.

Tick the box when the result matches. If it does not, write the step ID and
what you saw in the [Findings log](#appendix-b--findings-log) at the end. Then
continue unless the step says otherwise.

Markers used:

| Marker | Meaning |
|---|---|
| 🖥️ | Do this in the **browser** |
| ⌨️ | Do this in the **terminal** (copy the command exactly) |
| ⏳ | You will have to **wait**; the step says roughly how long |
| 🔍 | **Observe and record.** No expected behavior is defined; write down what happens so we can decide if it is right. |

### 0.2 Words used in this guide

| Word | Plain meaning |
|---|---|
| **Portal** | A job website the system collects jobs from (for example Working Nomads). |
| **Pipeline** | The chain of background steps that turns raw job ads into clean, searchable jobs: *collect → clean up → merge duplicates → fill gaps with AI*. |
| **Cluster** | One job after duplicates are merged. If the same job is posted on 3 sites, you see it once with "3 sources". |
| **Profile** | Your CV turned into structured data (experience, education, skills). |
| **Finalize** | Lock a profile so it can no longer change. Only locked profiles get matched to jobs. |
| **Match filter** | Rules saying which jobs to score against a profile (for example "remote only"). |
| **Score** | A number from 0.00 (bad fit) to 1.00 (perfect fit) for one job against one profile. |
| **LLM** | The AI text model (Gemini/OpenRouter by default) that reads CVs and scores jobs. |
| **Model** | A small prediction model the system trains per profile from the LLM scores and your feedback. Once trained, it takes over scoring from the LLM. |
| **Admin** | A user with extra rights who can see the monitoring dashboards. |

### 0.3 Terminal basics

- Open a terminal. Every terminal command assumes you are in the project
  folder. Run these two lines **every time you open a new terminal window**:

  ```bash
  cd ~/Workspace/prototype/opencareerbazaar
  alias dc='docker-compose -f docker-compose.yml -f docker-compose.dev.yml'
  alias ocbsql='docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec -T postgres psql -U opencareerbazaar -d opencareerbazaar -c'
  ```

  `dc` is a shortcut for "talk to our Docker containers". `ocbsql "…"` runs one
  database query and prints the result as a small table.
- To stop a command that keeps running (for example `dc logs -f`), press
  **Ctrl + C**.
- This machine uses `docker-compose` (with a dash). `docker compose` (with a
  space) does **not** work here.

---

## 1. Preparation (do once, before wiping anything)

### 1.1 Things you need

- [ ] **PREP-01 — Docker works**
  - **Do:** ⌨️ `docker --version && docker-compose --version`
  - **Expect:** Two version lines and no error.

- [ ] **PREP-02 — AI provider keys are set**
  - **Do:** ⌨️ `grep -cE "^(GEMINI|OPENROUTER)_API_KEY=replace-me" .env`
  - **Expect:** `0`. Any other number means a key is still a placeholder: put
    a real key in `.env` before continuing. The command never prints the keys.

- [ ] **PREP-03 — Two browser windows**
  - **Do:** Open one normal browser window and one **private/incognito**
    window. Each one can be signed in as a different user.
  - **Expect:** Both open.

- [ ] **PREP-04 — Test accounts (write these down)**

  | Who | Email | Password (min. 12 characters) |
  |---|---|---|
  | Alice (main user) | `alice@example.com` | `AliceTest-2026!` |
  | Bob (second user) | `bob@example.com` | `BobTesting-2026!` |
  | Admin | `admin@example.com` | `AdminTest-2026!` |

### 1.2 Privacy warning

Resume text and job ads are sent to **external AI providers** (Gemini /
OpenRouter). Profile extraction sends the **whole resume**. Matching sends a
copy with your name, email, phone and links removed. **Use the fictional
resume below, not your real one.**

### 1.3 Make the test files

- [ ] **PREP-05 — Create a test-files folder**
  - **Do:** ⌨️ `mkdir -p ~/ocb-test-files`
  - **Expect:** No output.

- [ ] **PREP-06 — Create the fictional resume (PDF and DOCX)**
  - **Do:**
    1. Open LibreOffice Writer (or Word / Google Docs).
    2. Paste the text below.
    3. Save it twice into `~/ocb-test-files/`:
       - as `good-resume.docx` (*File → Save As → Word 2007-365 (.docx)*)
       - as `good-resume.pdf` (*File → Export as PDF*)

    ```text
    Jordan Example
    jordan.example@example.com · +32 470 00 00 00 · Brussels, Belgium
    https://www.linkedin.com/in/jordan-example-test

    SUMMARY
    Backend software engineer with 7 years of experience building Python and
    TypeScript web services, data pipelines and cloud infrastructure.

    EXPERIENCE
    Senior Backend Engineer — Zephyrine Analytics (2021-03 – present)
    Built FastAPI microservices on PostgreSQL, Redis and Docker; led a team of 4;
    cut API latency by 40%.

    Software Engineer — Quillmark Systems (2018-01 – 2021-02)
    Developed data ingestion pipelines in Python and Celery; deployed on AWS.

    Junior Developer — Brightwater Labs (2016-09 – 2017-12)
    Maintained a Django web application and wrote React front-end components.

    EDUCATION
    Master of Science in Computer Science — Université Libre de Bruxelles (2016)
    Bachelor of Science in Computer Science — Université Libre de Bruxelles (2014)

    SKILLS
    Python, FastAPI, Django, PostgreSQL, Redis, Celery, Docker, Kubernetes, AWS,
    TypeScript, React, Git, CI/CD

    LANGUAGES
    French (native), English (C1), Dutch (B1)

    CERTIFICATIONS
    AWS Certified Developer – Associate (2022)
    ```

  - **Expect:** Two files exist: ⌨️ `ls -la ~/ocb-test-files`.
  - **Note:** "Zephyrine" and "Quillmark" are deliberately unusual words.
    They are used later to check that resume text never shows up in log files.

- [ ] **PREP-07 — Create the "bad" files**
  - **Do:** ⌨️ Run these one by one:

    ```bash
    cd ~/ocb-test-files
    echo "this is not a pdf" > fake.pdf                 # text file pretending to be a PDF
    : > empty.pdf                                       # empty file
    head -c 11000000 /dev/urandom > big.pdf             # 11 MB file (over the limit)
    head -c 3000 good-resume.pdf > corrupt.pdf          # cut-off PDF
    cp /usr/share/icons/hicolor/256x256/apps/*.png photo.png 2>/dev/null || echo "copy any .png picture here as photo.png"
    sudo apt-get install -y qpdf img2pdf                # tools for the next two files
    qpdf --encrypt secret secret 256 -- good-resume.pdf locked.pdf    # password-protected PDF
    img2pdf photo.png -o scanned.pdf                    # PDF that contains only an image
    cd ~/Workspace/prototype/opencareerbazaar
    ```

  - **Expect:** ⌨️ `ls ~/ocb-test-files` lists: `big.pdf corrupt.pdf empty.pdf
    fake.pdf good-resume.docx good-resume.pdf locked.pdf photo.png scanned.pdf`.

### 1.4 Limit the job sources for the test

`config/portals.yml` currently has about **25 enabled portals**. Starting from
scratch with all of them would collect thousands of jobs and make thousands of
AI calls. For a controlled test, keep only two.

- [ ] **PREP-08 — Back up the portal list and switch all portals off**
  - **Do:** ⌨️

    ```bash
    cp config/portals.yml config/portals.full.yml
    sed -i 's/^  enabled: true$/  enabled: false/' config/portals.yml
    grep -c "^  enabled: true" config/portals.yml
    ```

  - **Expect:** The last command prints `0`.

- [ ] **PREP-09 — Switch two portals back on**
  - **Do:**
    1. Open `config/portals.yml` in a text editor.
    2. Search for `- id: workingnomads`. Two lines below it, change
       `  enabled: false` to `  enabled: true`.
    3. Do the same for `- id: jobicy`. If you know two other portals
       work better, use those instead, and replace `workingnomads` and
       `jobicy` everywhere in this guide. Choose small portals: every job
       can cost one AI call, and `weworkremotely` for example has over 1,200.
    4. Save.
  - **Expect:** ⌨️ `grep -c "^  enabled: true" config/portals.yml` prints `2`.

### 1.5 Speed up the learning loop for the test (recommended)

With the default settings, a profile needs 100 scored jobs before its first
model trains, and the maintenance job runs once an hour. These temporary
settings make the whole loop testable in one session.

- [ ] **PREP-10 — Add temporary test settings**
  - **Do:** ⌨️

    ```bash
    cat >> .env <<'EOF'

    # --- TEMPORARY manual-test settings (remove after the test, see section 16) ---
    MATCHING_PROFILE_SCORING_CAP=80
    MATCHING_MIN_TRAINING_LABELS=40
    MATCHING_DISPATCH_INTERVAL_SECONDS=60
    MATCHING_MAINTENANCE_INTERVAL_SECONDS=300
    MATCHING_DRIFT_MIN_LABELS=5
    MATCHING_MIN_HOLDOUT_R2=-100
    EOF
    tail -n 8 .env
    ```

  - **Expect:** The last 8 lines of `.env` show the block above.
  - **What these do:** Saving a match filter scores at most 80 jobs. The first
    model trains after 40 scores. Jobs are checked for scoring every minute.
    Retraining and the AI "trickle" run every 5 minutes. 5 disagreeing pieces
    of feedback trigger a retrain. The last line switches off the minimum
    quality of a model: 40 scores rarely train a good one, and without an
    active model most steps of section 11 cannot be tested.

---

## 2. Start from scratch

### 2.1 Wipe everything

> ⚠️ This **permanently deletes** every user, resume, job, score, trained
> model and stored file in the local system, including downloaded Ollama
> models. Do not use `make clean` instead: it also deletes
> `apps/web/node_modules`, which the web container needs in development.

- [ ] **FRESH-01 — Stop and delete all containers and data**
  - **Do:** ⌨️ `dc down -v --remove-orphans`
  - **Expect:** Lines like `Removing opencareerbazaar_api_1 ... done` and
    `Removing volume opencareerbazaar_postgres_data`. No errors.

- [ ] **FRESH-02 — Confirm the data volumes are gone**
  - **Do:** ⌨️ `docker volume ls | grep opencareerbazaar`
  - **Expect:** No output.

- [ ] **FRESH-03 — Delete the old scheduler memory and log files**
  - **Do:** ⌨️

    ```bash
    rm -f apps/api/celerybeat-schedule
    sudo rm -rf logs/api logs/deduplication logs/documents logs/enhancement logs/ingestion logs/matching logs/normalization
    rm -rf data/processed/*
    ls logs
    ```

  - **Expect:** `ls logs` shows nothing, or only `.gitkeep`.
  - **Why:** The scheduler remembers when it last ran in
    `apps/api/celerybeat-schedule`. An old file makes every scheduled job
    "overdue" at startup, which would immediately start crawling.

### 2.2 Start the system

- [ ] **FRESH-04 — Build and start**
  - **Do:** ⌨️ `make dev-up`
  - **Expect:** ⏳ The first build takes 5–20 minutes. It ends with lines like
    `Creating opencareerbazaar_api_1 ... done`. No red `ERROR` lines.

- [ ] **FRESH-05 — All services are running**
  - **Do:** ⌨️ `dc ps`
  - **Expect:** 11 services with state `Up`: `api`, `worker`,
    `scraper-worker`, `scheduler`, `web`, `postgres`, `redis`, `minio`,
    `litellm`, `ollama`, `mlflow`. `qdrant` is **not** listed (it is reserved
    for future work).

- [ ] **FRESH-06 — The extra databases were created**
  - **Do:** ⌨️ `dc exec -T postgres psql -U opencareerbazaar -d postgres -c '\l' | grep -E "opencareerbazaar|mlflow|lightllm|litellm"`
  - **Expect:** Three databases: `opencareerbazaar`, `mlflow`, and `lightllm` (the
    LiteLLM database name set in your `.env`).

- [ ] **FRESH-07 — Create the database tables**
  - **Do:** ⌨️ `make db-migrate`
  - **Expect:** Many `Running upgrade ...` lines. The last one mentions
    `0020_ats_board_tracking`. No error. Workers may have logged errors about
    missing tables before this step; that is expected.

- [ ] **FRESH-08 — No users exist yet**
  - **Do:** ⌨️ `make user-list`
  - **Expect:** `No users found.`

### 2.3 Check each service in the browser

- [ ] **FRESH-09 — API health**
  - **Do:** 🖥️ Open <http://localhost:8088/health>
  - **Expect:** `{"status":"ok"}`

- [ ] **FRESH-10 — API documentation page**
  - **Do:** 🖥️ Open <http://localhost:8088/docs>
  - **Expect:** A page titled **OpenCareerBazaar API 0.1.0** with groups `health`,
    `auth`, `clusters`, `resumes`, `profiles`, `matching`, `admin`.

- [ ] **FRESH-11 — Web app**
  - **Do:** 🖥️ Open <http://localhost:3000>
  - **Expect:** ⏳ The first load can take 20–60 s while the page is compiled.
    You see **"Find the jobs that actually fit"** with buttons **Get started**
    and **How it works**.

- [ ] **FRESH-12 — File storage (MinIO)**
  - **Do:** 🖥️ Open <http://localhost:9001>. Log in with user `minioadmin` and
    the `MINIO_ROOT_PASSWORD` value from `.env`.
  - **Expect:** You are logged in. The bucket list is **empty** on a fresh
    start. Keep this tab open; it is used again later.

- [ ] **FRESH-13 — Model tracking (MLflow)**
  - **Do:** 🖥️ Open <http://localhost:5000>
  - **Expect:** The MLflow page loads. It shows only a `Default` experiment, or
    none.

- [ ] **FRESH-14 — AI gateway (LiteLLM)**
  - **Do:** 🖥️ Open <http://localhost:4000/health/liveliness>
  - **Expect:** A short "alive" message.

- [ ] **FRESH-15 — Background workers are ready**
  - **Do:** ⌨️ `dc logs --tail=20 worker`, then `dc logs --tail=20 scraper-worker`
  - **Expect:** Each shows a line ending in `ready.`

- [ ] **FRESH-16 — Scheduler is ticking**
  - **Do:** ⌨️ `dc logs --tail=30 scheduler`
  - **Expect:** `beat: Starting...`, then repeated lines like
    `Scheduler: Sending due task ingestion-dispatch-due-scrape-jobs` about
    every 10 s, and `drain-stalled-outboxes` about every 60 s.

---

## 3. Public pages (signed out)

Use the **normal** browser window.

- [ ] **PUB-01 — Landing page header**
  - **Do:** 🖥️ Open <http://localhost:3000>
  - **Expect:** The header shows the logo **OpenCareerBazaar**, links **About ·
    How it works · FAQ**, and buttons **Sign in** and **Sign up**. There are
    **no** Jobs, Profile, Matches or Admin links.

- [ ] **PUB-02 — Footer and info pages**
  - **Do:** 🖥️ Scroll to the footer. Click each link one at a time: About, How
    it works, FAQ, For employers, Privacy, Terms, Cookies, Contact.
  - **Expect:** Each opens a simple page with a title. None redirects you to
    sign-in.

- [ ] **PUB-03 — "Get started" button**
  - **Do:** 🖥️ On the landing page, click **Get started**.
  - **Expect:** You land on the **Sign up** page (`/auth/sign-up`).

- [ ] **PUB-04 — Reset password page**
  - **Do:** 🖥️ Open <http://localhost:3000/auth/reset-password>
  - **Expect:** A placeholder page: "Email-based password reset is not yet
    available. Please contact support to reset your password."

- [ ] **PUB-05 — Protected pages send you to sign-in**
  - **Do:** 🖥️ Open each of these:
    - <http://localhost:3000/jobs>
    - <http://localhost:3000/profile>
    - <http://localhost:3000/matches>
    - <http://localhost:3000/admin>
  - **Expect:** Each one sends you to the sign-in page. The address bar shows
    `/auth/sign-in?next=/jobs` (or `/profile`, and so on).

- [ ] **PUB-06 — The API refuses anonymous requests**
  - **Do:** 🖥️ Open <http://localhost:3000/api/v1/profiles>
  - **Expect:** `{"detail":"Not authenticated"}`

- [ ] **PUB-07 — Mobile menu**
  - **Do:** 🖥️ Make the browser window very narrow, under about 700 px. Click
    the ☰ (menu) icon at the top right.
  - **Expect:** A side panel opens with About, How it works, FAQ, Sign in and
    Sign up. Widen the window again afterwards.

---

## 4. Accounts and roles

### 4.1 Sign up

- [ ] **AUTH-01 — Password too short**
  - **Do:** 🖥️ Open <http://localhost:3000/auth/sign-up>. Type email
    `alice@example.com` and password `short`.
  - **Expect:** While you type, red text appears: "Password must be at least 12
    characters." The **Sign up** button is greyed out.

- [ ] **AUTH-02 — Invalid email**
  - **Do:** 🖥️ Type the email `alice@`, a 12+ character password, then click
    **Sign up**.
  - **Expect:** The browser itself stops you with a message about the email
    format.

- [ ] **AUTH-03 — Successful sign-up**
  - **Do:** 🖥️ Fill in:
    - Email: `alice@example.com`
    - Password: `AliceTest-2026!`
    - Display Name: `Alice`

    Click **Sign up**.
  - **Expect:**
    - The button briefly shows "Creating account...".
    - You land on **/jobs**.
    - The header now shows **Jobs · Profile · Matches · About · How it works ·
      FAQ** on the left, and **Alice** with **Sign out** on the right.
    - There is **no** Admin link.
    - The Sign in / Sign up buttons are gone **without reloading the page**
      (this was an M31 fix).

- [ ] **AUTH-04 — Empty job list**
  - **Do:** 🖥️ Look at /jobs.
  - **Expect:** The title "Latest jobs across portals", then the empty message
    "No jobs match these filters." with a **Clear all filters** link. There are
    no jobs yet.

- [ ] **AUTH-05 — Duplicate email**
  - **Do:** 🖥️ Click **Sign out**. Go to the sign-up page and register
    `alice@example.com` again.
  - **Expect:** Red box: "An account with this email already exists."

- [ ] **AUTH-06 — 🔍 Upper-case email**
  - **Do:** 🖥️ Sign up with `ALICE@example.com`.
  - **Expect (observe):** Does it say the account already exists, or does it
    create a second account? Write down what happens. If it creates one, sign
    out again.

### 4.2 Sign in and sign out

- [ ] **AUTH-07 — Sign out lands on the home page**
  - **Do:** 🖥️ While signed in, click **Sign out**.
  - **Expect:** The button briefly shows "Signing out...". You land on **/**
    (the landing page), **not** on the sign-in page. The header shows Sign in /
    Sign up again.

- [ ] **AUTH-08 — Wrong password**
  - **Do:** 🖥️ Go to <http://localhost:3000/auth/sign-in>. Enter
    `alice@example.com` with the password `WrongPassword123`.
  - **Expect:** "Invalid email or password."

- [ ] **AUTH-09 — Unknown email gives the same message**
  - **Do:** 🖥️ Sign in with `nobody@example.com` and any password.
  - **Expect:** The same message, "Invalid email or password." It must not say
    that the email does not exist.

- [ ] **AUTH-10 — Too many attempts are blocked**
  - **Do:** 🖥️ Within one minute, sign in **11 times** as `alice@example.com`
    with a wrong password.
  - **Expect:** By the 11th attempt at the latest: "Too many login attempts.
    Please try again later."

- [ ] **AUTH-11 — The block lifts after a minute**
  - **Do:** 🖥️ ⏳ Wait 70 seconds. Sign in with the correct password
    `AliceTest-2026!`.
  - **Expect:** You are signed in and land on /jobs.

- [ ] **AUTH-12 — Return to the page you asked for**
  - **Do:** 🖥️
    1. Sign out.
    2. Open <http://localhost:3000/matches>. You are sent to sign-in.
    3. Sign in as Alice.
  - **Expect:** After signing in you land on **/matches**, not /jobs.

- [ ] **AUTH-13 — No redirect to other websites**
  - **Do:** 🖥️ Sign out. Open
    <http://localhost:3000/auth/sign-in?next=//example.org> and sign in.
    Then sign out again, open
    <http://localhost:3000/auth/sign-in?next=https://example.org>, and sign
    in.
  - **Expect:** Both times you land on **/jobs** on localhost, never on
    example.org.

- [ ] **AUTH-14 — Back button after sign-out**
  - **Do:** 🖥️ Sign out, then press the browser **Back** button and reload.
  - **Expect:** You do not see the protected page. You end on the sign-in page.

- [ ] **AUTH-15 — Session cookie settings (optional)**
  - **Do:** 🖥️ Sign in as Alice.
    1. Press **F12** to open developer tools.
    2. Go to **Application** (Chrome) or **Storage** (Firefox) → **Cookies** →
       `http://localhost:3000`.
  - **Expect:** A cookie named `ocb_session` with:
    - **HttpOnly** ✓
    - **SameSite** `Lax`
    - expiry about **14 days** from now
    - **Secure** not set (normal for local development)

- [ ] **AUTH-16 — Who am I**
  - **Do:** 🖥️ While signed in, open <http://localhost:3000/api/v1/auth/me>
  - **Expect:** JSON with your `id`, `email`, `display_name` ("Alice") and
    `role` ("user"). Nothing else, and **no** password.

### 4.3 Admin and user management (terminal)

- [ ] **ADM-01 — Create the admin account**
  - **Do:** 🖥️ In the **private** window, sign up as `admin@example.com` /
    `AdminTest-2026!` (display name `Admin`).
  - **Expect:** Signed in, with no Admin link yet.

- [ ] **ADM-02 — A normal user cannot see the dashboard**
  - **Do:** 🖥️ In the private window (admin, still a normal user), open
    <http://localhost:3000/admin>
  - **Expect:** "Access denied. You need an administrator account to view this
    page." No dashboard data is shown.

- [ ] **ADM-03 — The admin API refuses a normal user**
  - **Do:** 🖥️ Open <http://localhost:3000/api/v1/admin/portals>
  - **Expect:** `{"detail":"Admin access required"}`

- [ ] **ADM-04 — List users**
  - **Do:** ⌨️ `make user-list`
  - **Expect:** A table with Alice and Admin (plus the upper-case Alice if
    AUTH-06 created one). Both have role `user`.

- [ ] **ADM-05 — Promote to admin**
  - **Do:** ⌨️ `make user-promote EMAIL=admin@example.com`
  - **Expect:** `User admin@example.com promoted to admin.`

- [ ] **ADM-06 — Promoting twice**
  - **Do:** ⌨️ Run the same command again.
  - **Expect:** `User admin@example.com is already an admin.`

- [ ] **ADM-07 — Admin link appears**
  - **Do:** 🖥️ In the private window, **reload** the page.
  - **Expect:** The header now has an **Admin** link. Click it: the **Pipeline
    dashboard** loads, with no red error box. The charts may be empty.

- [ ] **ADM-08 — Unknown user**
  - **Do:** ⌨️ `make user-promote EMAIL=nobody@example.com`
  - **Expect:** `Error: User with email 'nobody@example.com' not found.`

- [ ] **ADM-09 — Demote and promote back**
  - **Do:** ⌨️ `make user-demote EMAIL=admin@example.com`. 🖥️ Reload the
    private window. ⌨️ Then `make user-promote EMAIL=admin@example.com` again.
  - **Expect:**
    - The demote prints `User admin@example.com demoted to regular user.`
    - After the reload, the Admin link is gone.
    - After promoting again and reloading, it is back.

- [ ] **ADM-10 — Password reset from the terminal**
  - **Do:**
    1. ⌨️ `make user-reset-password EMAIL=alice@example.com`
    2. Copy the printed temporary password.
    3. 🖥️ In the **normal** window (Alice is still signed in there), reload
       <http://localhost:3000/profile>.
    4. Try to sign in with the **old** password.
    5. Sign in with the **temporary** password.
  - **Expect:**
    - The terminal prints `Temporary password for alice@example.com: …`,
      "(This password is displayed once; store it safely.)" and
      `Signed out of N existing session(s).`
    - After the reload, Alice is signed out and sees the sign-in page.
    - The old password is refused.
    - The temporary password works.

- [ ] **ADM-11 — Change the password in the app**
  - **Do:** 🖥️ As Alice, click your name in the header to open **Your
    account**. First enter a wrong current password. Then enter the temporary
    password, and `AliceTest-2026!` as the new one.
  - **Expect:**
    - The wrong current password is refused with a red message.
    - The second try shows "Password changed." and Alice stays signed in here.
      Any other browser where she is signed in is signed out.
  - **Afterwards:** Alice has her first password again.

---

## 5. Collecting jobs (the pipeline)

The two portals enabled in PREP-09 are collected in two different ways:

- **Path A — step by step by hand.** Each stage runs on command and prints a
  summary.
- **Path B — fully automatic.** The real system: background workers pass the
  work from stage to stage.

Keep the **admin dashboard** open in the private window
(<http://localhost:3000/admin>). It refreshes itself every 10 seconds.

### 5.1 Path A — step by step (portal `workingnomads`)

- [ ] **PIPE-01 — Collect**
  - **Do:** ⌨️ `make ingest-demo-portal portal=workingnomads`
  - **Expect:** ⏳ 1–10 minutes. It ends without an error and prints a summary
    that includes scraped counts.
  - **Then check:** ⌨️ `ocbsql "select status, count(*) from scrape_jobs group by status;"`
    shows mostly `completed`.

- [ ] **PIPE-02 — Clean up (normalize)**
  - **Do:** ⌨️ `make normalize-demo-portal portal=workingnomads`
  - **Expect:** It ends without an error.
  - **Then check:** ⌨️ `ocbsql "select status, count(*) from normalizer_jobs group by status;"`
    is mostly `completed`. A few `failed` rows are possible; note how many.

- [ ] **PIPE-03 — Merge duplicates**
  - **Do:** ⌨️ `make dedup-demo-portal portal=workingnomads`
  - **Expect:** It ends without an error.
  - **Then check:** ⌨️ `ocbsql "select count(*) from job_clusters;"` is
    greater than 0.

- [ ] **PIPE-04 — Fill gaps with AI (enhance)**
  - **Do:** ⌨️ `make enhance-demo`
  - **Expect:** ⏳ This makes one AI call per job and can take 5–30 minutes. It
    ends without an error.
  - **Then check:** ⌨️ `ocbsql "select status, count(*) from enhancer_jobs group by status;"`
    is mostly `completed` or `skipped`.
  - **If it seems stuck:** Rows that stay `queued`/`failed` are retried
    automatically. See TROUBLE-02.

- [ ] **PIPE-05 — Stage summary files**
  - **Do:** ⌨️ `ls data/processed/*/`
  - **Expect:** `_summary.json` files in the stage folders.

- [ ] **PIPE-06 — Raw files stored**
  - **Do:** 🖥️ In MinIO (<http://localhost:9001>), open **Buckets**.
  - **Expect:** Buckets such as `opencareerbazaar-raw` (and possibly
    `opencareerbazaar-spool`) now exist and contain files.

> **Note:** While you work through Path A, the background worker may process
> some rows itself (the "safety net" picks up anything waiting longer than 5
> minutes). That is fine. The end result must be the same.

### 5.2 Path B — fully automatic (portal `jobicy`)

- [ ] **PIPE-07 — Start one automatic collection**
  - **Do:** ⌨️

    ```bash
    dc exec api python -c "from app.workers.ingestion_tasks import run_portal_incremental_discovery as t; print(t.delay('jobicy').id)"
    ```

  - **Expect:** It prints one long ID (a task number) and returns immediately.

- [ ] **PIPE-08 — Watch it flow through the dashboard**
  - **Do:** 🖥️ Watch the admin dashboard for 10–40 minutes. The portal gives at most
    100 jobs, with up to one AI call each. Do not reload; it refreshes itself.
  - **Expect:**
    - **Discovery · runs** shows a new run.
    - **Scraping** counts move from queued to completed.
    - Then **Normalization**, **Deduplication** and **Enhancement** fill up.
    - Eventually almost everything for this portal is completed (or skipped).
      The free AI provider can refuse requests when there are many (error 429);
      see TROUBLE-02 for `failed` enhancement rows.

- [ ] **PIPE-09 — Portal and run drill-down**
  - **Do:** 🖥️ Use the **Portal filter** dropdown and choose
    `jobicy`, then the **Run filter** dropdown and choose its run.
  - **Expect:**
    - The donuts now only count that portal or run.
    - The **Runs** table lists runs with Started, Mode, Status, Pages,
      Discovered, Enqueued, Failed and Error.
    - The **Pages** panel shows a bar chart, "New listings per page". Hovering
      a bar shows the page URL.
    - Choosing "All portals" resets the view.

- [ ] **PIPE-10 — Per-portal log files**
  - **Do:** ⌨️ `ls logs/ingestion/` and then `ls logs/`
  - **Expect:**
    - `logs/ingestion/` has one folder per portal (`workingnomads`,
      `jobicy`).
    - `logs/` has folders `api`, `ingestion`, `normalization`,
      `deduplication`, `enhancement`.
    - Show the newest log lines with
      ⌨️ `tail -n 20 "logs/ingestion/jobicy/$(ls -t logs/ingestion/jobicy | head -1)"`.
      Each line is plain text (not JSON) with a timestamp and a level such as
      `INFO`.

### 5.3 Pipeline results

- [ ] **PIPE-11 — Duplicates were merged**
  - **Do:** ⌨️ `ocbsql "select member_count, count(*) from job_clusters group by member_count order by member_count;"`
  - **Expect:** Most clusters have `member_count` 1. If both portals listed the
    same job, some clusters have 2 or more. 🔍 If none do, that is not
    necessarily a bug; just note it.

- [ ] **PIPE-12 — 🔍 Automatic schedule (optional, long)**
  - **Do:** ⏳ About 60 minutes after FRESH-04, run
    ⌨️ `dc logs --tail=200 scheduler | grep dispatch-due`
  - **Expect:**
    - Lines showing that `ingestion-dispatch-due-full-scans` and
      `ingestion-dispatch-due-incremental-scans` were sent.
    - The first full scan of each enabled portal starts without you doing
      anything, and new runs appear on the dashboard.
    - Later, incremental scans run every hour and full scans once a day (not
      tested here). A portal gets incremental scans only after its first full
      scan has finished.

---

## 6. Browsing jobs (/jobs)

Use the **normal** window, signed in as Alice.

- [ ] **JOBS-01 — Job list**
  - **Do:** 🖥️ Open <http://localhost:3000/jobs>
  - **Expect:**
    - A list of jobs, newest first.
    - Each row shows the title, small portal logos (or letter badges), badges
      such as "Remote", a salary when known, "N source(s)", and when it was
      posted (for example "3 days ago").
    - Pagination at the bottom when there are more than 20 jobs.

- [ ] **JOBS-02 — Quick filters**
  - **Do:** 🖥️ In the filter bar, open **Remote** and tick "Remote".
  - **Expect:**
    - The button reads "Remote (1)".
    - A removable chip appears next to the result count.
    - The list and the count update.
    - The address bar now contains the filter.

- [ ] **JOBS-03 — Combine filters, then remove one**
  - **Do:** 🖥️ Also pick an **Employment** type and a **Seniority**. Then
    click the ✕ on one chip.
  - **Expect:** Only that filter is removed and the list updates.

- [ ] **JOBS-04 — Clear all**
  - **Do:** 🖥️ Click **Clear all**.
  - **Expect:** All chips are gone and the full list is back.

- [ ] **JOBS-05 — Country filter**
  - **Do:** 🖥️ Open **Country**, pick a country that appears in the jobs.
  - **Expect:** The list narrows to that country.

- [ ] **JOBS-06 — Sorting**
  - **Do:** 🖥️ Switch the sort between **Newest**, **Most sources** and
    **Highest salary**.
  - **Expect:** The order changes each time. With "Most sources", multi-source
    jobs come first.

- [ ] **JOBS-07 — More filters panel**
  - **Do:** 🖥️ Click **More filters**.
  - **Expect:** A side panel with the sections **Job basics**, **Location &
    work mode**, **Compensation**, **Education (minimum)**, **Skills — must
    have**, **Skills — must not have**, **Languages**, and an **Apply** button.

- [ ] **JOBS-08 — Salary check**
  - **Do:** 🖥️ In Compensation, choose currency EUR and period yearly. Set Min
    `90000` and Max `50000`.
  - **Expect:** Red text: "Minimum salary must be less than or equal to
    maximum." **Apply** is greyed out.

- [ ] **JOBS-09 — Skill conflict check**
  - **Do:** 🖥️ Fix the salary. Add `python` to **must have** and to **must not
    have** (type it, press Enter).
  - **Expect:** Red text: "A skill can't be in both must-have and
    must-not-have: python". **Apply** is greyed out.

- [ ] **JOBS-10 — Apply**
  - **Do:** 🖥️ Remove `python` from "must not have". Click **Apply**.
  - **Expect:**
    - The panel closes.
    - The list shows only jobs requiring python.
    - The **More filters** button shows a number badge.

- [ ] **JOBS-11 — Include-unknown boxes**
  - **Do:** 🖥️ Reopen **More filters**. Next to Skills, tick "Include jobs with
    no skills". Apply.
  - **Expect:** The result count goes **up**: jobs with no skills listed are
    now included.

- [ ] **JOBS-12 — Salary needs both currency and period**
  - **Do:** 🖥️ Set only a salary Min (no currency or period). Apply.
  - **Expect:** No salary chip appears. A salary filter without both currency
    and period is dropped on purpose.

- [ ] **JOBS-13 — Language filter**
  - **Do:** 🖥️ In **Languages**, add English at level B2. Apply. Then tick
    "Include jobs with no language requirement" and Apply again.
  - **Expect:** The first Apply narrows the list to jobs requiring English.
    The second one widens it again.

- [ ] **JOBS-14 — Shareable address**
  - **Do:** 🖥️ Copy the address bar. Open a **new tab** and paste it.
  - **Expect:** The same filters and the same results.

- [ ] **JOBS-15 — No results**
  - **Do:** 🖥️ Add a nonsense must-have skill such as `zzzz`. Apply.
  - **Expect:** "No jobs match these filters." with **Clear all filters**.
    Click it to reset.

- [ ] **JOBS-16 — Pagination**
  - **Do:** 🖥️ Go to page 2, then the last page, then back to 1.
  - **Expect:** Different jobs on each page. The page number is in the address
    bar.

- [ ] **JOBS-17 — Job detail panel**
  - **Do:** 🖥️ Click a job title.
  - **Expect:**
    - A full-screen panel opens over the list, and the address changes to
      `/jobs/<id>`.
    - It shows the sections **Sources**, **About this role**, **Compensation**,
      **Location**, **Requirements**, **Skills** and **Languages** (empty
      sections may be hidden).
    - The description is formatted text, with no raw HTML tags.

- [ ] **JOBS-18 — Apply links**
  - **Do:** 🖥️ In **Sources**, click a portal link.
  - **Expect:** The original job ad opens on the portal's website.

- [ ] **JOBS-19 — Closing the panel**
  - **Do:** 🖥️ Press **Esc** (or the close button).
  - **Expect:** You are back on the list with the same filters and page.

- [ ] **JOBS-20 — Job detail as a full page**
  - **Do:** 🖥️ Right-click a job title → **Open in new tab**.
  - **Expect:** The same detail, as a normal full page instead of a panel.

- [ ] **JOBS-21 — Unknown job**
  - **Do:** 🖥️ Open <http://localhost:3000/jobs/00000000-0000-0000-0000-000000000000>
  - **Expect:** A "not found" message, not a crash or a blank page.

- [ ] **JOBS-22 — Mobile layout**
  - **Do:** 🖥️ Make the window narrow (phone width).
  - **Expect:**
    - The filter bar collapses into a single **Filters** button (with a
      number when filters are active) plus the sort.
    - **Filters** opens from the **bottom** of the screen.

- [ ] **JOBS-23 — Search and portal filters**
  - **Do:** 🖥️ Above the filters, type a word from a job title into **Search
    title and description** and press Enter. Then also choose a portal under
    **Portal**. Reload the page.
  - **Expect:**
    - Only jobs with that word in the title or description are listed. With
      two words, both must occur.
    - The portal filter narrows the list further.
    - Both show as chips, and both are kept after the reload.

---

## 7. Resume upload and profile (/profile)

Normal window, signed in as **Alice**.

- [ ] **PROF-01 — Empty profile page**
  - **Do:** 🖥️ Click **Profile** in the header.
  - **Expect:**
    - The title "Your profile".
    - An **Upload your resume** card: "PDF or DOCX, up to 10 MB. We extract a
      structured profile…", with a **Choose file** button.
    - No profile below it yet.

- [ ] **PROF-02 — Privacy notice when uploading**
  - **Do:** 🖥️ Read the upload card text.
  - **Expect:** The card says that the **full** text of the resume, including
    your name and contact details, is sent to external LLM providers.

- [ ] **PROF-03 — First upload**
  - **Do:** 🖥️ Click **Choose file** and select `~/ocb-test-files/good-resume.pdf`.
  - **Expect:**
    - The button shows "Uploading…".
    - A profile named **good-resume** appears.
    - The status reads: "Extracting your profile from the resume… this page
      updates automatically."

- [ ] **PROF-04 — Extraction finishes**
  - **Do:** 🖥️ ⏳ Wait 10 s to 3 min. Do **not** reload.
  - **Expect:**
    - The status changes by itself to "Your profile is ready. Review the data
      below and correct anything that is off."
    - The buttons **Finalize profile**, **Duplicate** and **Delete profile**
      appear.
    - The form shows **Contact**, **Summary**, **Work experience**,
      **Education**, **Languages**, **Certifications** and **Skills
      (comma-separated)**.

- [ ] **PROF-05 — Extraction is accurate and invents nothing**
  - **Do:** 🖥️ Compare every field with the resume text in PREP-06.
  - **Expect:**
    - Three jobs: Zephyrine Analytics, Quillmark Systems, Brightwater Labs,
      with titles and dates `YYYY-MM`. The current job has an empty end date.
    - Two degrees.
    - The skills from the resume.
    - **Nothing that is not in the resume** (no invented employers, degrees,
      certificates or skills). Anything invented is a serious finding.

- [ ] **PROF-06 — All fields can be edited**
  - **Do:** 🖥️ Change the phone, location and links under **Contact**, the
    level of a language, and a certification. Save, then reload.
  - **Expect:** All of them can be seen and edited, and the changes are kept.

- [ ] **PROF-07 — Edit and save**
  - **Do:** 🖥️
    1. Change the Summary (add the word "EDITED").
    2. Add `Terraform` to Skills.
    3. Click **Add experience** and fill in a fake job.
    4. Click **Remove** on the Brightwater Labs job.
    5. Click **Save profile**.
  - **Expect:** "Saving…", then back to normal with no error.

- [ ] **PROF-08 — Edits are kept**
  - **Do:** 🖥️ Reload the page.
  - **Expect:** All four edits are still there.

- [ ] **PROF-09 — Bad dates are refused**
  - **Do:** 🖥️ Enter `2020-13` or `last year` as an experience start date and
    save. Then correct it to a valid `YYYY-MM` and save.
  - **Expect:** The browser marks the field with "Use YYYY-MM or YYYY, for
    example 2020-03", and nothing is saved until the date is valid.

### 7.1 Upload checks (rejected files)

The file picker only shows PDF/DOCX by default. To pick other files, change the
type dropdown in the picker window to **All files**.

Alice's profile already holds data. From PROF-12 on, a dialog therefore asks
**Replace the data in "good-resume"?** first. Click **Replace data** each time;
a file that is refused does not change the profile.

- [ ] **PROF-10 — Wrong file type**
  - **Do:** 🖥️ Upload `photo.png`.
  - **Expect:** "Only PDF and DOCX files are supported." Nothing is sent to the
    server.

- [ ] **PROF-11 — File too big**
  - **Do:** 🖥️ Upload `big.pdf`.
  - **Expect:** "File is larger than 10 MB."

- [ ] **PROF-12 — Fake PDF**
  - **Do:** 🖥️ Upload `fake.pdf`.
  - **Expect:** "Upload failed — check the file type and size, then try again."
    The profile is unchanged.

- [ ] **PROF-13 — Empty file**
  - **Do:** 🖥️ Upload `empty.pdf`.
  - **Expect:** The same message as PROF-12.

- [ ] **PROF-14 — Password-protected PDF**
  - **Do:** 🖥️ Upload `locked.pdf`.
  - **Expect:** "That PDF is password-protected. Remove the password and upload
    it again." The status stays "Your profile is ready…" and the data is
    unchanged.

- [ ] **PROF-15 — Image-only PDF**
  - **Do:** 🖥️ Upload `scanned.pdf`.
  - **Expect:** "No readable text was found in that file — it may be a scanned
    image. Upload a text-based PDF or DOCX."

- [ ] **PROF-16 — Damaged PDF**
  - **Do:** 🖥️ Upload `corrupt.pdf`.
  - **Expect:** A red message that the file could not be read. Ideally: "That
    file looks corrupted…"; a general "could not be parsed" message is also
    acceptable. Record which one you get.

### 7.2 Re-extracting

- [ ] **PROF-17 — Upload the DOCX version**
  - **Do:** 🖥️
    1. Upload `good-resume.docx` and click **Cancel** in the dialog.
    2. Upload it again and click **Replace data**.
  - **Expect:**
    - The dialog warns that everything in the profile is replaced, including
      your own edits.
    - After **Cancel**, nothing changes.
    - After **Replace data**, the same profile goes to "Extracting…", then "Your
      profile is ready…". The data comes from the DOCX, and your edits from
      PROF-07 are gone.

- [ ] **PROF-18 — Resume stored**
  - **Do:** 🖥️ In MinIO, open the bucket `opencareerbazaar-documents`.
  - **Expect:** A folder `resumes/<user id>/` with the files that could be read.
    `locked.pdf`, `scanned.pdf` and `corrupt.pdf` were not stored.

- [ ] **PROF-19 — Delete dialog**
  - **Do:** 🖥️ Click **Delete profile**, read the dialog and click **Cancel**.
    (SEC-09 really deletes one.)
  - **Expect:** The dialog says that the profile, its matches and its resume are
    removed from your account, and that this cannot be undone. After **Cancel**
    nothing has changed.
  - **Known limits:** An account cannot be deleted. Deleted resumes are hidden,
    but their text and file stay in storage.

---

## 8. Finalize, duplicate and the "locked" rules

- [ ] **FIN-01 — Finalize dialog**
  - **Do:** 🖥️ Click **Finalize profile**.
  - **Expect:** A dialog titled **Finalize "good-resume"?** with two
    paragraphs:
    1. The profile becomes immutable and you can duplicate it to keep
       iterating.
    2. Matching sends a **redacted** copy (name, email, phone and links
       removed) to external LLM providers.

    Buttons: **Cancel** and **Finalize profile**.

- [ ] **FIN-02 — Cancel**
  - **Do:** 🖥️ Click **Cancel**.
  - **Expect:** Nothing changes. The profile is still editable.

- [ ] **FIN-03 — Finalize**
  - **Do:** 🖥️ Open the dialog again and click **Finalize profile**.
  - **Expect:**
    - A **Finalized** badge next to the name.
    - The status reads: "This profile is finalized and read-only. Duplicate it
      to keep iterating."
    - All form fields are greyed out and **Save profile** is gone.
    - **Finalize profile** is gone; **Duplicate** is still there.
    - A new **Match filter** section appears at the bottom.

- [ ] **FIN-04 — The server also refuses changes (optional, uses the API page)**
  - **Do:**
    1. 🖥️ In the same browser, open <http://localhost:3000/api/v1/profiles>
       and copy the `"id"` of good-resume.
    2. Open <http://localhost:8088/docs>. (You stay signed in there because it
       is the same `localhost`.)
    3. Open **PATCH /api/v1/profiles/{profile_id}** → **Try it out** → paste
       the id. Replace the body with:

       ```json
       {"data": {"contact": null, "summary": "hack", "work_experience": [], "education": [], "certifications": [], "languages": [], "skills": []}}
       ```

       Click **Execute**.
    4. Do the same with **POST /api/v1/profiles/{profile_id}/extract** and
       **POST /api/v1/profiles/{profile_id}/finalize**.
  - **Expect:**
    - The PATCH answers `409` "Profile is finalized and immutable".
    - The extract answers `409` "Profile is finalized and immutable".
    - The finalize answers `409` "Only a ready profile can be finalized".
    - If you get `401`, the docs page is not sending your session. Skip this
      step and note it.

- [ ] **FIN-05 — Duplicate**
  - **Do:** 🖥️ Click **Duplicate**.
  - **Expect:**
    - The button shows "Duplicating…".
    - The page switches to a new profile, **good-resume (copy)**, with no
      Finalized badge and the status "Your profile is ready…". It is editable
      and has the same data.

- [ ] **FIN-06 — Finalize the copy**
  - **Do:** 🖥️ On the copy, change the Summary, click **Save profile**, then
    **Finalize profile** → confirm. **Do not reload the page.**
  - **Expect:** The copy is now finalized as well.

- [ ] **FIN-07 — Uploading a resume into a finalized profile**
  - **Do:** 🖥️ Still on the finalized **copy**, without reloading, upload
    `good-resume.pdf`.
  - **Expect:** "This profile is finalized and can no longer change. Duplicate
    it, then upload to the copy." The badge **Finalized** and all data stay.

- [ ] **FIN-08 — Switching between profiles**
  - **Do:** 🖥️ Reload the page. Use the **Profile** dropdown at the top to
    switch to **good-resume (copy)** and back.
  - **Expect:** After the reload the oldest profile (good-resume) is shown. The
    dropdown lists both profiles and switches between them.

---

## 9. Match filter and scoring

On /profile, the original **good-resume** is shown (finalized).

- [ ] **MF-01 — No filter means no scoring**
  - **Do:** 🖥️ Read the **Match filter** section. Then open **Matches** in the
    header.
  - **Expect:**
    - The filter section says: "Only jobs matching this filter are scored
      against this profile. No jobs are scored until you save a filter. Save it
      empty to consider all jobs."
    - /matches shows "0 scored in total · 0 pending" and no matches.

- [ ] **MF-02 — Buttons before the first save**
  - **Do:** 🖥️ Back on /profile, look at the buttons under the filter.
  - **Expect:** **Save filter** can be clicked, because an empty filter can be
    saved too. **Clear filter** is greyed out.

- [ ] **MF-03 — Same checks as the jobs filter**
  - **Do:** 🖥️ Repeat the salary and skill-conflict checks (JOBS-08,
    JOBS-09) inside the match filter.
  - **Expect:** The same red messages, and **Save filter** is greyed out.

- [ ] **MF-04 — Save a filter**
  - **Do:** 🖥️ Clear the invalid values. Set **Remote policy = Remote**
    (under Location & work mode). Click **Save filter**.
  - **Expect:** "Saving…", then no error. **Save filter** is greyed out again.

- [ ] **MF-05 — Filter is kept**
  - **Do:** 🖥️ Reload /profile.
  - **Expect:** The match filter still shows Remote selected.

- [ ] **MF-06 — Scoring starts**
  - **Do:** 🖥️ Open **Matches**.
  - **Expect:**
    - A **Profile** dropdown with **good-resume** and **good-resume (copy)**.
      Only finalized profiles are listed. Choose good-resume.
    - A line "0 scored in total · N pending", where N is at most 80 with the
      test settings. It shows the new number at once, also if you had looked at
      /matches just before saving.
    - The privacy note: "Scores are computed by sending a redacted version of
      your profile — name, email, phone number, and links removed — to
      external LLM providers via the free-LLM pool."

- [ ] **MF-07 — Scores arrive**
  - **Do:** 🖥️ ⏳ Stay on /matches and do **not** reload.
  - **Expect:**
    - "scored in total" goes up, "pending" goes down, and new matches appear by
      themselves every few seconds.
    - After 5–30 minutes all are scored. "· K failed" appears only if some
      failed; note K.
  - **In the meantime:** ⌨️ `ocbsql "select status, count(*) from match_scoring_jobs group by status;"`

---

## 10. Matches page and feedback (/matches)

- [ ] **MATCH-01 — List layout**
  - **Do:** 🖥️ Reload /matches once scores exist.
  - **Expect:**
    - Each match shows the normal job row, and under it a **score** with 2
      decimals, a **source** badge (**LLM** for now), a **Breakdown** button,
      and three buttons 👍 👎 ✕.
    - Highest scores come first.
    - If some scores are under 0.60, a divider "BELOW THRESHOLD (0.60)"
      separates them.

- [ ] **MATCH-02 — Breakdown**
  - **Do:** 🖥️ Click **Breakdown** on 3 different matches.
  - **Expect:**
    - Six labelled bars: Skills, Experience, Languages, Location / remote,
      Education, Salary fit. Each has a value 0.00–1.00, or "n/a" when the job
      does not mention it.
    - A short explanation text below the bars.
    - Clicking again hides it.

- [ ] **MATCH-03 — Explanations are honest and private**
  - **Do:** 🖥️ Read those 3 explanations.
  - **Expect:**
    - They talk about real facts from the resume (Python, FastAPI, 7 years…)
      and the job.
    - They **never** contain "Jordan", "jordan.example@example.com", the
      phone number or the LinkedIn link.
    - They invent nothing.

- [ ] **MATCH-04 — Scores make sense**
  - **Do:** 🖥️ Open (click) the top-scored and the lowest-scored job.
  - **Expect:** The top job really fits a Python/backend engineer better than
    the lowest. 🔍 Note any score that looks clearly wrong.

- [ ] **MATCH-05 — Change the dividing line**
  - **Do:** 🖥️ Note the profile id in the address (`?profile=…`). Add
    `&threshold=0.8` to the address and press Enter. Then try
    `&threshold=abc` and `&threshold=1.5`.
  - **Expect:**
    - With 0.8, the divider moves and reads "(0.80)".
    - With `abc` and `1.5`, the value is ignored and it goes back to 0.60.

- [ ] **MATCH-06 — Open a job from the matches**
  - **Do:** 🖥️ Click a match title.
  - **Expect:** The job detail panel opens, as on /jobs. **Esc** brings you
    back.

- [ ] **MATCH-07 — 👍 Good match**
  - **Do:** 🖥️ On a mid-scored match (around 0.5), click 👍.
  - **Expect:**
    - The 👍 is highlighted.
    - The score becomes **1.00** and the badge becomes **Feedback**.
    - After a reload it is unchanged.

- [ ] **MATCH-08 — Remove the 👍**
  - **Do:** 🖥️ Click the highlighted 👍 again.
  - **Expect:** The score goes back to the **original** value and the badge
    back to **LLM**.

- [ ] **MATCH-09 — 👎 Poor match**
  - **Do:** 🖥️ On another match, click 👎. Reload. Then click 👎 again.
  - **Expect:**
    - The score becomes **0.00** with the badge **Feedback**, and it is still
      so after the reload.
    - Clicking 👎 again restores the original score.

- [ ] **MATCH-10 — Switch 👍 to 👎**
  - **Do:** 🖥️ Click 👍 on a match, then 👎 on the same match.
  - **Expect:** Only 👎 is highlighted and the score is 0.00.

- [ ] **MATCH-11 — Dismiss**
  - **Do:** 🖥️ Click ✕ on a match. Reload.
  - **Expect:** The match disappears and stays gone after the reload.

- [ ] **MATCH-12 — Undoing a dismiss**
  - **Do:** 🖥️ Tick **Show dismissed matches**, find the job from MATCH-11 and
    click **Restore**. Then untick the box.
  - **Expect:** With the box ticked, the dismissed job is listed with a single
    button **Restore**. After restoring, it is back in the normal list with its
    original score.

- [ ] **MATCH-13 — Counts**
  - **Do:** 🖥️ Open `http://localhost:3000/api/v1/profiles/<profile id>/matches/stats`
  - **Expect:** JSON with `scored`, `pending` and `failed`, plus a breakdown
    by source (`llm` / `model` / `feedback`) that matches what you did.

- [ ] **MATCH-14 — Narrowing the filter hides, but keeps, scores**
  - **Do:**
    1. 🖥️ On /profile, add **Seniority = Senior** to the match filter and
       save.
    2. Open /matches and note the line "N matches listed".
    3. Remove Senior again and save.
    4. Open /matches again.
  - **Expect:**
    - After step 1, "N matches listed" is lower than "scored in total", and the
      page says that jobs outside the filter are not shown. The scores stay
      identical.
    - After removing Senior, the earlier matches come back with their **old**
      scores.
    - 🔍 Note whether "pending" went up for jobs that were never scored
      before.

- [ ] **MATCH-15 — 🔍 Clear the filter**
  - **Do:** 🖥️ On /profile, click **Clear filter**, then look at /matches.
  - **Expect (observe):** Record what /matches shows now. Then **save the
    Remote filter again** before moving on.

- [ ] **MATCH-16 — More than 100 matches**
  - **Do:** 🖥️ If a profile has more than 100 matches, scroll to the bottom of
    /matches and open page 2. (With the test settings there may be too few; skip
    it then.)
  - **Expect:** 100 matches per page. Page 2 shows the next ones, and the page
    number is in the address.

---

## 11. The learning loop (model training)

Uses the test settings from PREP-10: the first model trains after **40**
scores, and the maintenance job runs every **5 minutes**.

- [ ] **LOOP-01 — Matching health page**
  - **Do:** 🖥️ In the **private** window (admin), open **Admin** → **Matching
    health** (link at the top right).
  - **Expect:**
    - A table with one row per finalized profile.
    - Columns: Profile, Labels (llm / model / fb), Outbox (q / prog / fail),
      Active model, Holdout MAE / R², Model labels, Last training, Pending
      drift, Last trickle.
    - The page refreshes by itself.

- [ ] **LOOP-02 — First training**
  - **Do:** 🖥️ ⏳ Once good-resume has 40 or more scores, wait 2–5 minutes
    and watch **Active model** and **Last training**. ⌨️ Also run:

    ```bash
    ocbsql "select status, label_count, holdout_mae, holdout_r2, mlflow_run_id is not null as has_run, trained_at from match_models order by created_at;"
    ```

  - **Expect:**
    - A row with status `active`, `trained_at` set and `has_run` = `t`.
    - The health page shows the active model with its MAE / R² values, and the
      result under **Last training**.
    - In MinIO, the bucket `opencareerbazaar-models` was created automatically.
  - **If the status is `rejected`:** with a run, the model was below the minimum
    quality; check that `MATCHING_MIN_HOLDOUT_R2=-100` from PREP-10 is in `.env`
    and that the worker was started after that. Without a run, the training
    failed; look with ⌨️ `grep -rh "training failed" logs/matching/ | tail -3`.
    With normal settings, `rejected` is a correct result for a weak model: the
    AI keeps scoring, and training is tried again after 25 new or changed
    scores.

- [ ] **LOOP-03 — The model is recorded in MLflow**
  - **Do:** 🖥️ Open <http://localhost:5000> → experiment **match_models**.
  - **Expect:**
    - One run, with parameters (for example the extractor name) and metrics
      (MAE, R²).
    - The run has a saved model file under **Artifacts**.
    - In MinIO, the bucket `opencareerbazaar-models` contains a `mlflow/…` folder.

- [ ] **LOOP-04 — The model takes over scoring**
  - **Do:**
    1. 🖥️ To get new jobs scored, widen the match filter: on /profile, clear
       Remote, tick **Hybrid** instead, and **Save filter**.
    2. ⏳ Open /matches and wait a few minutes.
  - **Expect:**
    - Newly scored matches have the badge **Model** (not LLM).
    - Old LLM scores stay **LLM**.
    - Feedback scores stay **Feedback**.
    - 🔍 Open **Breakdown** on a Model match. Per the docs, its six values are
      computed differently and there may be no explanation text. Record how
      it looks.

- [ ] **LOOP-05 — Disagreeing with the model triggers a retrain**
  - **Do:** 🖥️ On at least **6 matches with the badge Model**:
    - click 👍 on ones scored **below 0.80**;
    - click 👎 on ones scored **above 0.20**.

    Then watch **Pending drift** on the Matching health page.
  - **Expect:**
    - **Pending drift** rises to 6 or more.
    - ⏳ Within about 5 minutes, a retrain happens: MLflow shows a **second
      run**.
    - The `match_models` query from LOOP-02 shows either a new `active` row
      (the old one `retired`), or a new `rejected` row with a run. "Rejected"
      means the new model was not better and the old one was kept; both are
      correct.
    - 🔍 Record which happened and what Pending drift shows afterwards.

- [ ] **LOOP-06 — The daily AI re-check ("trickle")**
  - **Do:** ⌨️ Before and about 10 minutes after LOOP-05, run:

    ```bash
    ocbsql "select source, count(*) from match_scores group by source;"
    ```

  - **Expect:**
    - The **Last trickle** column on the health page gets a time.
    - Up to 10 matches move from `model` to `llm`: the AI re-checks the
      model's least certain scores.

- [ ] **LOOP-07 — Your feedback is never overwritten**
  - **Do:** 🖥️ Find the matches you rated in LOOP-05 and MATCH-07/09.
  - **Expect:** They still show **Feedback** with 1.00 or 0.00, even after the
    retrain and the trickle.

- [ ] **LOOP-08 — New jobs are scored automatically**
  - **Do:**
    1. ⌨️ Run PIPE-07 again (a new automatic collection for jobicy).
    2. ⏳ Wait until enhancement has finished on the dashboard, plus a few
       minutes.
    3. 🖥️ Reload /matches.
  - **Expect:** Newly collected jobs that match the filter appear with the
    badge **Model**, without you saving the filter again. If no new jobs were
    posted on the portal since PIPE-07, nothing new appears; note it.

---

## 12. Second user, privacy and security

Use the **private** window. Sign out as admin and sign up as **Bob**
(`bob@example.com`).

- [ ] **SEC-01 — Bob starts empty**
  - **Do:** 🖥️ Open /profile, then /matches.
  - **Expect:**
    - /profile shows no profile.
    - /matches shows "Matches are computed for finalized profiles. Finalize a
      profile to get started." with a link to /profile.

- [ ] **SEC-02 — First upload fails, then fill in by hand**
  - **Do:** 🖥️
    1. As Bob, upload `scanned.pdf` as the **first** file.
    2. Fill in Name, Summary and a few skills by hand, then click **Save
       profile**.
  - **Expect:**
    - After the upload: the "No readable text…" message, a profile named
      **scanned**, and the status "No extracted data yet — upload a resume to
      get started."
    - After saving: the "No readable text…" message is gone, the status becomes
      "Your profile is ready…" and **Finalize profile** appears.

- [ ] **SEC-03 — Bob cannot see Alice's data**
  - **Do:** 🖥️ As Bob, open:
    - `http://localhost:3000/api/v1/profiles/<Alice's profile id>`
    - `http://localhost:3000/api/v1/profiles/<Alice's profile id>/matches`
    - `http://localhost:3000/matches?profile=<Alice's profile id>`
  - **Expect:**
    - The first two answer `{"detail":"Profile not found"}`.
    - The third shows an error or nothing. It **never** shows Alice's matches.

- [ ] **SEC-04 — Bob's list only has his profile**
  - **Do:** 🖥️ As Bob, open <http://localhost:3000/api/v1/profiles>
  - **Expect:** Only Bob's profile is listed.

- [ ] **SEC-05 — Bob cannot use admin pages**
  - **Do:** 🖥️ As Bob, open
    <http://localhost:3000/api/v1/admin/matching/overview>
  - **Expect:** `{"detail":"Admin access required"}`

- [ ] **SEC-06 — No passwords or resume text in the logs**
  - **Do:** ⌨️

    ```bash
    grep -rIl "AliceTest-2026" logs/ ; grep -rIl "BobTesting-2026" logs/
    grep -rIl "Zephyrine" logs/ ; grep -rIl "Quillmark" logs/
    grep -rIl "jordan.example@example.com" logs/
    ```

  - **Expect:** Each command prints **nothing**. Any file name printed means
    sensitive data was written to a log. That is a serious finding: write down
    the file names.

- [ ] **SEC-07 — 🔍 Email addresses in the logs**
  - **Do:** ⌨️ `grep -rIl "alice@example.com" logs/`
  - **Expect (observe):** Record whether user emails appear in the logs.

- [ ] **SEC-08 — Privacy notices**
  - **Do:** 🖥️ Check that the external-AI notice appears:
    1. on the upload card (PROF-02);
    2. in the finalize dialog (FIN-01);
    3. on /matches (MF-06).
  - **Expect:** All three are present.

- [ ] **SEC-09 — Delete a profile for good**
  - **Do:** 🖥️ As Alice, switch to **good-resume (copy)** on /profile, click
    **Delete profile** and confirm. Then open /matches.
  - **Expect:** Only good-resume is left on both pages, with its matches. Its
    resume still exists, because both profiles used the same one.

---

## 13. Navigation and layout

These steps check that no page is a dead end and that all pages look like one
product. "Header" means the bar at the top with the **OpenCareerBazaar** logo.

- [ ] **NAV-01 — Header on every public page**
  - **Do:** 🖥️ Sign out. Open the landing page and each footer link: About, How
    it works, FAQ, For employers, Privacy, Terms, Cookies, Contact. Also open
    <http://localhost:3000/auth/reset-password>.
  - **Expect:** Every page shows the header with the logo, About, How it works,
    FAQ, **Sign in** and **Sign up**, and the footer at the bottom.

- [ ] **NAV-02 — Way back from sign-in and sign-up**
  - **Do:** 🖥️ Signed out, open <http://localhost:3000/auth/sign-in> and
    <http://localhost:3000/auth/sign-up>. Look for a link to the home page.
  - **Expect:** Each page has the header, or at least a logo that links to the
    home page. You do not need the browser's Back button.

- [ ] **NAV-03 — Header on every signed-in page**
  - **Do:** 🖥️ Sign in as Bob. Open each page by typing its address:
    - <http://localhost:3000/jobs>
    - any job as a full page (right-click its title → **Open in new tab**)
    - <http://localhost:3000/profile>
    - <http://localhost:3000/matches>
  - **Expect:** Every page shows the header with **Jobs · Profile · Matches ·
    About · How it works · FAQ**, Bob's name and **Sign out**.

- [ ] **NAV-04 — Header links open the right page**
  - **Do:** 🖥️ Start on /jobs. Click each header link: Matches, About, How it
    works, FAQ, the logo, then Profile.
  - **Expect:** Each link opens the page it names. The logo opens the landing
    page.

- [ ] **NAV-05 — Admin pages**
  - **Do:** 🖥️ Sign in as the admin. Click **Admin** in the header, then
    **Matching health**, then **Pipeline dashboard**.
  - **Expect:** Both admin pages show the full header, including **Admin**, and
    link to each other.

- [ ] **NAV-06 — Phone menu when signed in**
  - **Do:** 🖥️ As Bob, make the window narrow (phone width). On /jobs and on
    /matches, click ☰, then click **About**.
  - **Expect:** The menu lists Jobs, Profile, Matches, About, How it works, FAQ
    and **Sign out**. After the click, About opens and the menu closes.

- [ ] **NAV-07 — Scrolling and page width**
  - **Do:** 🖥️
    1. On /jobs, scroll down.
    2. Open the landing page, /jobs, a job, /profile, /matches and the admin
       pages, at full width and at phone width.
  - **Expect:** The header on /jobs stays at the top while you scroll. No page
    scrolls sideways.

- [ ] **NAV-08 — Address that does not exist**
  - **Do:** 🖥️ Open <http://localhost:3000/nope>
  - **Expect:** A "not found" message in the style of the site, with the header
    or a link to the home page.

- [ ] **NAV-09 — 🔍 Same look on every page**
  - **Do:** 🖥️ Compare /jobs, /profile, /matches and /admin: footer, size of the
    page title, left edge of the content, and whether the header marks the page
    you are on.
  - **Expect (observe):** No rule is written down for this. Record every
    difference, so we can decide which ones are intended.

---

## 14. Failures and recovery

These steps break things on purpose and check that the system recovers. Do
them in order and always restart what you stopped.

- [ ] **FAIL-01 — Task queue down during upload (M31 fix)**
  - **Do:**
    1. ⌨️ `dc stop redis`
    2. 🖥️ As Bob, upload `good-resume.pdf` and confirm **Replace data**.
  - **Expect:**
    - ⏳ This may take up to a minute.
    - Red text: "Upload failed — the service is temporarily unavailable.
      Please try again in a moment."
    - The profile status becomes "Extraction failed. You can retry, or fill
      the profile in manually below." with a **Retry extraction** button.
    - It must **not** stay "Extracting…" forever.

- [ ] **FAIL-02 — Recover after the queue is back**
  - **Do:**
    1. ⌨️ `dc start redis`
    2. ⏳ Wait 30 s.
    3. 🖥️ Click **Retry extraction** and confirm **Replace data**.
  - **Expect:** "Extracting…", then "Your profile is ready…".

- [ ] **FAIL-03 — AI gateway down during extraction**
  - **Do:**
    1. ⌨️ `dc stop litellm`
    2. 🖥️ As Bob, upload `good-resume.docx` and confirm **Replace data**.
  - **Expect:**
    - The upload is accepted and shows "Extracting…".
    - ⏳ The worker tries again three times, for about 2 minutes in total.
    - Then it shows "Extraction failed…" with **Retry extraction**.
    - If it is still "Extracting…" after 5 minutes, record that as a finding.

- [ ] **FAIL-04 — Recover after the gateway is back**
  - **Do:** ⌨️ `dc start litellm`, ⏳ wait 30 s, then 🖥️ click **Retry
    extraction** and confirm **Replace data**.
  - **Expect:** "Your profile is ready…".

- [ ] **FAIL-05 — Worker down, then back**
  - **Do:**
    1. ⌨️ `dc stop worker`
    2. 🖥️ As Alice, re-save the match filter with one more option (for
       example add **Onsite**).
    3. Check /matches: "pending" goes up but "scored" does not move.
    4. ⌨️ `dc start worker`
  - **Expect:** ⏳ Within a few minutes the pending jobs get scored.

- [ ] **FAIL-06 — Lost queue messages are recovered (safety net)**
  - **Do:**
    1. ⌨️ `dc stop worker`
    2. 🖥️ Re-save Alice's filter with one more option, so pending > 0.
    3. ⌨️ `dc exec redis redis-cli FLUSHALL`. This throws away every queued
       message; it only affects this local test system.
    4. ⌨️ `dc start worker`
  - **Expect:**
    - For about 5 minutes nothing happens: the messages are gone.
    - ⏳ After 5–7 minutes the safety net ("drain stalled outboxes") re-sends
      them and the pending jobs get scored.
    - Check with ⌨️ `ocbsql "select status, count(*) from match_scoring_jobs group by status;"`
      (`queued` should drop to 0).

- [ ] **FAIL-07 — Model storage down (optional)**
  - **Do:**
    1. ⌨️ `dc stop mlflow`
    2. Trigger new scoring as in FAIL-05 (with the worker running), and wait.
    3. ⌨️ `dc start mlflow`
  - **Expect:**
    - While MLflow is down, scoring still completes: new matches get the badge
      **LLM** instead of Model.
    - After the restart, new matches use **Model** again.

---

## 15. Automated test suites

- [ ] **AUTO-01 — Unit tests**
  - **Do:** ⌨️ `make test`
  - **Expect:** ⏳ 5–15 minutes. Every suite ends with "passed" and no
    "failed". Copy the summary lines into the findings log.

- [ ] **AUTO-02 — Code style and checks**
  - **Do:** ⌨️ `make lint`
  - **Expect:** Ends without errors.

- [ ] **AUTO-03 — Integration tests**
  - **Do:** ⌨️ `make test-integration`
  - **Expect:** Ends with "passed". Skipped tests are acceptable; failed ones
    are not.

---

## 16. Clean-up after the test

- [ ] **CLEAN-01 — Remove the temporary settings**
  - **Do:** Open `.env` and delete the block starting with
    `# --- TEMPORARY manual-test settings` (6 lines plus the comment).
  - **Expect:** ⌨️ `grep -c TEMPORARY .env` prints `0`.

- [ ] **CLEAN-02 — Restore the full portal list**
  - **Do:** ⌨️ `mv config/portals.full.yml config/portals.yml`
  - **Expect:** ⌨️ `grep -c "^  enabled: true" config/portals.yml` prints
    about 25 again.

- [ ] **CLEAN-03 — Restart with normal settings**
  - **Do:** ⌨️ `dc up -d --force-recreate`
  - **Expect:** All services are `Up` again (check with `dc ps`).

---

## 17. Log files (do this last)

By now every part of the system has written logs. These steps check that each
line is in the right file and is easy to read.

**The rule:** `logs/<area>/<portal>/` holds everything about one portal.
`logs/<area>/general/` holds only lines that belong to no single portal, such
as "3 portals are due". Collecting (`ingestion`), cleaning up
(`normalization`) and merging (`deduplication`) work on one portal at a time.
The areas `api`, `documents`, `matching` and `enhancement` only use `general`.
(`enhancement` works on merged jobs, which can come from several portals. Its
lines may name a portal, but stay in `general`.)

Run this first, in the same terminal as the steps below. File names use the
UTC date unless `TZ` is set in `.env`:

```bash
D=$(date -u +%F); ls logs/*/*/$D.log
```

If you tested over several days, repeat the steps with `D=` set to each day.
Lines written before the fixes of 31 December 2026 can still be in the wrong
file.

- [ ] **LOG-01 — Only real portals have a folder**
  - **Do:** ⌨️

    ```bash
    for d in logs/{ingestion,normalization,deduplication}/*/; do
      p=$(basename "$d")
      [ "$p" = general ] || [ ! -f "$d$D.log" ] || grep -qE "^ *- id: $p\$" config/portals.yml || echo "unknown portal: $d"
    done
    ls logs/api logs/documents logs/matching logs/enhancement
    ```

  - **Expect:** No "unknown portal" line. The last command lists only
    `general` in each area.

- [ ] **LOG-02 — No portal lines in the general files**
  - **Do:** ⌨️

    ```bash
    grep -nE "\bportal(_id)?=" logs/{ingestion,normalization,deduplication}/general/$D.log
    grep -nE "field extraction|normalization complete|normalization partial|merge started|merge complete|snapshot stored|scrape started" logs/{ingestion,normalization,deduplication}/general/$D.log
    ```

  - **Expect:** Both print nothing. "No such file or directory" is fine: it
    means that area had nothing general to report.

- [ ] **LOG-03 — No foreign or general lines in the portal files**
  - **Do:** ⌨️

    ```bash
    for f in logs/{ingestion,normalization,deduplication}/*/$D.log; do
      p=$(basename "$(dirname "$f")"); [ "$p" = general ] && continue
      grep -HnE "\bportal_id=" "$f" | grep -vE "\bportal_id=$p[],]"
      grep -HnE "dispatch_due_|expired leases|spool batch|summary written" "$f"
    done
    ```

  - **Expect:** Prints nothing. The first check finds lines about another
    portal, the second finds lines that belong in `general`.

- [ ] **LOG-04 — Every stage is complete for one portal**
  - **Do:** ⌨️

    ```bash
    for a in ingestion normalization deduplication; do
      echo "== $a"; tail -n 5 logs/$a/jobicy/$D.log
    done
    ```

  - **Expect:** All three areas show lines for this portal. If you collected no
    new jobs on that day, `normalization` and `deduplication` may have no file.

- [ ] **LOG-05 — One event per line**
  - **Do:** ⌨️

    ```bash
    awk 'FNR==1{t=0} /^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]+ (TRACE|DEBUG|INFO|WARN|ERROR|FATAL) /{t=0;next} /^Stack trace:/{t=1} !t{print FILENAME":"FNR": "$0}' logs/*/*/$D.log
    ```

  - **Expect:** Prints nothing. Every line starts with a time and a level. Only
    the text below "Stack trace:" may span several lines.

- [ ] **LOG-06 — Readable and not noisy**
  - **Do:** ⌨️

    ```bash
    awk '{print length($0)}' logs/*/*/$D.log | sort -n | tail -1
    cat logs/ingestion/general/$D.log | cut -c25- | sed -E 's/\[[0-9a-f]{8}\] //' | sort | uniq -c | sort -rn | head -5
    ```

    Then open one portal file and read about 20 lines.
  - **Expect:**
    - 🔍 The first number is the longest line. Write it down. It should stay
      around 1,000 characters or less. The AI prompt itself is not logged, only
      its length (`prompt_chars`).
    - No message repeats all the time without saying anything new, such as
      "0 found" every 10 seconds.
    - You can tell from each line what happened and to which job.

- [ ] **LOG-07 — Follow one task through the logs**
  - **Do:** Copy an 8-character code in square brackets, such as `[99f36592]`,
    from a line in `logs/normalization/jobicy/`. Then run
    ⌨️ `grep -rhF "[99f36592]" logs/ | sort` with your code.
  - **Expect:** All lines of that one task, in order of time, and all about the
    same job.

---

## Appendix A — Known limits

The gaps found in the first test run (30 and 31 December 2026) are fixed, and
the steps above describe the fixed behavior. These limits remain:

| # | Limit | Step |
|---|---|---|
| 1 | An account cannot be deleted. | PROF-19 |
| 2 | Deleting a profile hides its resume, but the text and the file stay in storage. | PROF-19 |
| 3 | A forgotten password can only be reset from the terminal; the reset page is a placeholder. | PUB-04 |
| 4 | Jobs collected before 31 December 2026 keep missing skills, salaries and languages until they are [filled again](../packages/enhancement/README.md#filling-old-jobs-again). | — |

---

## Appendix B — Findings log

Copy this table and fill in one row per problem.

| Step | What I did | What I expected | What I saw | Severity (blocker / major / minor / cosmetic) |
|---|---|---|---|---|
| | | | | |

Useful things to attach:

- a screenshot;
- the browser address;
- the newest relevant log file in `logs/<area>/…`;
- for a background problem: ⌨️ `dc logs --tail=100 worker`.

---

## Appendix C — Quick reference

| What | Where |
|---|---|
| Web app | <http://localhost:3000> |
| API health / API docs | <http://localhost:8088/health> · <http://localhost:8088/docs> |
| Admin dashboards | <http://localhost:3000/admin> · <http://localhost:3000/admin/matching> |
| File storage (MinIO) | <http://localhost:9001> (user `minioadmin`, password from `.env`) |
| Model tracking (MLflow) | <http://localhost:5000> (experiment `match_models`) |
| AI gateway (LiteLLM) | <http://localhost:4000> |
| Log files | `logs/<area>/<portal or general>/<date>.log` |
| Container status | ⌨️ `dc ps` |
| Live logs of one service | ⌨️ `dc logs -f --tail=100 worker` (Ctrl + C to stop) |
| Restart one service | ⌨️ `dc restart worker` |
| Database query | ⌨️ `ocbsql "select ...;"` |

### TROUBLE — If something gets stuck

- **TROUBLE-01 — The page shows an old error after a restart.** Reload the
  page once.
- **TROUBLE-02 — Jobs stuck in `queued` or `failed`.** Failed rows are retried
  automatically up to 5 times. To see why:
  ⌨️ `ocbsql "select status, last_error from enhancer_jobs where status <> 'completed' limit 5;"`
  The table can also be `normalizer_jobs` or `dedup_jobs`.
- **TROUBLE-03 — Scoring stuck.** Run
  ⌨️ `ocbsql "select status, count(*) from match_scoring_jobs group by status;"`
  and read the newest file in `logs/matching/general/`.
- **TROUBLE-04 — `make test` says `ModuleNotFoundError`.** Run
  ⌨️ `make dev-build`, then `dc up -d`.
- **TROUBLE-05 — The web page is blank or errors after FRESH-01.** Run
  ⌨️ `dc logs --tail=50 web`. If it says `next: not found`, run
  ⌨️ `dc run --rm web npm install`, then `dc up -d web`.

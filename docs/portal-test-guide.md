# Portal test guide: does every portal really work?

This guide checks the configuration of all 34 portals in `config/portals.yml`,
through the full pipeline: find jobs → open each job → clean up → merge
duplicates → fill gaps with AI.

For every portal it answers four questions:

1. **Can we find all the jobs**, not only the first page?
2. **Does the number of jobs keep growing** while a scan runs, or does it stop
   suddenly?
3. **Do we store all the real information** the job ad contains?
4. **Does the AI fill as many gaps as possible**, without inventing anything?

You do not have to wait until a portal is completely collected. You take a small
sample for the quality checks, and run a scan for a few minutes to see it grow.

- **Time needed:** roughly 15–20 minutes per portal, mostly reading ads. Scans
  of different portals can run at the same time.
- **General app tests** (sign-up, profile, matching) are in
  [manual-test-guide.md](manual-test-guide.md).

---

## 1. How to use this guide

1. Do the [preparation](#2-preparation) once.
2. Test the portals **in the order of section 3**: job boards first, then the
   company-based portals. Company-based portals only work once companies are
   registered, and the job boards register them.
3. For each portal, do the seven checks in [section 4](#4-the-seven-checks-for-every-portal)
   and fill in one row of the [results table](#8-results-table).
4. Finish with sections 5 to 7.

⌨️ means: type this in the terminal. 🖥️ means: do this in the browser.

| Word | Meaning |
|---|---|
| **Portal** | A website we collect jobs from. |
| **Job board** | A portal with jobs from many companies (Workew, Reed). |
| **Company-based portal** | A recruiting system such as Greenhouse. Every company has its own page there, so we need a list of companies. |
| **Sample** | The first 10 jobs of a portal, taken through every step. |
| **Full scan** | Walks through all pages of a portal until a page has no new jobs. |
| **Site total** | How many jobs the website itself says it has. |

### Never trust these two signs

- **A run with status `completed` can still be broken.** If the website answers
  with an error, the scan stops and is still saved as `completed`, with 0 or too
  few jobs. Always look at the numbers.
- **"Jobs came in" is not a pass.** Remotive gave us 10 jobs without any error,
  while its site advertises over 130,000. Always compare with the site total.

---

## 2. Preparation

The tests use a **separate database**, so your app, its jobs and its automatic
scans are not touched. The admin dashboard therefore does **not** show these
tests.

- [ ] **SET-01: The app is running**
  - **Do:** ⌨️ `docker ps --format '{{.Names}} {{.Status}}' | grep jobfitengine`
  - **Expect:** At least `api`, `postgres`, `minio` and `litellm` are `Up`.

- [ ] **SET-02: Create the test commands**
  - **Do:** ⌨️ Copy the whole block below and paste it.
  - **Expect:** `ready`. In every **new** terminal, first run
    ⌨️ `source ~/portal-test.sh`.

```bash
cat > ~/portal-test.sh <<'EOS'
PT_API=jobfitengine-api-1
PT_DB=jobfitengine-postgres-1
PT_CFG=/tmp/portals.test.yml

# Run something in the api container, against the test database
pt() { docker exec -e POSTGRES_DB=jobfitengine_portals -e PORTALS_CONFIG_PATH=$PT_CFG \
         -e LOG_DIR=/tmp/portal-logs $PT_API "$@"; }
ptsql() { docker exec $PT_DB psql -U jobfitengine -d jobfitengine_portals -c "$1"; }
ptsqlx() { docker exec $PT_DB psql -x -U jobfitengine -d jobfitengine_portals -c "$1"; }

# Create an empty test database and a test copy of portals.yml:
# every portal switched on, samples limited to 10 jobs
pt_setup() {
  docker exec $PT_DB psql -U jobfitengine -d jobfitengine -c 'create database jobfitengine_portals' &&
  pt sh -c 'cd /app && alembic upgrade head >/dev/null 2>&1 && alembic current 2>/dev/null' &&
  pt_config
}
pt_config() {
  docker exec -i $PT_API python - <<'PY'
import yaml
doc = yaml.safe_load(open("/app/config/portals.yml"))
for p in doc["portals"]:
    p["enabled"] = True
    p["discovery"]["max_listings"] = 10
yaml.safe_dump(doc, open("/tmp/portals.test.yml", "w"), sort_keys=False, allow_unicode=True)
print(len(doc["portals"]), "portals in the test configuration")
PY
}

# Take the sample: find and open the first 10 jobs
pt_sample() {
  ptsql "delete from scrape_jobs where status = 'queued'" >/dev/null
  pt timeout 300 python -m app.scripts.ingest_demo --config $PT_CFG --out /tmp/pt-out --portal "$1" >/dev/null 2>&1
  ptsql "select r.status, r.pages_crawled pages, r.listings_discovered found,
           (select count(*) from scrape_jobs s where s.run_uid = r.id and s.status = 'completed') opened,
           (select count(*) from scrape_jobs s where s.run_uid = r.id and s.status <> 'completed') not_opened,
           left(r.error, 150) error
         from ingestion_runs r join ingestion_portals p on p.id = r.portal_uid
         where p.portal_id = '$1' and r.mode = 'incremental' order by r.started_at desc limit 1"
}

# Clean up, merge and fill gaps for everything that is waiting
pt_process() {
  pt python -m app.scripts.normalize_demo --config $PT_CFG --out /tmp/pt-out --portal "$1" --retry-failed >/dev/null 2>&1
  pt python -m app.scripts.dedup_demo --out /tmp/pt-out --portal "$1" >/dev/null 2>&1
  pt python -m app.scripts.enhance_demo --config $PT_CFG --out /tmp/pt-out --retry-failed >/dev/null 2>&1
  ptsql "select 'clean up' step, n.status::text, count(*) from normalizer_jobs n join ingestion_portals p on p.id = n.portal_uid
           where p.portal_id = '$1' group by 2
         union all select 'merge', d.status::text, count(*) from dedup_jobs d join job_versions v on v.id = d.job_version_id
           join jobs j on j.id = v.job_id join ingestion_portals p on p.id = j.portal_uid where p.portal_id = '$1' group by 2
         union all select 'fill gaps', e.status::text, count(*) from enhancer_jobs e
           where e.cluster_id in (select j.cluster_id from jobs j join ingestion_portals p on p.id = j.portal_uid
           where p.portal_id = '$1') group by 2"
}

# Full scan for a number of seconds (default 60). Run it again: it continues where it stopped
pt_scan() {
  pt timeout -s INT "${2:-60}" python -m app.scripts.full_scan --config $PT_CFG --portal "$1" >/dev/null 2>&1
  pt_growth "$1"
}
pt_growth() {
  ptsql "select to_char(now(), 'HH24:MI:SS') as time, r.status, r.pages_crawled pages,
           (select count(*) from source_listing_refs s where s.portal_uid = p.id) different_jobs,
           r.page_stats->-1->>'listings_new' new_on_last_page, r.page_stats->-1->>'url' last_page, left(r.error, 150) error
         from ingestion_runs r join ingestion_portals p on p.id = r.portal_uid
         where p.portal_id = '$1' and r.mode = 'full' order by r.started_at desc limit 1"
}
# New jobs on each page of the last full scan
pt_pages() {
  ptsql "select x->>'index' page, x->>'listings_new' new_jobs, x->>'url' address
         from (select r.page_stats from ingestion_runs r join ingestion_portals p on p.id = r.portal_uid
               where p.portal_id = '$1' and r.mode = 'full' order by r.started_at desc limit 1) r,
              json_array_elements(r.page_stats) x"
}

# Before AI: percentage of sample jobs that have each piece of information
pt_info() {
  ptsqlx "select count(*) jobs, $(for f in title apply_url posted_at valid_through employment_type contract_term seniority \
             remote_policy category job_team job_department experience_min_years education_min language_of_listing skills_raw; do
             printf "round(100.0*count(v.%s)/count(*)) %s, " $f $f; done)
           round(100.0*count(*) filter (where length(v.description_plain) >= 200)/count(*)) description,
           round(100.0*count(*) filter (where exists (select 1 from job_locations l where l.job_version_id = v.id))/count(*)) \"location\",
           round(100.0*count(*) filter (where coalesce(v.salary_min, v.salary_max) is not null)/count(*)) salary,
           round(100.0*count(*) filter (where cardinality(v.skills) > 0)/count(*)) skills,
           round(100.0*count(j.company_id)/count(*)) company
         from job_versions v join jobs j on j.id = v.job_id join ingestion_portals p on p.id = j.portal_uid
         where v.is_current and p.portal_id = '$1'"
}
# After AI: the same, plus the fields only the AI fills
pt_enriched() {
  ptsqlx "select count(*) jobs, count(c.enhanced_at) went_through_ai, $(for f in employment_type contract_term seniority \
             remote_policy work_from_anywhere category job_team job_department experience_min_years experience_max_years \
             education_min language_of_listing visa_sponsorship relocation_offered timezone_overlap_hours salary_equity salary_commission; do
             printf "round(100.0*count(c.%s)/count(*)) %s, " $f $f; done)
           round(100.0*count(*) filter (where coalesce(c.salary_min, c.salary_max) is not null)/count(*)) salary,
           round(100.0*count(*) filter (where cardinality(c.skills) > 0)/count(*)) skills
         from job_clusters c join jobs j on j.cluster_id = c.id join ingestion_portals p on p.id = j.portal_uid
         where p.portal_id = '$1'"
}
# Three jobs with everything we stored, to compare with the original ads
pt_compare() {
  ptsqlx "select j.canonical_url original_ad, c.title, co.display_name company,
           (select string_agg(concat_ws(' / ', l.raw_text, l.city, l.country_iso2), '; ') from job_locations l where l.job_version_id = v.id) \"location\",
           c.posted_at, c.valid_through, v.apply_url, c.employment_type, c.contract_term, c.seniority, c.remote_policy,
           c.work_from_anywhere, concat_ws(' ', c.salary_min, c.salary_max, c.salary_currency, c.salary_period) salary,
           v.skills_raw, c.skills, c.category, c.job_team, c.job_department, c.experience_min_years, c.education_min,
           c.language_of_listing, c.visa_sponsorship, length(c.description_plain) description_length,
           left(c.description_plain, 200) description_start,
           (select string_agg(k, ', ') from jsonb_object_keys(coalesce(c.enhancement_metadata, '{}')) k where k <> '_errors') filled_by_ai
         from jobs j join job_versions v on v.job_id = j.id and v.is_current join job_clusters c on c.id = j.cluster_id
         left join companies co on co.id = j.company_id join ingestion_portals p on p.id = j.portal_uid
         where p.portal_id = '$1' order by md5(j.id::text) limit 3"
}
# Warnings and errors for one portal
pt_problems() { pt sh -c "cat /tmp/portal-logs/*/$1/*.log 2>/dev/null | grep -E ' (WARN|ERROR|FATAL) ' | tail -20"; }
EOS
source ~/portal-test.sh && echo ready
```

- [ ] **SET-03: Create the test database**
  - **Do:** ⌨️ `pt_setup`
  - **Expect:** `CREATE DATABASE`, a line ending in `(head)`, and
    `34 portals in the test configuration`.
  - **If the api container is recreated later:** run ⌨️ `pt_config` again. The
    test configuration is stored inside the container.
  - **After every change to `config/portals.yml`:** also run ⌨️ `pt_config`.

> **Be a polite visitor.** The scans open real websites and send job ads to the
> AI provider. Do not raise the speed limits, and check the site's terms of use
> before a long scan. `robots.txt` rules with a `*` in the address are currently
> ignored by our crawler (gap 10 in section 9), so look at the file yourself.

---

## 3. The portals

"Pages" says whether we go on to page 2, 3 and so on. "First look" is what
happened when each start address was opened once or a few times on
**31 December 2026**. It is a starting point, not a test result.

### 3.1 Job boards that are switched on (test first)

| Portal | Pages | What we ask for | First look |
|---|---|---|---|
| `workew` | yes | everything | ✅ 20 new jobs per page; site total **729** |
| `jobbnorge` | yes | everything | ✅ 5 new per page; the site also accepts 100 per page |
| `arbetsformedlingen` | yes | only "developer" | ✅ 5 new per page; **1,066** for "developer", **45,537** without the word |
| `realworkfromanywhere` | yes | everything | ⚠️ 257 jobs, but page 2 is the same as page 1, so it stops there |
| `france-travail` | yes | only "developpeur" | ❌ page 1 has 10 jobs, later pages only **1** (see gap 3) |
| `weworkremotely` | no | main feed only | ⚠️ about 100 of **1,260** jobs in all its feeds |
| `remotive` | no | everything | ❌ 10 jobs; the site advertises over **130,000** |
| `jobicy` | no | newest 20 | ⚠️ 20 jobs; it gives 100 when asked, and says there are more |
| `workingnomads` | no | everything | ⚠️ 35 jobs; site total unknown |
| `remoteok` | no | everything | ⚠️ 100 entries; site total unknown |
| `eu-remote-jobs` | yes | everything | ❌ refused (error 401) |
| `bundesagentur` | yes | only "entwickler" | ❌ refused (error 403) |
| `reed` | yes | only "software-developer" | ❌ refused (error 403) |
| `themuse` | yes | everything | ❌ page not found (error 404) |

### 3.2 Portals of one single company (switched on)

These only ever show the jobs of the company itself. Decide whether we want them.

| Portal | Pages | Company | First look |
|---|---|---|---|
| `personio` | no | Personio | ✅ 69 jobs; our settings read no job description |
| `teamtailor` | no | Teamtailor | ✅ 11 jobs |
| `icims` | yes | iCIMS | ❌ no answer (time-out, twice) |

### 3.3 Company-based portals (switched on, test after 3.1)

A new installation has **no companies**, so these find **nothing** until job
boards have registered some. The first look used one known company each.

| Portal | Pages | First look | Company to use if none is registered |
|---|---|---|---|
| `greenhouse` | no | ✅ 243 jobs, equal to the site total | `gitlab` |
| `ashby` | no | ✅ 175 jobs | `ramp` |
| `lever` | no | ✅ 315 jobs | `palantir` |
| `recruitee` | no | ✅ 20 jobs | `bunq` |
| `workable` | no | ✅ 7 jobs | `huggingface` |
| `smartrecruiters` | yes | ❔ 0 jobs for `Visa`; try another company | choose one with more than 100 jobs, to test page 2 |

### 3.4 Portals that are switched off

Ten of these have no clean-up or AI settings, so check 3 onwards will fail until
those are written. First do checks 1 and 2, and find out why each was switched
off.

| Portal | Pages | First look |
|---|---|---|
| `hackernews-whoishiring` | yes | ✅ 20 new per page, total 539; tied to **one** monthly thread, so it gets out of date. Has clean-up and AI settings |
| `infojobs` | yes | ✅ 5 new per page for "developer" |
| `remotify-europe` | no | ✅ 18 jobs without a browser |
| `vdab` | no | ❔ 0 without a browser; needs the browser-based scan |
| `careerjet` | no | ❌ page opens, but no jobs recognized |
| `craigslist-jobs` | no | ❌ refused (error 403) |
| `jooble` | no | ❌ refused (error 403) |
| `tecnoempleo` | no | ❌ page not found (error 404) |
| `adzuna` | no | ❌ error 401: the address still contains `ADZUNA_APP_ID` instead of a real key |
| `eures` | no | ❌ error 401 |
| `job-market-finland` | no | ❌ error 405: the site does not accept this type of request |

---

## 4. The seven checks for every portal

The examples use `workew`. Replace it with the portal you are testing. **Keep
this order:** the sample must come before the full scan.

### Check 1: Site total

- **Do:** 🖥️ Find out how many jobs the website has: the number on its search
  page, or the number in the tables above.
- **Write down:** the site total, and whether our start address covers the
  **whole** site or only one keyword, category or company.
- **Pass:** the start address covers everything we want. A single keyword such as
  "developer" is a **coverage gap**: write it down, even if all else works.

### Check 2: Finding and opening jobs

- **Do:** ⌨️ `pt_sample workew`
- **Pass:** `found` is 10 (or the site total if smaller), `opened` is the same,
  `not_opened` is 0 and `error` is empty.
- **Fail:** `found` is 0. The status can still say `completed`. See the reason
  with ⌨️ `pt_problems workew`.
- For company-based portals you get up to 10 jobs **per company**.

### Check 3: Clean-up, merging and AI steps

- **Do:** ⌨️ `pt_process workew`. This takes about 20 seconds per job, so 3–4
  minutes for a sample of 10.
- **Pass:** every step shows only `completed` (the merge step says `done`).
- **`skipped` in the clean-up step is correct** when the job really belongs to a
  company-based portal. The company is then registered there instead. Check that
  it was:

  ```bash
  ptsql "select ats_portal, ats_slug, display_name from companies where ats_portal is not null"
  ```

  If all 10 were skipped (this happens with Workew), there is nothing to judge
  in checks 4 and 5. Raise the sample: change `10` to `40` in `pt_config` in
  `~/portal-test.sh`, then `source` it, start again with an empty database
  (section 7, then SET-03), and repeat the portal.

### Check 4: Real information

- **Do:** ⌨️ `pt_info workew`. It shows, for each piece of information, the
  percentage of jobs that have it **before** the AI step.
- **Pass, always needed:** `title`, `company`, `description`, `apply_url` and
  `posted_at` are 100.
- **Then compare with the real ads:** ⌨️ `pt_compare workew`. 🖥️ Open the three
  `original_ad` links next to it.

  | Look for | Question |
  |---|---|
  | Title, company | Exactly the same? No extra text such as "Company: Title"? |
  | Location | Is the place there, and the right country? |
  | Salary | If the ad shows one, did we store it, with currency and period? |
  | Skills, languages | If the ad lists them, did we store them? |
  | Contract, level, remote | Same meaning as in the ad? |
  | Dates | Same day as in the ad? |
  | Description | Complete, or only the beginning? Readable, without code? |
  | Apply link | Does it open the right job? |

- **Pass:** everything the ad shows is stored, and nothing is wrong. **If the ad
  does not mention something, an empty field is correct.**
- **Fail:** write down each field that is in the ad but not in our data.

### Check 5: Information added by AI

- **Do:** ⌨️ `pt_enriched workew`. Compare it with the percentages of check 4.
  The line `filled_by_ai` in `pt_compare` names the fields the AI filled.
- **Pass:**
  - `went_through_ai` equals `jobs`;
  - contract type, level, remote, category and language went up or were already
    full;
  - in the three ads, whatever the text says is filled in, and **nothing is
    invented**.
- **Known limit:** the AI is not asked for **skills, salary amounts, spoken
  languages, location or company**. If these stay empty although the ad has them,
  that is a fail: write "not requested from AI".
- A short or missing description gives the AI nothing to read. Then fix check 4
  first.

### Check 6: The number of jobs keeps growing

- **Do:** ⌨️ Run a full scan three times for one minute. Each round continues
  where the previous one stopped:

  ```bash
  for i in 1 2 3; do pt_scan workew 60; done
  ```

  Then look at each page: ⌨️ `pt_pages workew`

- **Decide with this table:**

  | What you see | Result |
  |---|---|
  | Still `running`, and `different_jobs` is higher after every round | ✅ Pass |
  | `completed`, and `different_jobs` is close to the site total | ✅ Pass |
  | `completed`, but far below the site total | ❌ Fail: it stopped too early |
  | `completed` with 0 pages | ❌ Fail: the site refused or did not answer |
  | `running`, but the number stays the same | ❌ Fail: stuck |
  | Later pages have far fewer new jobs than page 1 | ❌ Fail: wrong page numbers |
  | Only one page, and the portal has "Pages: no" | Compare with the site total. Far below: ❌ Fail, we need more start addresses or pages |

- **When it stopped too early, find out why:** 🖥️ open `last_page` in the
  browser.
  - Same jobs as page 1: the page number is ignored by the site.
  - Error or empty page: see ⌨️ `pt_problems workew`. The site may block us
    after a number of requests, or limit how far you can go.
  - New jobs are visible: our settings no longer recognize them.
- **Long check (once per portal, optional):** let it run for 30 minutes with
  ⌨️ `pt_scan workew 1800`. This finds sites that block or stop later.

### Check 7: Running it again

- **Do:** Note `different_jobs`. If the scan is `completed`, run
  ⌨️ `pt_scan workew 60` once more. Then look for double entries:

  ```bash
  ptsql "select canonical_url, count(*) from source_listing_refs group by 1 having count(*) > 1 limit 10"
  ```

- **Pass:** `different_jobs` stays about the same (a few new ads are normal), and
  the list is empty.
- **The next day:** scan again. An active portal must show **new** jobs. If the
  number never changes, the source is out of date.

---

## 5. Checks across portals

- [ ] **CROSS-01: The same job on two portals is merged**
  - **Do:** After testing at least five job boards: ⌨️

    ```bash
    ptsql "select c.title, c.member_count, string_agg(p.portal_id || ': ' || j.canonical_url, E'\n') from job_clusters c join jobs j on j.cluster_id = c.id join ingestion_portals p on p.id = j.portal_uid group by c.id having count(*) > 1 limit 10"
    ```

  - **Expect:** Each group is really one job. With small samples there may be no
    groups at all. Then the check is **not run**, not passed.

- [ ] **CROSS-02: Different jobs are not merged**
  - **Do:** Open the links of three groups from CROSS-01.
  - **Expect:** Same company, same role, same place.

- [ ] **CROSS-03: Job boards register companies**
  - **Do:** ⌨️ `ptsql "select ats_portal, count(*) from companies where ats_portal is not null group by 1"`
  - **Expect:** Companies for several of the six portals in section 3.3.

- [ ] **CROSS-04: Company-based portals use every registered company**
  - **Do:** If a portal has no company yet, add the one from section 3.3: ⌨️

    ```bash
    ptsql "insert into companies (id, name_canonical, display_name, created_at, updated_at, ats_portal, ats_slug) values (gen_random_uuid(), 'pt lever palantir', 'Palantir', now(), now(), 'lever', 'palantir')"
    ```

    Then do the seven checks for that portal.
  - **Expect:** `pages` in check 6 is at least the number of registered
    companies.

---

## 6. The automatic pipeline in the real app

The checks above start every step by hand. These steps confirm that the app does
the same by itself. They use the **real** database. Do them for two or three
portals that passed.

- [ ] **FLOW-01: Start a full scan**
  - **Do:** Make sure the portal is switched on in `config/portals.yml`. Then: ⌨️

    ```bash
    docker exec jobfitengine-api-1 python -c "from app.workers.ingestion_tasks import run_portal_full_discovery as t; print(t.delay('workew').id)"
    ```

  - **Expect:** One long ID.
  - **Note:** Every job found is also opened and sent to the AI. A large portal
    can use up your AI quota.

- [ ] **FLOW-02: Every step keeps moving**
  - **Do:** 🖥️ Open <http://localhost:3000/admin> as the admin and choose the
    portal in the filter. Write down the numbers every 5 minutes, four times.
  - **Expect:** Discovered, scraped, normalized, merged and enhanced all go up.
    A step that stands still for 10 minutes while the step before it grows is a
    fail.

- [ ] **FLOW-03: New jobs appear in the app**
  - **Do:** 🖥️ Look at the job count on <http://localhost:3000/jobs> now and after
    15 minutes.
  - **Expect:** It is higher.

- [ ] **FLOW-04: Hourly updates**
  - **Do:** Only after the full scan is `completed`: wait 60–70 minutes and look at
    the Runs table on the dashboard.
  - **Expect:** A new run with mode `incremental` that nobody started.

---

## 7. Clean-up

- **Do:** ⌨️

  ```bash
  docker exec jobfitengine-postgres-1 psql -U jobfitengine -d jobfitengine -c 'drop database jobfitengine_portals'
  docker exec jobfitengine-api-1 rm -rf /tmp/portals.test.yml /tmp/portal-logs /tmp/pt-out
  ```

- **Expect:** `DROP DATABASE`. Your app's own data is unchanged. The raw pages of
  the samples stay in the file storage (MinIO); they do no harm.
- To start again with an empty test database, do this and then SET-03.

---

## 8. Results table

One row per portal. Use ✅, ❌ or "not run", and explain every ❌ below the table.

| Portal | Site total | Covers whole site? | 2 Find and open | 3 Steps | 4 Real information | 5 AI | 6 Growth (round 1 / 2 / 3) | 7 Again | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| `workew` | | | | | | | | | |
| `jobbnorge` | | | | | | | | | |
| `arbetsformedlingen` | | | | | | | | | |
| `realworkfromanywhere` | | | | | | | | | |
| `france-travail` | | | | | | | | | |
| `weworkremotely` | | | | | | | | | |
| `remotive` | | | | | | | | | |
| `jobicy` | | | | | | | | | |
| `workingnomads` | | | | | | | | | |
| `remoteok` | | | | | | | | | |
| `eu-remote-jobs` | | | | | | | | | |
| `bundesagentur` | | | | | | | | | |
| `reed` | | | | | | | | | |
| `themuse` | | | | | | | | | |
| `personio` | | | | | | | | | |
| `teamtailor` | | | | | | | | | |
| `icims` | | | | | | | | | |
| `greenhouse` | | | | | | | | | |
| `ashby` | | | | | | | | | |
| `lever` | | | | | | | | | |
| `recruitee` | | | | | | | | | |
| `workable` | | | | | | | | | |
| `smartrecruiters` | | | | | | | | | |
| `hackernews-whoishiring` | | | | | | | | | |
| `infojobs` | | | | | | | | | |
| `remotify-europe` | | | | | | | | | |
| `vdab` | | | | | | | | | |
| `careerjet` | | | | | | | | | |
| `craigslist-jobs` | | | | | | | | | |
| `jooble` | | | | | | | | | |
| `tecnoempleo` | | | | | | | | | |
| `adzuna` | | | | | | | | | |
| `eures` | | | | | | | | | |
| `job-market-finland` | | | | | | | | | |

**Verdict:** *Works* = all checks pass. *Works partly* = jobs come in, but a
check fails. *Broken* = check 2 fails, or check 6 stops too early.

---

## 9. Gaps already suspected

Found while preparing this guide, by reading the settings and opening each site.
The tests confirm them or rule them out.

| # | Suspected gap | Portals | Check |
|---|---|---|---|
| 1 | The site refuses us, is not found or does not answer. | `eu-remote-jobs`, `bundesagentur`, `reed`, `themuse`, `icims` | 2 |
| 2 | Only a small part of the site is requested: one feed, the newest few, or one keyword. | `remotive`, `weworkremotely`, `jobicy`, `arbetsformedlingen`, `bundesagentur`, `france-travail`, `reed` | 1, 6 |
| 3 | Wrong page numbers: page 2 asks for jobs 10 to 10 instead of 10 to 19, so 9 of every 10 jobs are missed. | `france-travail` | 6 |
| 4 | Page 2 repeats page 1. Either 257 is everything, or the page setting is wrong. | `realworkfromanywhere` | 6 |
| 5 | Very small pages (5 jobs). It works, but needs 20 times more requests than pages of 100. | `jobbnorge`, `arbetsformedlingen`, `bundesagentur`, `icims` | 6 |
| 6 | No companies on a new installation, so nothing is collected. | the six in section 3.3 | CROSS-03 |
| 7 | The settings read no job description, so the AI has only the title. | `personio`, `bundesagentur` | 4, 5 |
| 8 | Only a one-line summary (for example 50 characters) is stored as the description, and no posting date. Seen in a 3-job try-out. | `jobbnorge` | 4, 5 |
| 9 | A scan that gets an error from the site is saved as `completed`. | all | 2, 6 |
| 10 | `robots.txt` rules with a `*` are ignored. | all; seen with `remotive` | – |
| 11 | Skills, salary amounts and spoken languages are not requested from the AI. Skills found in the ad are saved as raw text, but not turned into the skills list. | all | 5 |
| 12 | `config/portals-yml-reference.md` says AI settings per portal are ignored and one shared block is used. The code and `portals.yml` do the opposite. | documentation | – |

# Job aggregator

Collects finance job postings (India, UAE, Singapore, remote) from company careers pages and public job boards, removes duplicates and writes them to a Google Sheet every hour. It only reads public pages. It never logs in, applies or submits a form.

## The Sheet

| Tab | What it holds |
|---|---|
| Today | Jobs first seen today (India time), newest first. Rebuilt every run, so don't type here. |
| All Jobs | Every job found that fits the experience range (1 to 5 years). **My status** and **Notes** are yours; the program never writes to them. You can sort and filter freely. |
| Companies | Every source, its careers system and last result. Set **Active (Y/N)** to N to stop reading one. |
| Check Manually | Companies the program gets no jobs from, with a link to each careers page. |
| Run Log | One line per run. |

Two working tabs are hidden: **Needs Attention** (technical reasons for failures) and **Filtered Out** (jobs outside the experience range). Right-click any tab to unhide them.

**Experience:** a job is kept when its range includes any year from 1 to 5, so 4-7 years stays and 6+ goes. "Not stated" means the posting gives no number. To change the range, edit `EXPERIENCE_YEARS` in `config/settings.py`.

**Closed** means the job disappeared from its source. Jobs from structured feeds close at once. Jobs read from plain web pages close after 48 hours unseen, because those pages are less reliable. A source that fails, or is read only partly, never closes anything.

## Add a company

Easiest: add a row to the **Companies** tab with the company name, careers URL and Active = Y. The next run detects the careers system by itself.

Permanent: add a line to `config/companies.csv` (`company,category,careers_url,ats,ats_url,region,active,note`). Leave `ats` and `ats_url` empty if you don't know them. `region` is `IN` for a firm whose unlabelled jobs are in India, otherwise `GL`. To check what will be found first:

```
python -m tools.probe https://example.com/careers
python main.py --dry-run --only "Example"
```

Job boards are listed in `config/boards.csv`.

## Run it yourself

```
uv venv --python 3.11 .venv            # or: py -3.11 -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python -m playwright install chromium
.venv/Scripts/python main.py --dry-run          # writes out/jobs.csv and out/report.json, not the Sheet
.venv/Scripts/python main.py                    # updates the Sheet
.venv/Scripts/python -m pytest -q
```

`--only NAME`, `--ats workday`, `--full` (ignore the hourly rotation) and `--no-browser` are also available. `.env` holds `GOOGLE_SHEET_ID`; `service_account.json` is the Google key. Both are ignored by git.

## Schedule

- **Main:** cron-job.org job "job-aggregator trigger" sends a `run-aggregator` event to GitHub every hour from 8:00 to 19:00 India time. The hours are set in `tools/setup_cron.py`. Check it with `python -m tools.setup_cron --status`; run the same command without `--status` to recreate it, for example after changing the GitHub token in `.env`.
- **Backup:** GitHub's own schedule at 8:50, 13:50 and 18:50 India time.
- **By hand:** `gh workflow run aggregate.yml`, or the "Run workflow" button.

Runs never overlap. Fetching stops after about eight minutes; anything unread is picked up first by the next run. Very large boards are read completely every six hours and newest-first in between. Pages that need a browser and showed nothing are re-read every six hours.

## Refresh the Workday employers from your PC

Workday refuses requests from GitHub's servers, so the hourly run cannot read the 73 employers on `myworkdayjobs.com` (BlackRock, PwC, S&P Global, Deutsche Bank and others). They answer normally from a home connection. A Windows Task Scheduler task on your PC, "Job Aggregator - Workday refresh", reads them daily at 13:15. The PC must be on, awake and signed in. If it was off or asleep, the task runs when it is next available, in a quiet part of the hour. The log is `out/workday_task.log`. To run it by hand, use this in the project folder:

```
.venv/Scripts/python main.py --ats workday --full --no-browser --budget 1500 --detail-budget 600
```

It takes 10 to 35 minutes. Run it before 7:20 or after 19:15. During the day, start it between minute 13 and minute 20 of the hour, so that it does not write to the Sheet at the same time as the hourly run (that could create duplicate rows). To change the time, open Task Scheduler, open the task and edit its trigger; choose a time between minute 13 and minute 20. Leave several hours between runs: Workday refused a second run 30 minutes after a large one.

Until you run it, those jobs stay Open in the Sheet with an old "Last seen" date. They are not closed by mistake, but closed jobs are not noticed either.

## Turn on Gmail job alerts (optional, off by default)

This reads job-alert emails from Naukri, LinkedIn and iimjobs. It never opens those websites. It was tested only with hand-written sample emails, so compare the first results with your real alerts.

1. Create job alerts on Naukri, LinkedIn and iimjobs that go to your Gmail.
2. In [Google Cloud Console](https://console.cloud.google.com/), use the project that owns the service account. Enable the **Gmail API**.
3. Set up the OAuth consent screen: type External, add yourself as a test user, then set publishing status to **In production**. While it is in "Testing", Google expires the permission after 7 days. You will see an "unverified app" warning, which is expected for your own app.
4. Create credentials: OAuth client ID, type **Desktop app**. Download the JSON as `client_secret.json` in this folder (it is ignored by git).
5. Run `python -m tools.gmail_auth` and approve read-only access in the browser. It writes `gmail_oauth.json` (also ignored).
6. Store it and switch the feature on:
   ```
   gh secret set GMAIL_OAUTH_JSON < gmail_oauth.json
   gh variable set GMAIL_ENABLED --body true
   ```

To switch it off: `gh variable set GMAIL_ENABLED --body false`.

## How it is built

`main.py` runs the pipeline in `core/pipeline.py`: read every source in parallel (one lane per website, at most one request a second each) with the matching module in `adapters/`; filter and tag with `normalize/`; merge duplicates with `dedupe/`; update the Sheet with `sheets/`. `detect/` recognises careers systems. Unknown sites go through JSON-LD, feeds and sitemaps, plain HTML, then a headless browser. `DECISIONS.md` explains the choices; `PROGRESS.md` has the current state.

To support a new careers system, add a class with `@register` in `adapters/`, a pattern in `detect/fingerprints.py`, and a recording with `python -m tools.record_fixtures`.

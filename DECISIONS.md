# Decisions

Choices made while building, with the reason for each. Newest at the bottom of each section.

## Politeness and access
- **User agent** is `FinanceJobsBot/1.0 (automated job-listing reader; ...)`. It says plainly that it is a bot. It leaves out your name, email and repo link, so that personal details are not sent to hundreds of sites.
- **1 request/second is counted per registrable domain**, so every `*.myworkdayjobs.com` tenant shares one budget. This is the strictest reading of the rule and is the main limit on run time.
- **robots.txt is enforced in code** for every request, including each request made inside the headless browser. A 4xx on robots.txt means "no rules"; a 5xx means "do not crawl" (RFC 9309).
- **A block is final.** If a site answers with 401/403, a CAPTCHA or a bot-challenge page, it goes to Needs Attention. The headless browser is used only for pages that need JavaScript, never to get round a block.
- **HTTP/1.1 only.** My first version had HTTP/2 switched on, and Workday answered some first requests with 429 even at under 1 request/second. With HTTP/1.1, same user agent and same rate, it answers normally. 429 responses are honoured: every request to that domain pauses for 75 seconds, then continues at half the speed. A second 429 ends all requests to that domain for the run, and the Needs Attention tab lists what was left out.
- **SmartRecruiters' JSON API, TurboHire, Getro's API, Workline and the older `careerN.successfactors.com` pages are disallowed by robots.txt**, so they are not called.

## Filtering
- **Remote jobs**: kept when unrestricted, or open to India/APAC/global/EMEA. Dropped when the posting ties them to another country ("Remote - US").
- **Blank locations**: treated as India for India-based firms; kept for global firms because it is unclear.
- **Generic titles** ("Analyst", "Associate", "Principal") are kept only at VC, PE, IB and asset-management firms, where they mean an investment role.
- **Sector words** (technology, IT, medical) next to a research title do not exclude it; "Software Engineer, Investment Banking" is excluded.

- **Retail lending is left out** (personal loans, cards, microfinance, collections), even when the title says "Portfolio Manager" or "Credit Analyst". Corporate and unlabelled credit analyst roles are kept.
- **Categories follow the title first**, then the type of firm. For example, "Associate" at a VC fund is tagged VC.

## Experience filter (added 30 December, at your request)
- **A job is kept only if its experience range contains 1, 2, 3, 4 or 5 years.** So 2-5, 4-7, 3+ and 5+ stay; 6+, 8-12 and "minimum 10" go. The range is `EXPERIENCE_YEARS` in `config/settings.py`.
- **When a posting states several requirements, the first one counts**, because later ones are usually sub-requirements ("10+ years, including 3 in M&A").
- **When nothing is stated**, the job stays and shows "Not stated", unless the title is clearly senior (Director, Vice President, Head, Partner, Principal, Senior Manager) or an internship or campus programme. AVP, Manager and Associate stay.
- **A new job waits until its description has been read**, so nothing is added on a guess. If a run is out of time, the next one reads it.
- **Filtered jobs are remembered** in the hidden "Filtered Out" tab for 30 days, so their descriptions are not fetched again every hour.
- **All earlier jobs were cleared** on 30 December before the refresh. No row had anything in My status or Notes.
- **Check Manually** lists companies with no readable jobs. The technical "Needs Attention" tab is hidden, not deleted, because the health check uses it.
- **Goldman Sachs** is read from its public Oracle job site, which has no robots.txt restrictions. Its other site, `higher.gs.com`, forbids robots and is not read.

## Data model
- **Job ID** is stored as `ats:board:id`, because plain IDs repeat between companies.
- **Same company + same normalised title + same city = one row**, as specified, even when the employer has several requisitions. All links are listed in Source.
- **Values are written to the Sheet as RAW**, so text scraped from a website can never run as a formula. Dates are written as real date values.
- **Closing jobs**: a job closes at once when it leaves a structured source (JSON feed) that was read completely. For scraped HTML pages it closes after 48 hours without a sighting, because a page redesign looks the same as a removed job. Nothing closes when a source failed or was only partly read.
- **Jobs unseen for 14 days close, but only if their source answered.** Some boards can only be read partly, so without this their old rows would stay open forever. If a source cannot be read at all, its jobs stay Open with an old Last seen date.
- **When a company's known careers system fails**, the fallbacks are still tried, but the company stays marked as failed unless they find jobs, and nothing is closed.
- **Today tab has no My status/Notes columns**, because it is rebuilt every run and anything typed there would be lost. Use All Jobs for those.

## Running
- **Run time.** Fetching stops after 8 minutes. Because all Workday employers share one domain and one request per second, large boards are read completely every 6 hours and newest-first in between. Whatever is not reached goes first next time. Including setup, runs take 8 to 10 minutes.
- **Headless-browser pages** that showed no jobs are re-read every 6 hours, not hourly.
- **Workday task.** A Windows task on your PC runs `tools/refresh_workday.ps1` daily at 13:15 (you asked for midday). Quarter past avoids the hourly run, and a late start waits for minute 15 so that two runs do not write to the Sheet together.
- **Trigger times.** cron-job.org fires hourly from 8:00 to 19:00 India time (changed from round the clock on 30 December, at your request). GitHub's backup runs at 8:50, 13:50 and 18:50. The two never overlap, because GitHub queues the second. Jobs posted overnight are picked up at 8:00.
- **Extra columns.** The Companies tab has four more columns than you asked for (all postings seen, last OK, last non-zero count, board URL). The health check needs them.
- **Company list.** `config/seeds.txt` is the raw list, `config/overrides.txt` holds manual corrections, and `config/companies.csv` is what the program reads.
- **Tests** use recorded responses, with recruiter email addresses and site keys replaced.

## Corrections worth knowing
- **Workday blocks GitHub's servers.** I first treated its 429 replies as a speed problem and added pauses and retries. That was wrong: they come within the first few requests at any speed, and in five GitHub runs only two reads of a `*.myworkdayjobs.com` employer succeeded. The same employers answer normally from this PC at 1 request/second. I did not try to get round this from GitHub (no proxies, no disguised client). The hourly run makes a couple of attempts, stops, and lists the unread employers in Needs Attention. Reading them needs `python main.py --ats workday` on your PC (see README).
- **Rows removed once.** After the first live runs I tightened the title filter and deleted 57 rows I had added earlier the same night that no longer matched (mostly personal-loan and credit-card "portfolio managers"). None had anything in My status or Notes. The program itself never deletes rows.
- **CFA Institute crawl delay.** Its robots.txt asks for one request per hour. While exploring, my client capped crawl delays at 10 seconds, so I sent that site about eight requests in a few minutes before I noticed. The cap is gone: crawl delays are now honoured in full, and this source is read with one request per run, at least an hour apart. It covers only the first page of its India search.
- **venturecapitalcareers.com** serves a bot challenge on its India page and disallows `?page=` in robots.txt. Only its open listing page (about 20 jobs, mostly US) is read.

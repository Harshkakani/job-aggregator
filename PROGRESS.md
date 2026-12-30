# Morning report - 30 December 2026

The aggregator is live. The Sheet holds **1,341 jobs (1,338 open)** from **616 active sources**: about 586 firms and 30 job boards. It updates every hour without your PC, **except for 73 Workday employers, which need your PC** (see the first item below).

## What you need to do

1. **Refresh the Workday employers from your PC, ideally daily.** Workday refuses GitHub's servers. This affects BlackRock, PwC, S&P Global, Deutsche Bank and 69 others, which supply about a quarter of the open jobs. Those jobs are in the Sheet from a run on this PC at 06:18 IST today, and they will go out of date until you run this in the project folder (11 minutes; start it between minute 5 and 35 of the hour):
   ```
   .venv/Scripts/python main.py --ats workday --full --no-browser --budget 900
   ```
   Windows Task Scheduler can do it daily. I did not set that up, because it changes your PC beyond what you asked for.
2. **Gmail alerts (optional).** Naukri, LinkedIn and iimjobs are covered only through their alert emails, and that is switched off until you give consent. The six steps are in README.md under "Turn on Gmail job alerts". It has been tested only on sample emails I wrote, so compare the first results with real alerts.
3. **Renew the GitHub token before 29 March 2027**, when it expires. Put the new one in `.env` and run `python -m tools.setup_cron`. Without it the hourly trigger stops and only the 6-hourly backup runs.
4. **Delete the empty "Sheet1" tab** if you don't want it. I left it alone.

## What works

- **Sheet:** all five tabs, with frozen headers, filters and real dates. The program never writes to "My status" or "Notes".
- **Hourly run:** one cron-job.org job, "job-aggregator trigger", at minute 50. Runs started by it have succeeded. GitHub's 6-hourly backup is configured, but I have not seen it fire yet.
- **Run time:** GitHub runs took between 3.5 and 9.5 minutes.
- **Duplicates:** none by job ID or link in the last check.
- **Tests:** 149 pass, here and on GitHub.
- **Health check:** flags any source or adapter that returns nothing after returning something before.

## Coverage

Counted from the live Sheet at 06:30 IST. Run `python -m tools.coverage` for current numbers.

| Job category | Open jobs |
|---|---|
| Other finance | 635 |
| Valuation & Advisory | 307 |
| IB | 148 |
| Equity Research | 134 |
| PE | 84 |
| VC | 30 |

| Group | Active | Read OK | With matching jobs |
|---|---|---|---|
| Domestic brokers & institutional equities | 78 | 63 | 22 |
| Research KPOs, ratings & data | 77 | 66 | 30 |
| VC funds | 73 | 50 | 8 |
| AMCs, PMS & family offices | 71 | 50 | 12 |
| Global bank & asset manager centres | 66 | 60 | 34 |
| Big 4 & mid-tier advisory, valuation, restructuring | 60 | 53 | 24 |
| PE funds active in India | 60 | 41 | 12 |
| IB boutiques & mid-market banks | 56 | 44 | 14 |
| Gulf & Singapore | 45 | 35 | 10 |
| Job boards | 30 | 26 | 19 |

| System | Sources | Open jobs |
|---|---|---|
| Workday | 77 | 327 |
| QuintEdge board | 1 | 268 |
| SuccessFactors | 10 | 176 |
| No known system (page read directly) | 384 | 138 |
| Oracle | 15 | 122 |
| Phenom | 4 | 47 |
| Consider boards | 13 | 42 |
| RippleHire | 6 | 41 |
| Greenhouse | 25 | 40 |
| Eightfold | 3 | 37 |
| Zoho Recruit | 14 | 32 |
| PeopleStrong | 3 | 28 |
| Darwinbox | 13 | 21 |
| Getro boards | 14 | 19 |
| Lever | 2 | 15 |
| Workable | 6 | 9 |
| Keka | 6 | 9 |
| Avature | 2 | 7 |
| Radancy | 2 | 4 |
| SmartRecruiters | 2 | 4 |
| Cornerstone | 2 | 1 |

One job can count under two systems. BambooHR, Freshteam, HiBob, JazzHR, Kula, Taleo, TurboHire, CFA Institute and venturecapitalcareers.com are set up but have no matching open jobs right now.

## What failed, and why

**128 sources failed** at their last read. Each is listed in Needs Attention with what was tried.

| Reason | Sources |
|---|---|
| Site blocks automated readers | 45 |
| Network errors: dead address, bad certificate or no answer | 36 |
| No careers page found | 27 |
| robots.txt forbids it (includes Goldman Sachs) | 15 |
| Page too slow | 3 |
| Other HTTP error | 2 |

Another **179 sources load but show no openings I could recognise**. Many are small funds that may have none, but some probably list jobs in a form the program misses. **8 sources** returned jobs earlier and nothing at the last read; Squarepoint Capital (82 before) and Clearwater Analytics (155 before) are worth a look first.

Known gaps:
- **VC coverage is thin:** 30 open jobs. Most Indian funds have no careers system, and Getro boards show only their top matches.
- **CFA Institute** now shows a bot challenge, and **venturecapitalcareers.com** exposes only about 20 mostly US jobs.
- **Unproven adapters:** Taleo and iCIMS have never read jobs from a real employer. Freshteam read one real page, which had no openings.
- **"Other finance" is broad.** You asked me to keep unclear titles, so expect some noise there.
- **Experience** is filled in for 829 of 1,341 jobs, and the posted date for 1,084. The rest did not state it, or it could not be read.

Three things I did that you should know about (details in DECISIONS.md): I sent the CFA Institute site about eight requests in a few minutes although it asks for one an hour; early GitHub runs kept asking Workday after it had refused; and I deleted 57 non-matching rows that I had added myself last night. The first two are fixed in the code.

## How to add a company

Add a row to the **Companies** tab with the company name, its careers page URL and Active = `Y`. The next run works out the careers system. To switch a company off, set Active to `N`. README.md explains the permanent way through `config/companies.csv`.

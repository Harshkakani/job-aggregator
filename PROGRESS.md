# Progress report - 30 December 2026 (midday update)

The Sheet was cleared and refilled from the 620 active sources, except that 31 Workday employers were not read: the refresh ran out of time, and Workday then refused a second attempt. A catch-up run is set for 18:15 today. Still to be read: Ankura, Apollo, Ares, BRG, Bain Capital, Baker Tilly, Blackstone, Brookfield, CDPQ, CPP Investments, Carlyle, Citi, Colliers, Cushman & Wakefield, Eastspring, FTI Consulting, Genpact, Houlihan Lokey, Invesco, JLL, Knight Frank India, Moelis, OTPP, Oaktree, PJT Partners, Piper Sandler, RSM US (USI), Raymond James, Rothschild & Co, Stout, UOB. It holds **840 open jobs**, all with an experience range that includes 1 to 5 years or with no experience stated.

## What changed today

- **Experience filter:** 292 jobs outside the 1 to 5 year range were left out. 381 of the 840 kept jobs state no experience and show "Not stated".
- **Schedule:** hourly from 8:00 to 19:00 India time, instead of round the clock. The GitHub backup runs at 8:50, 13:50 and 18:50.
- **Check Manually tab:** 273 companies the program got no jobs from. 209 of them loaded but showed no openings; some of those really have none.
- **Now read:** Goldman Sachs, Morningstar, Arcesium, Angel One, BDO RISE, Ambit, Brickwork, iRage, Endowus and Syfe. About 50 other addresses were corrected.
- **Alvarez & Marsal** worked in a test but showed a bot challenge in the full refresh, so it is in Check Manually.

## What you need to do

1. **Keep this PC on and awake at 13:15.** A Task Scheduler task, "Job Aggregator - Workday refresh", reads the 73 Workday employers then, because Workday refuses GitHub's servers. If the PC is off, the task runs later.
2. **Gmail alerts (optional).** They are the only route to Naukri, LinkedIn and iimjobs. The steps are in README.md under "Turn on Gmail job alerts". Tested only on sample emails.
3. **Renew the GitHub token before 29 March 2027.** Put the new one in `.env` and run `python -m tools.setup_cron`.

## Checks

- No duplicate job IDs, apply links, or company, title and city combinations.
- No kept job has a stated range outside 1 to 5 years.
- 178 tests pass. iCIMS and CFA Institute have never been recorded from a real response.

## Coverage

Counted from the live Sheet after the refresh. Run `python -m tools.coverage` for current numbers.

| Job category | Open jobs |
|---|---|
| Other finance | 412 |
| Valuation & Advisory | 178 |
| Equity Research | 107 |
| IB | 93 |
| PE | 36 |
| VC | 14 |

| System | Sources | Open jobs |
|---|---|---|
| quintedge | 1 | 232 |
| workday | 78 | 114 |
| oracle | 18 | 106 |
| generic | 378 | 89 |
| successfactors | 10 | 62 |
| phenom | 4 | 43 |
| zoho | 15 | 32 |
| greenhouse | 26 | 31 |
| consider | 13 | 28 |
| peoplestrong | 3 | 27 |
| eightfold | 3 | 27 |
| ripplehire | 6 | 21 |
| darwinbox | 13 | 18 |
| getro | 14 | 10 |
| lever | 2 | 7 |
| keka | 6 | 6 |
| workable | 6 | 4 |
| smartrecruiters | 2 | 3 |
| freshteam | 3 | 2 |
| radancy | 2 | 2 |
| cfa | 1 | 0 |
| kula | 1 | 0 |
| taleo | 1 | 0 |
| hibob | 2 | 0 |
| mynexthire | 1 | 0 |
| bamboohr | 1 | 0 |
| cornerstone | 2 | 0 |
| icims | 1 | 0 |
| avature | 2 | 0 |
| jazzhr | 1 | 0 |
| vccareers | 1 | 0 |
| turbohire | 3 | 0 |

| Company group | Active | Read OK | With matching jobs |
|---|---|---|---|
| Domestic brokers & institutional equities | 78 | 57 | 27 |
| Research KPOs, ratings & data | 78 | 68 | 35 |
| VC funds | 74 | 59 | 11 |
| AMCs, PMS & family offices | 71 | 50 | 16 |
| Global bank & asset manager centres | 66 | 62 | 39 |
| Big 4 & mid-tier advisory, valuation, restructuring | 61 | 42 | 24 |
| PE funds active in India | 60 | 41 | 13 |
| IB boutiques & mid-market banks | 56 | 44 | 16 |
| Gulf & Singapore | 46 | 35 | 13 |
| Job boards | 30 | 30 | 21 |

| Check Manually | Sources |
|---|---|
| No openings seen | 209 |
| Could not read | 57 |
| No careers page | 7 |

| Failure reason | Sources |
|---|---|
| blocked by site | 29 |
| network error | 24 |
| browser: timed out after 80s | 21 |
| robots.txt disallows | 15 |
| no careers page | 8 |
| timed out after 300s | 3 |
| browser: blocked by site | 1 |

## Known gaps

- **VC is thin.** Most Indian funds have no careers system.
- **"Other finance" is broad**, because unclear titles are kept.
- **QuintEdge** gives only the first part of each description, so many of its jobs show "Not stated".

## How to add a company

Add a row to the **Companies** tab with the company name, its careers page URL and Active = `Y`. The next run works out the careers system. To switch a company off, set Active to `N`. README.md explains the permanent way through `config/companies.csv`.

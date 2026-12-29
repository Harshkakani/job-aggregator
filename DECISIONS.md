# Decisions

Choices made while building, with the reason for each. Newest at the bottom of each section.

## Politeness and access
- **User agent** is `FinanceJobsBot/1.0 (automated job-listing reader; ...)`. It says plainly that it is a bot. It leaves out your name, email and repo link, so that personal details are not sent to hundreds of sites.
- **1 request/second is counted per registrable domain**, so every `*.myworkdayjobs.com` tenant shares one budget. This is the strictest reading of the rule and is the main limit on run time.
- **robots.txt is enforced in code** for every request, including each request made inside the headless browser. A 4xx on robots.txt means "no rules"; a 5xx means "do not crawl" (RFC 9309).
- **A block is final.** If a site answers with 401/403, a CAPTCHA or a bot-challenge page, it goes to Needs Attention. The headless browser is used only for pages that need JavaScript, never to get round a block.
- **HTTP/1.1 only.** My first version had HTTP/2 switched on, and Workday answered some first requests with 429 even at under 1 request/second. With HTTP/1.1, same user agent and same rate, it answers normally. 429 responses are still honoured (wait, retry twice, then stop).
- **SmartRecruiters' JSON API, TurboHire, Getro's API, Workable-style private APIs and the older `careerN.successfactors.com` pages are disallowed by robots.txt**, so they are not called.

## Filtering
- **Remote jobs**: kept when unrestricted, or open to India/APAC/global/EMEA. Dropped when the posting ties them to another country ("Remote - US").
- **Blank locations**: treated as India for India-based firms; kept for global firms because it is unclear.
- **Generic titles** ("Analyst", "Associate", "Principal") are kept only at VC, PE, IB and asset-management firms, where they mean an investment role.
- **Sector words** (technology, IT, medical) next to a research title do not exclude it; "Software Engineer, Investment Banking" is excluded.

## Data model
- **Job ID** is stored as `ats:board:id`, because plain IDs repeat between companies.
- **Same company + same normalised title + same city = one row**, as specified, even when the employer has several requisitions. All links are listed in Source.
- **Values are written to the Sheet as RAW**, so text scraped from a website can never run as a formula. Dates are written as real date values.
- **Closing jobs**: a job closes at once when it leaves a structured source (JSON feed) that was read completely. For scraped HTML pages it closes after 48 hours without a sighting, because a page redesign looks the same as a removed job. Nothing closes when a source failed or was only partly read.
- **Today tab has no My status/Notes columns**, because it is rebuilt every run and anything typed there would be lost. Use All Jobs for those.

## Corrections worth knowing
- **CFA Institute crawl delay.** Its robots.txt asks for one request per hour. While exploring, my client capped crawl delays at 10 seconds, so I sent that site about eight requests in a few minutes before I noticed. The cap is gone: crawl delays are now honoured in full, and this source is read with one request per run, at least an hour apart. It covers only the first page of its India search.
- **venturecapitalcareers.com** serves a bot challenge on its India page and disallows `?page=` in robots.txt. Only its open listing page (about 20 jobs, mostly US) is read.

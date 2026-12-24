# Two Cents for Alaska

Source for **twocentsforalaska.org**, a monthly read on Alaska's economy.

## How it fits together

```
site/                        ← everything the public sees (Cloudflare Pages serves this folder)
  index.html                 ← front page: Macro, then Slower-Moving Data, then Real-Time Pulse, built by build_pages.py
  <slug>/index.html …        ← one page per front-page box (built by build_pages.py; electricity/ is hand-written)
  js/ind.js                  ← fills live numbers and charts on those pages and the front-page tiles
  js/feed.js                 ← orders and lights the tiles in each front-page section per visitor (browser storage only):
                               new since last visit → past 7 days newest first → the rest by topic;
                               a tile fades once opened until its data changes again
  data/updates.json          ← when each tile's data last changed; kept by scripts/whats_new.py on every build
  sources/index.html         ← where each front-page number comes from; add an entry when a tile goes live
  calendar/index.html        ← release calendar: the big upcoming releases behind Slower-Moving Data (state GDP, home prices,
                               population and migration), next 12 months, nothing from the Pulse. Built by build_pages.py from
                               data/manual/calendar.json; add the next year's dates when BEA and FHFA post them in the fall
  calendar/releases.ics      ← the dated releases as a subscribable calendar feed
  gdp/index.html …           ← one folder per dashboard → twocentsforalaska.org/gdp/ (12 total)
  js/tc.js                   ← shared page code: loads data, draws simple charts, shows the AI summary
  js/read.js                 ← shows "The read" from data/summaries.json; the box stays hidden until a page has one
  data/<topic>.json          ← live series, written by the refresh job. Don't edit by hand.
  data/manual/<topic>.json   ← numbers from reports, surveys and budgets. Edit these by hand.
  data/summaries.json        ← AI-drafted "The read" for each page, written by a daily scheduled Claude session
  data/status.json           ← what each live source returned on the last run, and any problems
scripts/
  fetch_data.py              ← pulls live series (FRED, BLS, Alaska DOLWD, EIA) into site/data/
  write_summaries.py         ← gathers each page's material for "The read" and checks every number in a draft
  fetch_freight.py           ← collects carrier tariffs and fuel surcharges, logs every change, builds the freight index
  fetch_airfare.py           ← BTS airfares: quarterly average fares (TransStats) and monthly DB1C ticket files
  fetch_labor_market.py      ← labor market levels (BLS, FRED) and month-to-month flows estimated from Census CPS files
  fetch_nonresident.py       ← DOLWD worker residency data page: nonresident share of workers and wages
  build_pages.py             ← writes every box's page, the front-page matrix and /sources/ from the PAGES list
.github/workflows/
  refresh-data.yml           ← runs both scripts on the 2nd and 16th, and whenever scripts,
                               manual data or pages change; commits the results
  refresh-daily.yml          ← every morning: jobless claims, unemployment, pay and the labor market page; Cook Inlet gas storage and production (AOGCC)
                               and Anchorage degree days for the Railbelt natural gas page;
                               AMHS fleet status for the ferry page
  refresh-weekly.yml         ← Mondays: freight tariffs and fuel surcharges, BTS airfares, nonresident workers
  refresh-publications.yml   ← Tuesdays: annual and monthly publications behind pages that used to be
                               hand-kept (scripts/refresh_publications.py decides what's due)
```

The loop: **GitHub Action runs the scripts → new JSON committed → Cloudflare sees the push → site redeploys.**

## Where each page's numbers come from

| Page | Live (updates itself) | Hand-kept in `data/manual/` |
|---|---|---|
| GDP | BEA via FRED, all charts | — |
| Personal income | BEA state personal income, per capita, real income and regional price parities via FRED (`data/personal-income.json`); transfer receipts (incl. the PFD) worked out as personal income minus net earnings and dividends, interest and rent, since FRED has no state transfers series | — (disposable income, industry earnings and boroughs would need a BEA API key) |
| Cost of living | Urban Alaska CPI by category (BLS API) | Annual inflation (official annual averages) |
| Home prices | FHFA index and mortgage rate (FRED); new homes from the state housing survey (see New housing supply) | Anchorage prices and vacancy |
| Median rent | Alaska Rental Market Survey, every area, unit type and size since 2010 (DOLWD CSV, `scripts/fetch_rent.py` → `data/rent.json`); rent CPI (BLS) | Two-year 2BR table in `manual/housing.json`, used only if `rent.json` is missing |
| Population | Census population since 1970 (FRED) | Components of change, boroughs |
| Productivity | BLS state productivity, output, hours (FRED) | — (comparison tables are in the page) |
| Key sectors | Payroll jobs by industry (Alaska DOLWD) | Visitors, air cargo |
| Spending | Public and private payrolls (DOLWD) | State budget (UGF) and scale charts |
| State capacity | — | All charts, incl. the capital-asset running total |
| Energy | Average electricity price, all sectors plus commercial and residential (EIA API; front-page tile) | All charts |
| Connectivity | — | All charts |
| Education | — (no charts) | — |
| North Slope oil | ANS West Coast price and production logged daily from DNR (`fetch_oil.py`), WTI and Brent (FRED), Alaska production and ANS first purchase price (EIA API) | — |
| Jobless claims | Weekly UI claims (DOL via FRED), sector jobs (DOLWD) and weekly hours (BLS via FRED) | — |
| Visuals (`/visuals/`, in the top menu; no front-page tile): Alaska's labor market | People working, unemployed and not in the labor force, monthly (BLS API), seasonally adjusted payroll jobs (FRED), and how many people move between the groups: a 12-month average this site estimates from the Census Bureau's CPS public-use files (`fetch_labor_market.py` → `data/labor-market.json`, checked daily; method in the script's header). Also uses `claims.json` and `labor.json`, now refreshed daily | — |
| Visuals (`/visuals/`): federal money | Federal awards per resident, Alaska and the U.S., from USAspending's state totals (`scripts/fetch_federal.py` → `data/federal-awards.json`, checked weekly; moves to a new federal fiscal year each April) | State money from oil, the Permanent Fund draw and the federal government by fiscal year (`manual/state-funding.json`; sources are listed in the file). Add a year when the state's audited annual report and the fall Revenue Sources Book are out |
| Port of Alaska tonnage | Found and read weekly by `fetch_port.py`: newest ten-year dock tonnage report (annual), Port Commission packets and the city's quarterly PVR reports (year to date by commodity) → `data/port.json` | Older years, Army Corps history and modernization facts (`manual/port-tonnage.json`) |
| Alaska Marine Highway System | Fleet status and service notices, checked daily (`fetch_amhs.py` → `data/amhs-fleet.json`); traffic by year and region, and port departures, from each new Annual Traffic Volume Report (`fetch_amhs_traffic.py` → `manual/amhs.json`) | — (an issue opens if a new report's port departures tables don't add up) |
| Weather and port disruptions | NWS alerts live in the browser (`js/alerts.js`) and a daily count (`fetch_alerts.py`); rules in `manual/disruption-rules.json` | Port, road and barge notices (`manual/disruption-notices.json`) |
| Freight rate index | Carrier tariffs and fuel surcharges (TOTE, Alaska Railroad, Carlile, Northern Air Cargo, Everts, Alaska Air Cargo), USPS bypass price, BLS freight PPIs and West Coast diesel (FRED) | TOTE rate increases, Port of Alaska surcharge, index weights and base month (`manual/freight.json`) |
| Anchorage airfare | BTS average fares by origin airport, yearly since 2010 and the latest quarter (TransStats; new quarter about three months after it ends), and the site's own monthly averages and nonstop Anchorage–Seattle fares from BTS's DB1C ticket files (monthly since July 2025, about 2.5 months' lag). `data/airfare.json`, weekly via `fetch_airfare.py` | — |
| Nonresident worker share | Share of workers and wages going to nonresidents since 2006, yearly totals and 11 industry groups, from DOLWD's worker residency data page (new edition each late January or February). `data/nonresident-workers.json`, weekly via `fetch_nonresident.py` | Detailed industry and area tables, fishing harvest estimate and working-age population from the PDF report (same file; the weekly run warns when they fall behind) |
| New housing supply | New homes by borough and census area since 2009 from DOLWD's yearly Alaska Housing Unit Survey, which covers areas with and without building permits (`scripts/fetch_new_units.py` → `data/new-housing-units.json`; picks up each new year on its own). Rates use population from FRED; the U.S. comparison is homes completed (Census via FRED) | The newest year, from Alaska Economic Trends, while the state's online table is still blank (`manual/new-housing.json`; ignored once the table has that year). Area rates use the borough populations in `manual/population.json` |
| Rent and childcare for young workers | One-bedroom rent (`data/rent.json`) and average pay (`data/qcew.json`) | Toddler care prices (`manual/young-worker.json`) |

### Publication checks (formerly hand-kept pages)

`refresh-publications.yml` runs `scripts/refresh_publications.py` every Tuesday. Each source is checked weekly in the months a new edition usually appears and on the first Tuesday of other months:

| Page | Source | Publishes | Checked |
|---|---|---|---|
| ANC air cargo | AIAS Monthly Air Service Dashboard: cargo landings and landed weight, ANC and FAI (`fetch_air_cargo.py monthly` → `data/aias-cargo.json`) | Monthly, ~2–3 months behind | Weekly |
| ANC air cargo | AIAS half-year reports: ANC and FAI tonnage (`halfyear`) | Twice a year | Weekly |
| ANC air cargo | FAA all-cargo landed weight (`faa`) | Preliminary June, final late Aug–Sep | Weekly Jun–Oct |
| ANC air cargo | ACI cargo rankings via Wikipedia (`aci`) | Preliminary April, final mid-year | Weekly Apr–Aug |
| Alaska Marine Highway System | Annual Traffic Volume Report (`fetch_amhs_traffic.py`) | Yearly, spring | Weekly Mar–Aug |
| Alaska Railroad freight | Annual report (revenue) and freight fact sheet (tons by type, railcars) (`fetch_railroad_annual.py`) | Yearly, about April | Weekly Mar–Jun |
| Railbelt natural gas | Enstar Gas Cost Adjustment from its Rates & Regulatory page (`fetch_enstar_gca.py`) | Filed May, effective July 1 | Weekly Apr–Aug |
| Rent and childcare for young workers | Child Care Market Price Survey, watch only (`watch_childcare.py`) | Every 2–3 years | Monthly |
| Grocery basket | Urban Alaska food CPI (`fetch_data.py cost-of-living`) | Monthly, mid-month | Tuesdays from the 9th to the 22nd |

A fetcher writes new figures only when the years that overlap with the file agree. When it finds a new edition it can't read, it adds an entry to `site/data/needs-review.json` and the workflow opens a GitHub issue ("Data update needed: ...") with the link. Every fetcher can read saved copies for testing: `PUB_LOCAL=<folder> python3 scripts/fetch_amhs_traffic.py`.

Payroll jobs come from DOLWD's own CSV, not FRED: for recent months the federal (BLS) numbers on FRED differ from DOLWD's monthly estimates, and DOLWD's are the ones Alaska news reports.

Indicator tiles, section intros and the front page are still written in the HTML. Labels that name the latest month (as-of lines, table headers, a few intros) update with the data.

## One-time setup (about 20 minutes)

### 1. GitHub
1. Sign in at github.com and click **New repository**. Name: `twocentsforalaska`. Public is fine (the data is all public). Don't add a README.
2. On the empty repo page, click **uploading an existing file** and drag in the *contents* of this folder (including the hidden `.github` folder — on a Mac press ⌘⇧. in Finder to show it). Commit.
   - Or from a terminal in this folder:
     ```
     git init && git add . && git commit -m "Initial site"
     git branch -M main
     git remote add origin https://github.com/YOUR-USERNAME/twocentsforalaska.git
     git push -u origin main
     ```
3. Repo **Settings → Actions → General → Workflow permissions** → choose **Read and write permissions** → Save. (Lets the refresh job commit data.)

### 2. Cloudflare Pages
1. Cloudflare dashboard → **Workers & Pages → Create → Pages → Connect to Git**. Authorize GitHub and pick `twocentsforalaska`.
2. Build settings:
   - Framework preset: **None**
   - Build command: *(leave blank)*
   - Build output directory: **`site`**
3. Save and Deploy. You'll get a `*.pages.dev` URL in about a minute — check it.
4. In the Pages project → **Custom domains → Set up a custom domain** → `twocentsforalaska.org`. Because the domain is already in your Cloudflare account, it adds the DNS record for you. Add `www.twocentsforalaska.org` too.

### 3. Test the data job
GitHub repo → **Actions → Refresh data → Run workflow**. In a minute or two you should see a green check and a "Data refresh" commit if anything changed. Cloudflare redeploys automatically.


### 4. AI summaries ("The read")
Each page has a "The read" box under its title, filled from `site/data/summaries.json` and hidden until the page has a paragraph.

**How they're written:** a scheduled Claude session runs every morning, after the daily refresh. It needs no API key; it runs on the Claude plan. It does three things:
1. `python3 scripts/write_summaries.py --todo /tmp/reads` writes the material for each page whose numbers changed since its last paragraph (at most once a day per page), plus `INSTRUCTIONS.md` with the writing rules.
2. For each page Claude writes a paragraph, then `python3 scripts/write_summaries.py --save <slug> /tmp/reads/<slug>.draft` checks it and saves it.
3. It commits `site/data/summaries.json` and pushes; Cloudflare redeploys.

**How it stays honest:** the material is what the page shows, with the live headline numbers filled in exactly as the browser fills them, plus a digest of every live series the page draws on (latest, previous, a year earlier, with changes already worked out) and the page's small hand-kept file. `--save` refuses a paragraph containing any number that isn't in that material, exactly or rounded. Pages still marked "data in development" are skipped.

**Optional, Claude API:** if you add an `ANTHROPIC_API_KEY` repository secret (Claude Console, platform.claude.com, prepaid credit), the refresh workflow drafts the paragraphs itself with the same material and check. Default model `claude-opus-5-5`; set a repository *variable* named `SUMMARY_MODEL` to use another. Without the key that step does nothing.

To see what a page's material looks like: `python3 scripts/write_summaries.py --dry-run gdp`.

### 4b. Daily email brief
Each morning, right after writing "The read", the same scheduled Claude session writes a short email on what new information came in since the last one.

1. `python3 scripts/write_brief.py --todo /tmp/brief` gathers every figure first seen since the last brief (with its page's summary and live data), plus a one-line snapshot of every other tile, and the writing rules.
2. Claude writes the email to `/tmp/brief/brief.md`; `python3 scripts/write_brief.py --save /tmp/brief/brief.md` checks every number against that material, the same way as "The read", and saves `briefs/YYYY-MM-DD.md`.
3. It commits the brief and pushes. The **Send daily brief** workflow (`.github/workflows/send-brief.yml`) emails it with `scripts/send_brief.py` through [Buttondown](https://buttondown.com).

**Who gets it.** For now only you: the workflow creates a Buttondown *draft* and test-sends it to the address in the `BRIEF_TO` secret. Nothing reaches subscribers. To publish one, open the draft in Buttondown and press Send. When you want every morning's brief to go straight to subscribers without review, add a repository *variable* `BRIEF_MODE` = `send`.

**Setup (about 5 minutes).** Make a free Buttondown account, copy the API key from Settings → API, and add two repository secrets: `BUTTONDOWN_API_KEY` and `BRIEF_TO` (your email). Without the key the brief is still saved in `briefs/` but not emailed. To resend one: Actions → Send daily brief → Run workflow, with the file name.

Note: the repo is public, so saved briefs in `briefs/` can be read on GitHub, though they aren't on the site.

### 5. EIA key (needed for the electricity tile, about 2 minutes)
The front page's Electricity tile shows Alaska's average electricity price (all sectors) and its change from a year earlier, from EIA's monthly retail sales data. EIA's API needs a free key.
1. Register at **eia.gov/opendata/register.php**. The key arrives by email.
2. GitHub repo → **Settings → Secrets and variables → Actions → New repository secret**. Name: `EIA_API_KEY`. Paste the key. Save.
3. **Actions → Refresh data → Run workflow.** `site/data/energy.json` appears and the tile fills in. Until then the tile shows "—" and the rest of the run is unaffected.

### 6. BLS key (optional)
The CPI detail comes from the BLS API, which works without a key but allows only 25 requests a day per network, shared with everyone on GitHub's servers. If `status.json` ever shows a BLS limit message, register for a free key at data.bls.gov/registrationEngine and add it as a secret named `BLS_API_KEY`. A failed BLS fetch keeps the previous data and only fails the run once that data is 75 days old.

## Front page: Real-Time Pulse and Slower-Moving Data

The front page has two sections, and how often a tile's headline figure is published decides which one it sits in:

- **Real-Time Pulse** — published daily, weekly, monthly or every two months (oil, weather alerts, jobless claims, payroll jobs, prices).
- **Slower-Moving Data** — published quarterly, twice a year, yearly or irregularly (firm dynamics, migration, annual tonnage, the rent survey), followed by the Macro panels (GDP and the current account).

Every tile, and both Macro panels, show three tags: **Period** (the exact span the number covers, e.g. *12 months to Oct 2026*, *Week ending Nov 28, 2026*, *FY2026 (Jul 2025–Jun 2026)*), **Updates** (how often it's published) and **Source**. They come from the tile's entry in `PAGES`:

```python
tile=tile({...main spec...}, {...change spec...}, unit="nonfarm payroll jobs",
          period="{date}", cadence="Monthly", source="Alaska DOLWD")
```

- `cadence` must be one of `PULSE_CADENCES` or `BENCH_CADENCES` in `build_pages.py`; that choice places the tile.
- A live tile's `period` can use `{date}`, `{year}` and `{prev_year}`, filled from its main series at build time and again in the browser (`ind.js`), so it always matches the number shown. A hand-kept tile's `period` is written out from its data (`f"Jan–Dec {year}"`).
- `track` (optional) lists the `whats_new.py` items that count as new data for the tile, so its "Updated" label and takeaway describe the same figure as its Period tag. Without it, any item on the tile's page counts.
- **The build stops** if a front-page tile is missing any of the three tags or uses a cadence outside the list, and says which tile.

## Box pages

Every box on the front page links to its own page. They are built from the `PAGES` list in `scripts/build_pages.py`: title, intro, headline numbers, charts, tables, notes and sources. To change a page, edit its entry there and run `python3 scripts/build_pages.py` (the refresh job also runs it). Numbers from live data files are filled in by `site/js/ind.js` in the browser; tables and bars from hand-kept files are written at build time. Each page shows a status badge: live, partly live, updated by hand, or in development.

### Current account

The Current account page is one estimate for one calendar year, kept in `site/data/manual/current-account.json` in millions of dollars. Each line has a value, a low and a high (low is always worse for Alaska's balance, and money out is negative), a confidence grade, how it was estimated and its source. `build_pages.py` adds the lines up, combines the ranges (root of the sum of squares) and groups the lines into the page's bars; the page and the front-page panel both follow. The file also holds the cross-check (saving minus investment) and the balance under three ways of counting Permanent Fund income.

Nothing on this page updates automatically. The figures come from a separate workbook, and mixing in newer data line by line would leave the total and its cross-check out of step. To move to a new year, replace the file's numbers from a new workbook, then reread the page's text: a few figures in "What could change the answer" and the data notes are typed in `current_account_page()`.

### Freight rate index

`scripts/fetch_freight.py` reads each carrier's published rates and fuel surcharges and saves every value it sees, with the date it took effect, to `site/data/freight-observations.json`. That log is never overwritten, so the index can always be rebuilt and checked. From the log it builds `site/data/freight.json`: the monthly index (base month = 100), its gateway and last-mile parts, a Lower 48 benchmark from BLS producer price indexes, fuel-surcharge history and hub air rates.

- Runs weekly (Mondays) and in the twice-monthly refresh. Needs `pypdf`, which the workflows install.
- **When TOTE announces a rate increase** (usually October, effective early November) or the Port of Alaska sets next year's surcharge, add a row to `site/data/manual/freight.json`. The collector picks up TOTE's new tariff on its own; the manual rows carry rates back in time.
- **Past rates:** Actions → *Freight backfill* → Run workflow reads archived copies of the Northern Air Cargo and Everts rate pages from the Wayback Machine. It's slow (20–40 minutes) and only adds what's missing, so run it rarely.
- To rebuild the index from the log without fetching (after changing weights, say): `python3 scripts/fetch_freight.py --rebuild`.

## Day-to-day

- **Update a hand-kept number:** edit `site/data/manual/<topic>.json` on GitHub (the pencil icon works fine from an iPad), commit. The chart redraws within a couple of minutes, and the summary is redrafted the next morning. Each file says where its numbers come from and when they next update.
- **Edit a page:** change the HTML in `site/<topic>/index.html`, commit. Live in about a minute.
- **Check the data:** `site/data/status.json` lists the latest date for every live series and any problems from the last run. A failed run also shows a red X on the Actions tab, and GitHub emails you.
- **Preview locally:** `cd site && python3 -m http.server`, then open http://localhost:8000. (Opening files by double-clicking works too, but charts fall back to built-in snapshots.)
- **Monthly issue:** update the front page lead story, briefs, "Latest" column and calendar in `site/index.html`.

## Adding a live series

1. Add it to `DASHBOARDS` in `scripts/fetch_data.py` (FRED ID, BLS ID, or DOLWD industry name). Mark it `optional=True` if you're not sure the ID exists; a missing optional series only warns.
2. Push. The workflow runs on script changes and writes `site/data/<topic>.json`.
3. In that page's `<script>`, read it from `TC.load()` (see any dashboard for the pattern) and keep a snapshot as the fallback.

## Not done yet
- Indicator tiles and section intros are still hand-written, so between your edits they can show an earlier month than the charts below them. The AI summary uses the newest figures and names their month.
- The front page doesn't read the data files yet.

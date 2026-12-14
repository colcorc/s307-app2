# Coincidence Court · Outage Watchdog (prototype)

S307 final-exam case study, case 2: the November 2026 technology outages.

> **Pundits argue yes or no. We built a court that rules on evidence, and it
> reopens the case every time a new outage files in.**

Between Nov 12 and 17, 2026, eight major U.S. outages hit in six days: Microsoft 365,
the FAA, Workday, JPMorgan Chase, United Airlines, a wave of five banks, the NSA's
NSANet and Apple. Officials called them unrelated; others blamed a "patch surge" of
AI-discovered vulnerabilities. A watchdog group with no inside access has only public
statements and public feeds. Coincidence Court puts every cluster of outages on trial
and gives one of four verdicts, with the evidence and p-values behind each:

| Verdict | Meaning |
|---|---|
| **Coincidence** | The timing is consistent with the normal background outage rate. |
| **Common Cause** | The organizations share an upstream vendor (cloud, CDN, payment rail, telecom, software) more often than chance predicts. |
| **Common Pressure** | The outages followed changes (patches, updates, config pushes) more often than the historical change-failure rate predicts. |
| **Unexplained Cluster** | The timing is not chance, but neither explanation fits yet; the app lists what data to collect next. |

On the seeded data the court rules the **full week = Common Pressure** (5 of 7 independent
outages followed a change within 72 hours vs ~2.2 expected, p = 0.034, with one KEV-listed
CVE shared by three of them) and the **Nov 16 bank wave = Common Cause** (all six banks on
the Zelle rail, p = 0.007 after Bonferroni).

## Pages

| Page | What it does |
|---|---|
| **Dashboard** `/` | KPI tiles (outages vs baseline, open verdict, "1 in N" timing odds, share preceded by a change, last feed sync), a timeline of the week (size = impact, color = cause, lines = cascades), live-feed panel, the docket. |
| **Court** `/court`, `/court/<id>` | Create a case from a date window (auto-fills outages, editable by checkbox) or open one. The case page has the verdict banner, four evidence cards (Timing, Shared Vendor, Trigger, Fingerprint) with "Show the math", **Re-try the case**, and the verdict history. |
| **Add Outage** `/add-outage` | Intake form with the **AI clerk**: paste a public statement and it pre-fills cause, cyber flag, change type, vendors, CVEs and severity for review. |
| **Methods** `/methods?case=<id>` | One card per test: the question, a variables table with live values, the formula (KaTeX), a worked example, the p-value reading, and limitations. |
| **Reports** `/reports` | 6+ analytical SQL queries (window functions, recursive CTE, GROUP BY/HAVING, CASE) with "why the watchdog cares" captions. |
| **Patch Weather** `/weather` | Outage-risk forecast for next week from CVE and CISA KEV volume. |
| **Blast Radius** `/blast` | Pick a vendor: every downstream organization (recursive CTE), a network graph, and "if this vendor failed today, N organizations and ~X people are exposed". |
| **Fingerprint** `/fingerprint` | 0–100 Relatedness Index for any set of outages, scored against the historical library with a permutation test; similarity heat map; closest precedents. |
| **Live feeds** `/sync` (Data menu) | Pull CISA KEV, NVD, Cloudflare Radar and a Statuspage feed; every attempt is logged in `feed_pulls`. |
| **Data** menu | Generic list/add/edit/delete pages for all 15 tables (`tables.py` + `crud.py`). |

## How the statistics work (`stats.py`, standard library only)

All numbers are computed in Python/SQL. The language model only explains them.

1. **Impact score**: `0.35·z(log people) + 0.20·z(log revenue) + 0.15·z(log customers) + 0.20·sector criticality + 0.10·z(duration)`, with z-scores against the historical library (in the view `v_outage_enriched`; weights adjustable on /methods).
2. **Timing (Poisson)**: λ = historical outages at severity ≥ s ÷ library days × window days; p = P(X ≥ k). Shown for all outages on trial (the verdict gate: a cascade is still an organization going down) and for independent outages only (the stricter check), plus a gap test.
3. **Shared vendor (binomial + Bonferroni)**: for each vendor reached by the case's organizations through `v_shared_upstream` (recursive), p = P(X ≥ k), X ~ Binomial(n, market share); corrected by the number of vendors tested.
4. **Trigger (binomial)**: of n independent outages, m followed a change for that org within 72 h; p = P(X ≥ m), X ~ Binomial(n, r) with r = the historical change-failure rate (`baselines`). Also reports any CVE in changes at ≥ 2 case organizations and the share of rushed changes.
5. **Fingerprint (permutation)**: each outage becomes a 24-number vector (impact, people, duration, hour of day, sector, cause, preceded-by-change). Cohesion = mean pairwise cosine similarity; the null is 10,000 random same-size sets from the library (fixed seed 307); Relatedness Index = 100 × percentile.
6. **Verdict rule (α = 0.05)**: timing p ≥ α → Coincidence; else vendor p < α → Common Cause; else trigger p < α → Common Pressure; else Unexplained Cluster. **Fisher's combined p** (χ² with 2k df, closed form for even df) summarizes "how connected".
7. **Patch Weather**: Pearson r of weekly CVE/KEV counts vs major outages at lags 0–3 (permutation p), a least-squares line for next week's outages, and a Poisson P(≥ 2 major outages) mapped to Low / Moderate / High / Severe.

Tests: `python -m unittest discover -s tests` checks the math against hand-computed
values (e.g. P(X ≥ 8 | λ = 0.4) ≈ 1.14e-8, P(X ≥ 5 | n = 7, r = 0.30) ≈ 0.029).

## Database (Mermaid ERD)

```mermaid
erDiagram
    sectors ||--o{ organizations : "classifies"
    sectors |o--o{ baselines : "per-sector rate"
    organizations ||--o{ outages : "goes down"
    organizations ||--o{ dependencies : "depends on"
    vendors ||--o{ dependencies : "is used by"
    vendors ||--o{ vendor_dependencies : "depends on"
    vendors ||--o{ vendor_dependencies : "is used by"
    outages |o--o{ outages : "cascade of"
    organizations ||--o{ change_events : "makes"
    cves |o--o{ change_events : "patched by"
    cases ||--o{ case_outages : "puts on trial"
    outages ||--o{ case_outages : "is tried in"
    cases ||--o{ verdicts : "is ruled"
    vendors |o--o{ verdicts : "top vendor"
    cves |o--o{ verdicts : "top CVE"

    sectors { int sector_id PK
              string name
              numeric criticality_weight }
    organizations { int org_id PK
                    string name
                    int sector_id FK
                    numeric revenue_usd_b
                    numeric customers_m
                    bool is_critical_infra }
    vendors { int vendor_id PK
              string name
              string vendor_type
              numeric market_share }
    dependencies { int dependency_id PK
                   int org_id FK
                   int vendor_id FK
                   string criticality
                   string source_type }
    vendor_dependencies { int vendor_dependency_id PK
                          int vendor_id FK
                          int depends_on_vendor_id FK }
    outages { int outage_id PK
              int org_id FK
              timestamptz start_ts
              timestamptz end_ts
              bigint people_affected
              int severity
              string cause_category
              bool cyber_confirmed
              int cascade_of_outage_id FK
              string source_type
              bool is_historical }
    cves { int cve_row_id PK
           string cve_code UK
           date published_date
           numeric cvss
           bool ai_discovered
           bool kev_listed }
    change_events { int change_id PK
                    int org_id FK
                    timestamptz change_ts
                    string change_type
                    int cve_row_id FK
                    bool rushed }
    weekly_signals { int signal_id PK
                     date week_start UK
                     int cve_count
                     int kev_additions
                     int major_outages }
    baselines { int baseline_id PK
                int sector_id FK
                int min_severity
                numeric outages_per_30d
                numeric change_failure_rate }
    cases { int case_id PK
            string title UK
            date window_start
            date window_end
            int min_severity
            string status }
    case_outages { int case_outage_id PK
                   int case_id FK
                   int outage_id FK }
    verdicts { int verdict_id PK
               int case_id FK
               string ruling
               float p_timing
               float p_shared_vendor
               int top_vendor_id FK
               float p_trigger
               int top_cve_row_id FK
               numeric relatedness_index
               string generated_by }
    external_incidents { int incident_id PK
                         string source
                         string external_id
                         string title }
    feed_pulls { int pull_id PK
                 string source
                 bool ok
                 int rows_added }
```

Views (the analytics core): **`v_outage_enriched`** (duration, z-scores, impact score,
`LAG` gap to the previous independent outage, `preceded_by_change` via a lateral join),
**`v_independent_outages`** (cascades removed), **`v_shared_upstream`** (recursive CTE:
every vendor each organization reaches, with hop count).

Design changes from the brief: `cves` and `case_outages` use serial keys (the generic
CRUD engine needs one integer key) with the natural keys kept UNIQUE; `outages` and
`cves` carry `source_type`; `external_incidents` stores feed items; `baselines` stores
its period so rates come from the data.

## Data sources and the "Illustrative vs Reported" policy

Every outage, dependency, change event and CVE has `source_type`:

- **Reported**: from public reporting. The Nov 2026 outages follow the Wikipedia article
  "November 2026 technology outages" and the sources it cites (NBC News, People, AP,
  CNN, CBS News, Reuters; each row's `source_url`). People-affected figures are
  **estimates**. Historical outages (Fastly 2021, Meta 2021, AWS 2021/2025, Cloudflare
  2022/2025, Rogers 2022, Southwest 2022, FAA NOTAM 2023, Microsoft 2023/2024/2025, Change
  Healthcare 2024, AT&T 2024, CDK Global 2024, CrowdStrike 2024, Google Cloud 2025) use
  approximate public figures from their post-incident reports. Four CVEs are real
  (Log4Shell, Citrix Bleed, PAN-OS, regreSSHion).
- **Illustrative**: modeled, not reported. Most vendor dependencies and market shares,
  most change-event timings, the 2026 CVE ids, the weekly CVE/outage series (scaled to
  the NVD totals cited in the case brief: ~100,117 CVEs Jan 1–Nov 18 2026 vs 41,766 in
  2025), and 150 background outages owned by clearly fictional
  `Composite · <sector> (illustrative)` organizations, which give the library a realistic
  background rate (~2 major outages per 30 days) without inventing outages for real
  companies. Linking the five bank outages to Chase as cascades is also Illustrative.
- Live feeds: CISA KEV (no key), NVD CVE API 2.0 (optional key), Cloudflare Radar outage
  annotations (free token), one Atlassian Statuspage feed.

Organization names identify the public outages only; the app is not affiliated with or
endorsed by any company or agency named.

## Run it

1. `python -m venv .venv`, then `.venv\Scripts\activate` (Mac: `source .venv/bin/activate`),
   then `pip install -r requirements.txt`.
2. Copy `.env.example` to `.env`; set `DATABASE_URL` (Supabase **Session pooler** URI,
   no `[ ]` around the password) and `SECRET_KEY`.
3. In the Supabase SQL Editor run all of `schema.sql`, then all of `seed.sql`. The last
   result lists row counts (outages 182, verdicts 11, ...). Rerun `seed.sql` any time to
   reset the demo data.
4. `python check_env.py` (every line OK), then `python app.py` and open http://127.0.0.1:5000.

### Environment variables

| Variable | Required | Purpose |
|---|---|---|
| `DATABASE_URL` | yes | Supabase Session pooler connection string |
| `SECRET_KEY` | yes | signs Flask's flash cookies (Render generates one) |
| `OPENAI_API_KEY` | no | AI clerk and verdict explanations; blank = keyword rules and templates |
| `OPENAI_MODEL` | no | default `gpt-6.1-terra` |
| `NVD_API_KEY` | no | raises the NVD rate limit on /sync |
| `CLOUDFLARE_API_TOKEN` | no | enables Cloudflare Radar on /sync |

The app works fully with none of the optional ones set.

### Deploy (Render)

`render.yaml` is a Blueprint: Render asks for `DATABASE_URL`, generates `SECRET_KEY`,
and lists the optional variables (leave them blank or fill them in under the service's
Environment tab). Health checks: `/healthz` (no database) and `/health/db`.

## Files

| File | Role |
|---|---|
| `app.py` | dashboard, generic CRUD routes, filters, Blueprint registration, health checks |
| `modules/*.py` | one Flask Blueprint per feature (court, methods, intake, reports, weather, sync, blast, fingerprint) |
| `evidence.py` | loads a case from Postgres and runs the tests (shared by every module) |
| `stats.py` | the math, standard library only |
| `ai.py` | AI clerk + verdict explanations with offline fallbacks |
| `tables.py` / `crud.py` | the generic CRUD engine (edit `TABLES`, not the engine) |
| `db.py` | request-scoped psycopg connection (unchanged from the starter) |
| `schema.sql` / `seed.sql` | tables, views, demo data |
| `tests/test_stats.py` | unit tests for the math |
| `docs/CONTRACT.md` | the shared contract the modules were built against |

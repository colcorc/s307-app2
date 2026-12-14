# Coincidence Court: shared contract (read this first)

Every Phase 1 worker builds against this file. **Only create or edit the files
you own** (section 9). If you need a change to a shared file (`schema.sql`,
`seed.sql`, `stats.py`, `evidence.py`, `ai.py`, `app.py`, `tables.py`,
`templates/base.html`, `templates/index.html`, `public/static/style.css`), do not
make it: put it in your final report as a request and the lead applies it.

## 1. Stack rules (class requirements)

- Python 3.13 (3.11 locally), Flask 3, **psycopg 3 with plain parameterized SQL
  (`%s`)**. No ORM, no SQLAlchemy, no `supabase` package. **Never edit `db.py`.**
- Statistics: standard library only (`math`, `random`, `statistics`). No numpy,
  scipy or pandas.
- HTTP (sync worker): `urllib.request` from the standard library, 10 s timeout.
  No `requests`.
- Charts: Chart.js 4 is already loaded globally by `base.html` (not deferred).
  Write page scripts in `{% block scripts %}`. Extra CDN libraries (KaTeX,
  vis-network, ...) go in `{% block head %}` of your own templates.
- Pass data to JS with `{{ data|tojson }}`, after `evidence.json_safe(...)`
  (Decimal → float, date → ISO string). Do **not** pass Decimal or date objects.
- Get a connection with `conn = db.get_db()` (request-scoped). Call
  `conn.commit()` after writes; `conn.rollback()` after a caught DB error.
- Never crash a page: missing data → a friendly empty state.
- The app must work with **no optional env vars** (`OPENAI_API_KEY`,
  `OPENAI_MODEL`, `NVD_API_KEY`, `CLOUDFLARE_API_TOKEN`).
- Render cuts requests off at 30 s: at most one LLM call per request, and at
  most one external feed per button click.

## 2. Blueprints

Each module is `modules/<name>.py` defining `bp = Blueprint("<name>", __name__)`
(no url_prefix; write full paths). Templates go in `templates/<name>/` and
render with `render_template("<name>/page.html", ...)`; they all
`{% extends "base.html" %}`. `app.py` registers each Blueprint inside
try/except, and the nav shows its link only if it registered.

These endpoints are **fixed** (other code links to them; keep the names and
the `row_id` argument):

| Endpoint | Path | Notes |
|---|---|---|
| `court.index` | `/court` (GET list + create form, POST create) | |
| `court.case_detail` | `/court/<int:row_id>` | hero page; `tables.py` links cases here |
| `court.retry` | `/court/<int:row_id>/retry` (POST) | recompute + insert verdict |
| `methods.index` | `/methods?case=<id>` | "Show the math" target |
| `intake.index` | `/add-outage` (GET/POST) | |
| `reports.index` | `/reports` | |
| `weather.index` | `/weather` | |
| `sync.index` | `/sync` (GET; POST buttons may use their own routes) | |
| `blast.index` | `/blast` | |
| `blast.vendor_detail` | `/blast/vendor/<int:row_id>` | `tables.py` links vendors here |
| `fingerprint.index` | `/fingerprint?ids=1,2,3` or `?case=<id>` | |

In templates, check that an endpoint exists before linking to another module:
`{% if 'blast.vendor_detail' in ENDPOINTS %}...{% endif %}`.

## 3. Template globals and filters (from app.py)

Globals: `TABLES`, `NAV`, `ENDPOINTS` (set of endpoint names), `AI_ON` (bool),
`AI_MODEL`.

| Filter | Example |
|---|---|
| `p\|pval` | `0.0291 → 0.029`, `2.3e-07 → 2.3e-07`, `None → n/a` |
| `p\|one_in` | `5.3e-14 → 1 in 19 trillion`, `0.0021 → 1 in 480` |
| `p\|pclass` | `"sig"` if p < 0.05 else `"ns"` |
| `ts\|utc` | timestamptz → `2026-11-17 17:00 UTC` |
| `naive_et\|et` | `start_et` → `Nov 17, 2026 12:00 ET` |
| `n\|bignum` | `450000000 → 450M` |
| `ruling\|ruling_class` | `Common Pressure → v-pressure` |

## 4. Database (schema.sql)

Tables (all have a SERIAL PK named `<entity>_id`; see `schema.sql` for every
column and CHECK):

- `sectors(sector_id, name, criticality_weight)`: 11 sectors
- `organizations(org_id, name, sector_id, revenue_usd_b, customers_m, employees_k, is_critical_infra, hq_state)`:
  25 named + 11 `Composite · <sector> (illustrative)` orgs that own modeled background outages
- `vendors(vendor_id, name, vendor_type, market_share)`: 21
- `dependencies(dependency_id, org_id, vendor_id, criticality, source_type)`: UNIQUE(org_id, vendor_id)
- `vendor_dependencies(vendor_dependency_id, vendor_id, depends_on_vendor_id)`
- `outages(outage_id, org_id, start_ts, end_ts NULL=ongoing, people_affected, severity 1-5,
  cause_category, official_statement, cyber_confirmed, cascade_of_outage_id, source_url,
  source_type, is_historical)`
- `cves(cve_row_id, cve_code UNIQUE, published_date, cvss, ai_discovered, kev_listed, product, source_type)`
- `change_events(change_id, org_id, change_ts, change_type, cve_row_id NULL, rushed, description, source_type)`
- `weekly_signals(signal_id, week_start UNIQUE, cve_count, kev_additions, ai_cve_count, major_outages)`: 52 weeks
- `baselines(baseline_id, sector_id NULL=all, min_severity, outages_per_30d, change_failure_rate,
  period_start, period_end, period_label)`
- `cases(case_id, title UNIQUE, window_start, window_end, min_severity, created_on, status Open|Ruled)`
- `case_outages(case_outage_id, case_id, outage_id)`: UNIQUE(case_id, outage_id)
- `verdicts(verdict_id, case_id, ruled_at, ruling, p_timing, p_shared_vendor, top_vendor_id,
  p_trigger, top_cve_row_id, fingerprint_cohesion, p_fingerprint, relatedness_index, p_fisher,
  explanation, generated_by LLM|Offline Template)`
- `external_incidents(incident_id, source Cloudflare Radar|Statuspage, external_id, title, scope,
  started_at, ended_at, url, source_type, pulled_at)`: UNIQUE(source, external_id); upsert on it
- `feed_pulls(pull_id, source CISA KEV|NVD|Cloudflare Radar|Statuspage, pulled_at, rows_added, ok, message)`

CHECK value lists (use exactly): causes `Change/Patch, Latent Defect, Capacity/Legacy,
Physical/Data Center, Third-Party Cascade, Cyberattack, Unknown`; change types
`Security Patch, Software Update, Config Change, Hardware/Network, Capacity Change`;
vendor types `Cloud, CDN, Payment Rail, Telecom, Software, Data Center, Identity`;
`source_type` `Reported, Illustrative`. They're also constants in `tables.py`.

Views:

- `v_outage_enriched`: every outage + `org_name, sector, criticality_weight,
  is_critical_infra, revenue_usd_b, customers_m, duration_hours (ongoing → to now), is_ongoing,
  z_people, z_revenue, z_customers, z_duration` (vs the historical library),
  `impact_score`, `hours_since_prev_outage` (LAG over independent outages, separately for
  library and live), `preceded_by_change` (a change for that org in the 72h before start),
  `preceding_change_id, preceding_change_type, preceding_cve_row_id,
  preceding_change_rushed, change_lag_hours`.
- `v_independent_outages`: the same, `cascade_of_outage_id IS NULL`.
- `v_shared_upstream(org_id, org_name, vendor_id, vendor_name, vendor_type, market_share, hops)`:
  recursive expansion through `vendor_dependencies` (hops = 1 is direct).

Time zones: timestamps are `timestamptz`. Show Eastern time with SQL
(`start_ts AT TIME ZONE 'America/New_York'`) or the `start_et` column from
`evidence.OUTAGE_COLS`, plus the `et` filter. Don't use `zoneinfo` (Windows has no tz database).

## 5. evidence.py (load + run the tests; use it, don't re-implement)

```python
evidence.OUTAGE_COLS              # SELECT list over v_outage_enriched alias e (+ start_et, end_et, hour_et)
evidence.get_case(conn, case_id) -> row | None
evidence.case_rows(conn, case_id) -> [outage rows on trial]
evidence.outages_by_ids(conn, ids) -> [outage rows]
evidence.candidate_outages(conn, window_start, window_end, min_severity) -> [outage rows]   # new-case auto-fill
evidence.try_case(conn, case_id, alpha=0.05, draws=10_000) -> results | None
evidence.save_verdict(conn, case_id, results, explanation, generated_by) -> verdict_id      # commits; status -> Ruled
evidence.verdict_history(conn, case_id) -> [verdict rows + top_vendor_name, top_cve_code], newest first
evidence.latest_verdicts(conn) -> [one row per case with its newest verdict]
evidence.collect_next(conn, rows) -> [str]
evidence.fingerprint_for(conn, outage_ids, draws=10_000) -> permutation dict + outages, vectors, similarity
evidence.closest_precedents(conn, outage_id, top=5, named_only=False) -> [library rows + similarity]
evidence.library(conn) -> (rows, vectors, PairLookup, impact_ref)    # cached
evidence.outage_vector(row, impact_ref); evidence.VECTOR_LABELS; evidence.SECTORS; evidence.CAUSES
evidence.baseline(conn, min_severity) -> all-sector baselines row
evidence.json_safe(obj)                                          # for |tojson
```

`try_case` results:

```
case, rows, n_rows, n_orgs, n_independent, window_days, baseline, history{all, independent, days},
timing, vendor, trigger, fingerprint, fisher        # the stats.py dicts below
verdict {ruling, alpha, significant: [{test, p}] ranked by p}
collect_next [str]
p_timing, p_shared_vendor, top_vendor_id, top_vendor_name, p_trigger, top_cve_row_id, top_cve_code,
fingerprint_cohesion, p_fingerprint, relatedness_index, p_fisher
```

Rows on trial are filtered to `severity >= case.min_severity`. One case with
12 outages takes about 1 s including 10,000 permutation draws.

## 6. stats.py (pure math; each test returns a dict)

Every test dict has `name, question, inputs, steps [str], p, significant, reading`, plus:

| Function | Extra keys |
|---|---|
| `timing_test(k_all, k_indep, hist_all, hist_indep, hist_days, window_days, gaps_hours, alpha)` | `rate_per_day(_independent), lambda, lambda_independent, p_independent, one_in, one_in_independent, gap_test{gaps_hours, observed_mean_gap_hours, expected_gap_hours, ratio}` |
| `shared_vendor_test(n, vendors, alpha)` | `vendors [{vendor_id, name, vendor_type, share, k, orgs, min_hops, expected, p_raw, p_adj}]` sorted by p_raw, `top_vendor`, `p_raw`; `inputs.m_vendors_tested` |
| `trigger_test(n, m, r, top_cve, rushed, alpha)` | `expected, rushed_share, top_cve {cve_code, orgs, kev_listed, ai_discovered, cvss, product}` |
| `permutation_cohesion(case_vectors, library, draws, seed, pairs, bins)` | `cohesion, null_mean, null_sd, draws_at_least_observed, relatedness_index, null {edges[21], counts[20]}` (p and index are None for < 2 outages) |
| `fisher_combined(pvals)` | `k, chi2, df, p` |
| `rule(timing, vendor, trigger, alpha)` | `{ruling, alpha, significant}` |
| `impact_score(z_people, z_revenue, z_customers, criticality, z_duration, weights)` | `weights, parts, score` |
| `patch_weather(cve_counts, kev_counts, outages, max_lag=3, perms=2000)` | `lags {cve: [{lag, r, p, n}], kev: [...]}, fit {a, b, r2, n}, x_now, forecast_mu, p_two_plus, band, steps, reading` |

Helpers: `poisson_tail(k, lam)`, `binom_tail(k, n, p)`, `chi2_sf_even(x, df)`,
`bonferroni(p, m)`, `cosine(a, b)`, `cohesion(vectors)`, `similarity_matrix(vectors)`,
`pearson(x, y)`, `linreg(x, y)`, `lag_correlation(x, y, lag)`, `risk_band(p)`,
`fmt_p(p)`, `one_in(p)`. Constants: `ALPHA = 0.05`, `PERMUTATION_DRAWS = 10_000`,
`PERMUTATION_SEED = 307`, `IMPACT_WEIGHTS`.

**Verdict rule:** p_timing ≥ α → Coincidence; else p_shared_vendor < α → Common
Cause; else p_trigger < α → Common Pressure; else Unexplained Cluster. The timing
gate uses all outages on trial (cascades included, because a cascade is still an
organization going down); the independent-only p is shown next to it.

## 7. ai.py

```python
ai.clerk_extract(statement_text, vendor_names=(), org_names=()) -> (fields, generated_by)
#   fields: org_name|None, cause_category, cyber_confirmed, change_type|None, vendors [names],
#           cves [codes], severity 1-5, people_affected|None, summary
ai.explain_verdict(case, results) -> (text, generated_by)     # results = evidence.try_case(...)
ai.ai_enabled() -> bool;  ai.model_name() -> str
```

`generated_by` is `'LLM'` or `'Offline Template'`. Both functions never raise.

## 8. CSS classes (public/static/style.css)

- Layout: `.card`, `.card-head`, `.grid .grid-2/.grid-3/.grid-4`, `.table-wrap`, `.chart-box`
  (`.short` 240px, `.tall` 420px; default 320px), `.legend` (`<i style="background:..">`), `.list-plain`
- KPI tiles: `.kpis > .kpi (.accent) > .label / .value (.text) / .sub`
- p-values: `<span class="pval {{ p|pclass }}">{{ p|pval }}</span>` (`.big` for large)
- Verdict: `.verdict-banner.{{ ruling|ruling_class }}` with `.label`, `.ruling`, `.why`;
  inline tag `<span class="ruling-tag {{ ruling|ruling_class }}">`
- Evidence: `.evidence-grid > .evidence-card (.sig)` with `.test-name`, `.reading`, `.chart-box`, `a.show-math`
- Methods: `.methods-card` with `.question`, `table.vars-table`, `.formula`, `ol.steps`, `ul.limits`
- Text: `.lead`, `.caption` (the "why the watchdog cares" line), `.pitch`, `.muted`, `.mono`, `.nowrap`
- Badges: `.badge` + `.amber/.red/.green/.blue/.violet/.illustrative`
- Callouts: `.callout` (`.warn`), `.ai-text > .who`, `.stat-row > .stat > .k/.v`
- Buttons: `.button` / `button[type=submit]`, `.secondary`, `.small`, `.danger-btn`
- Forms: `form.narrow`, `form.inline`, `label.check`
- Colors (CSS vars): `--amber --red --green --blue --violet --muted --line --panel --panel-2 --mono`.
  Cause colors for charts: `Change/Patch #f5a524, Latent Defect #c084fc, Capacity/Legacy #60a5fa,
  Physical/Data Center #94a3b8, Third-Party Cascade #fb7185, Cyberattack #ef4444, Unknown #64748b`
  (`app.CAUSE_COLORS`).

## 9. Ownership

| Worker | Owns (only these files) |
|---|---|
| court | `modules/court.py`, `modules/methods.py`, `modules/intake.py`, `templates/court/*`, `templates/methods/*`, `templates/intake/*` |
| weather | `modules/weather.py`, `modules/sync.py`, `templates/weather/*`, `templates/sync/*` |
| blast | `modules/blast.py`, `templates/blast/*`, `public/static/blast.js` |
| fingerprint | `modules/fingerprint.py`, `modules/reports.py`, `templates/fingerprint/*`, `templates/reports/*` |
| lead | everything else |

## 10. Testing your pages

A local Postgres with the seed loaded runs on `127.0.0.1:5433` (see the brief
the lead gives you). Use the Flask test client with the psycopg patch in
`scratchpad/smoke0.py` (`prepare_threshold=None` + connect retry; the test
server shares one session across connections; that's a test-server limit, not
an app bug). Every GET of your pages must return 200, and every POST must redirect
or re-render with a flash message. Don't write to the real Supabase.

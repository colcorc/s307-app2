-- =====================================================================
-- schema.sql: Coincidence Court (S307 case 2: Nov 2026 tech outages)
--
-- Paste ALL of this into the Supabase SQL Editor and click Run, then run
-- seed.sql. It drops and recreates everything, so it also erases any rows
-- you added by hand.
--
-- Design notes (changes from the brief, and why):
--   * cves and case_outages have SERIAL keys (cve_row_id, case_outage_id)
--     because the generic CRUD engine needs one integer primary key per
--     table. The natural keys stay UNIQUE: cves.cve_code and
--     case_outages(case_id, outage_id).
--   * outages and cves carry source_type (Reported / Illustrative), so the
--     "modeled vs reported" data policy lives in the data, not just a footer.
--   * external_incidents holds Cloudflare Radar / Statuspage items pulled by
--     /sync for the dashboard panel.
--   * baselines has period_start / period_end so the background outage rate
--     is computed from the historical library, not typed in.
-- =====================================================================

-- Views first, then children before parents, then old sample tables.
DROP VIEW IF EXISTS v_shared_upstream CASCADE;
DROP VIEW IF EXISTS v_independent_outages CASCADE;
DROP VIEW IF EXISTS v_outage_enriched CASCADE;

DROP TABLE IF EXISTS feed_pulls CASCADE;
DROP TABLE IF EXISTS external_incidents CASCADE;
DROP TABLE IF EXISTS verdicts CASCADE;
DROP TABLE IF EXISTS case_outages CASCADE;
DROP TABLE IF EXISTS cases CASCADE;
DROP TABLE IF EXISTS baselines CASCADE;
DROP TABLE IF EXISTS weekly_signals CASCADE;
DROP TABLE IF EXISTS change_events CASCADE;
DROP TABLE IF EXISTS cves CASCADE;
DROP TABLE IF EXISTS outages CASCADE;
DROP TABLE IF EXISTS vendor_dependencies CASCADE;
DROP TABLE IF EXISTS dependencies CASCADE;
DROP TABLE IF EXISTS vendors CASCADE;
DROP TABLE IF EXISTS organizations CASCADE;
DROP TABLE IF EXISTS sectors CASCADE;

-- old starter / sample tables
DROP TABLE IF EXISTS items CASCADE;
DROP TABLE IF EXISTS orders CASCADE;
DROP TABLE IF EXISTS products CASCADE;
DROP TABLE IF EXISTS customers CASCADE;


-- ---------------------------------------------------------------------
-- Lookups and entities
-- ---------------------------------------------------------------------

CREATE TABLE sectors (
    sector_id           SERIAL PRIMARY KEY,
    name                VARCHAR(40)  NOT NULL UNIQUE CHECK (name IN (
                            'Cloud/SaaS', 'Aviation', 'Banking', 'Government/Intel',
                            'Consumer Tech', 'Telecom', 'Healthcare', 'HR/Payroll',
                            'Retail', 'Social Media', 'Cybersecurity')),
    criticality_weight  NUMERIC(3,2) NOT NULL CHECK (criticality_weight BETWEEN 0 AND 1)
);

CREATE TABLE organizations (
    org_id              SERIAL PRIMARY KEY,
    name                VARCHAR(80)   NOT NULL UNIQUE,
    sector_id           INTEGER       NOT NULL REFERENCES sectors (sector_id),
    revenue_usd_b       NUMERIC(10,2) CHECK (revenue_usd_b >= 0),
    customers_m         NUMERIC(10,3) CHECK (customers_m >= 0),
    employees_k         NUMERIC(10,1) CHECK (employees_k >= 0),
    is_critical_infra   BOOLEAN       NOT NULL DEFAULT FALSE,
    hq_state            CHAR(2)
);
CREATE INDEX idx_org_sector ON organizations (sector_id);

CREATE TABLE vendors (
    vendor_id           SERIAL PRIMARY KEY,
    name                VARCHAR(80)  NOT NULL UNIQUE,
    vendor_type         VARCHAR(20)  NOT NULL CHECK (vendor_type IN (
                            'Cloud', 'CDN', 'Payment Rail', 'Telecom', 'Software',
                            'Data Center', 'Identity')),
    -- chance that a random large organization depends on this vendor;
    -- the shared-vendor null model uses it as the binomial p
    market_share        NUMERIC(4,3) NOT NULL CHECK (market_share > 0 AND market_share <= 1)
);

CREATE TABLE dependencies (
    dependency_id       SERIAL PRIMARY KEY,
    org_id              INTEGER     NOT NULL REFERENCES organizations (org_id) ON DELETE CASCADE,
    vendor_id           INTEGER     NOT NULL REFERENCES vendors (vendor_id) ON DELETE CASCADE,
    criticality         VARCHAR(6)  NOT NULL DEFAULT 'Medium'
                            CHECK (criticality IN ('Low', 'Medium', 'High')),
    source_type         VARCHAR(12) NOT NULL DEFAULT 'Illustrative'
                            CHECK (source_type IN ('Reported', 'Illustrative')),
    UNIQUE (org_id, vendor_id)
);
CREATE INDEX idx_dep_vendor ON dependencies (vendor_id);

CREATE TABLE vendor_dependencies (
    vendor_dependency_id  SERIAL PRIMARY KEY,
    vendor_id             INTEGER NOT NULL REFERENCES vendors (vendor_id) ON DELETE CASCADE,
    depends_on_vendor_id  INTEGER NOT NULL REFERENCES vendors (vendor_id) ON DELETE CASCADE,
    CHECK (vendor_id <> depends_on_vendor_id),
    UNIQUE (vendor_id, depends_on_vendor_id)
);


-- ---------------------------------------------------------------------
-- Facts
-- ---------------------------------------------------------------------

CREATE TABLE outages (
    outage_id             SERIAL PRIMARY KEY,
    org_id                INTEGER     NOT NULL REFERENCES organizations (org_id),
    start_ts              TIMESTAMPTZ NOT NULL,
    end_ts                TIMESTAMPTZ,                 -- NULL = still ongoing
    people_affected       BIGINT      CHECK (people_affected >= 0),
    severity              INTEGER     NOT NULL CHECK (severity BETWEEN 1 AND 5),
    cause_category        VARCHAR(24) NOT NULL DEFAULT 'Unknown' CHECK (cause_category IN (
                              'Change/Patch', 'Latent Defect', 'Capacity/Legacy',
                              'Physical/Data Center', 'Third-Party Cascade',
                              'Cyberattack', 'Unknown')),
    official_statement    TEXT,
    cyber_confirmed       BOOLEAN     NOT NULL DEFAULT FALSE,
    -- a dependent event: counted as an organization going down, but not as
    -- an independent outage
    cascade_of_outage_id  INTEGER     REFERENCES outages (outage_id) ON DELETE SET NULL,
    source_url            TEXT,
    source_type           VARCHAR(12) NOT NULL DEFAULT 'Reported'
                              CHECK (source_type IN ('Reported', 'Illustrative')),
    is_historical         BOOLEAN     NOT NULL DEFAULT FALSE,   -- TRUE = baseline library
    CHECK (end_ts IS NULL OR end_ts >= start_ts),
    CHECK (cascade_of_outage_id IS NULL OR cascade_of_outage_id <> outage_id)
);
CREATE INDEX idx_outage_start ON outages (start_ts);
CREATE INDEX idx_outage_org ON outages (org_id);

CREATE TABLE cves (
    cve_row_id      SERIAL PRIMARY KEY,
    cve_code        VARCHAR(24)  NOT NULL UNIQUE CHECK (cve_code ~ '^CVE-[0-9]{4}-[0-9]{4,}$'),
    published_date  DATE         NOT NULL,
    cvss            NUMERIC(3,1) CHECK (cvss BETWEEN 0 AND 10),
    ai_discovered   BOOLEAN      NOT NULL DEFAULT FALSE,
    kev_listed      BOOLEAN      NOT NULL DEFAULT FALSE,
    product         VARCHAR(120),
    source_type     VARCHAR(12)  NOT NULL DEFAULT 'Illustrative'
                        CHECK (source_type IN ('Reported', 'Illustrative'))
);

CREATE TABLE change_events (
    change_id     SERIAL PRIMARY KEY,
    org_id        INTEGER     NOT NULL REFERENCES organizations (org_id) ON DELETE CASCADE,
    change_ts     TIMESTAMPTZ NOT NULL,
    change_type   VARCHAR(20) NOT NULL CHECK (change_type IN (
                      'Security Patch', 'Software Update', 'Config Change',
                      'Hardware/Network', 'Capacity Change')),
    cve_row_id    INTEGER     REFERENCES cves (cve_row_id) ON DELETE SET NULL,
    rushed        BOOLEAN     NOT NULL DEFAULT FALSE,  -- deployed < 72h after disclosure
    description   VARCHAR(200),
    source_type   VARCHAR(12) NOT NULL DEFAULT 'Illustrative'
                      CHECK (source_type IN ('Reported', 'Illustrative'))
);
CREATE INDEX idx_change_org_ts ON change_events (org_id, change_ts);

CREATE TABLE weekly_signals (
    signal_id       SERIAL PRIMARY KEY,
    week_start      DATE    NOT NULL UNIQUE,
    cve_count       INTEGER NOT NULL CHECK (cve_count >= 0),
    kev_additions   INTEGER NOT NULL CHECK (kev_additions >= 0),
    ai_cve_count    INTEGER NOT NULL CHECK (ai_cve_count >= 0),
    major_outages   INTEGER NOT NULL CHECK (major_outages >= 0),
    CHECK (ai_cve_count <= cve_count)
);

CREATE TABLE baselines (
    baseline_id          SERIAL PRIMARY KEY,
    sector_id            INTEGER      REFERENCES sectors (sector_id),   -- NULL = all sectors
    min_severity         INTEGER      NOT NULL CHECK (min_severity BETWEEN 1 AND 5),
    outages_per_30d      NUMERIC(7,3) NOT NULL CHECK (outages_per_30d >= 0),
    change_failure_rate  NUMERIC(4,3) NOT NULL CHECK (change_failure_rate BETWEEN 0 AND 1),
    period_start         DATE         NOT NULL,
    period_end           DATE         NOT NULL,
    period_label         VARCHAR(60)  NOT NULL,
    CHECK (period_end > period_start)
);


-- ---------------------------------------------------------------------
-- The court
-- ---------------------------------------------------------------------

CREATE TABLE cases (
    case_id        SERIAL PRIMARY KEY,
    title          VARCHAR(120) NOT NULL UNIQUE,
    window_start   DATE         NOT NULL,
    window_end     DATE         NOT NULL,
    min_severity   INTEGER      NOT NULL DEFAULT 4 CHECK (min_severity BETWEEN 1 AND 5),
    created_on     DATE         NOT NULL DEFAULT CURRENT_DATE,
    status         VARCHAR(6)   NOT NULL DEFAULT 'Open' CHECK (status IN ('Open', 'Ruled')),
    CHECK (window_end >= window_start)
);

CREATE TABLE case_outages (
    case_outage_id  SERIAL PRIMARY KEY,
    case_id         INTEGER NOT NULL REFERENCES cases (case_id) ON DELETE CASCADE,
    outage_id       INTEGER NOT NULL REFERENCES outages (outage_id) ON DELETE CASCADE,
    UNIQUE (case_id, outage_id)
);

CREATE TABLE verdicts (
    verdict_id            SERIAL PRIMARY KEY,
    case_id               INTEGER     NOT NULL REFERENCES cases (case_id) ON DELETE CASCADE,
    ruled_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ruling                VARCHAR(20) NOT NULL CHECK (ruling IN (
                              'Coincidence', 'Common Cause', 'Common Pressure', 'Unexplained Cluster')),
    p_timing              DOUBLE PRECISION CHECK (p_timing BETWEEN 0 AND 1),
    p_shared_vendor       DOUBLE PRECISION CHECK (p_shared_vendor BETWEEN 0 AND 1),
    top_vendor_id         INTEGER     REFERENCES vendors (vendor_id) ON DELETE SET NULL,
    p_trigger             DOUBLE PRECISION CHECK (p_trigger BETWEEN 0 AND 1),
    top_cve_row_id        INTEGER     REFERENCES cves (cve_row_id) ON DELETE SET NULL,
    fingerprint_cohesion  DOUBLE PRECISION,
    p_fingerprint         DOUBLE PRECISION CHECK (p_fingerprint > 0 AND p_fingerprint <= 1),
    relatedness_index     NUMERIC(5,1) CHECK (relatedness_index BETWEEN 0 AND 100),
    p_fisher              DOUBLE PRECISION CHECK (p_fisher BETWEEN 0 AND 1),
    explanation           TEXT,
    generated_by          VARCHAR(16) NOT NULL DEFAULT 'Offline Template'
                              CHECK (generated_by IN ('LLM', 'Offline Template'))
);
CREATE INDEX idx_verdict_case ON verdicts (case_id, ruled_at DESC);


-- ---------------------------------------------------------------------
-- Live feeds
-- ---------------------------------------------------------------------

CREATE TABLE external_incidents (
    incident_id    SERIAL PRIMARY KEY,
    source         VARCHAR(20)  NOT NULL CHECK (source IN ('Cloudflare Radar', 'Statuspage')),
    external_id    VARCHAR(80)  NOT NULL,
    title          VARCHAR(200) NOT NULL,
    scope          VARCHAR(120),                 -- country / ASN / service affected
    started_at     TIMESTAMPTZ  NOT NULL,
    ended_at       TIMESTAMPTZ,
    url            TEXT,
    source_type    VARCHAR(12)  NOT NULL DEFAULT 'Reported'
                       CHECK (source_type IN ('Reported', 'Illustrative')),
    pulled_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (source, external_id)
);

CREATE TABLE feed_pulls (
    pull_id      SERIAL PRIMARY KEY,
    source       VARCHAR(20) NOT NULL CHECK (source IN ('CISA KEV', 'NVD', 'Cloudflare Radar', 'Statuspage')),
    pulled_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    rows_added   INTEGER     NOT NULL DEFAULT 0 CHECK (rows_added >= 0),
    ok           BOOLEAN     NOT NULL,
    message      VARCHAR(300)
);


-- ---------------------------------------------------------------------
-- Views: the analytics core
-- ---------------------------------------------------------------------

-- Every outage with its org and sector, duration, the gap since the previous
-- independent outage, the impact score, and whether a change for that org
-- landed in the 72 hours before it started.
--
-- impact = 0.35 z(log10 people) + 0.20 z(log10 revenue) + 0.15 z(log10 customers)
--        + 0.20 sector criticality + 0.10 z(duration hours)
-- z-scores use the mean and standard deviation of the historical library.
-- A missing value scores z = 0 (average). Ongoing outages are measured to now.
CREATE VIEW v_outage_enriched AS
WITH base AS (
    SELECT o.*,
           org.name              AS org_name,
           org.revenue_usd_b,
           org.customers_m,
           org.is_critical_infra,
           s.sector_id,
           s.name                AS sector,
           s.criticality_weight,
           ROUND((EXTRACT(EPOCH FROM (COALESCE(o.end_ts, NOW()) - o.start_ts)) / 3600)::numeric, 1)
                                 AS duration_hours,
           (o.end_ts IS NULL)    AS is_ongoing,
           LOG(GREATEST(o.people_affected, 1)::numeric)        AS lg_people,
           LOG(GREATEST(org.revenue_usd_b, 0.01)::numeric)     AS lg_revenue,
           LOG(GREATEST(org.customers_m, 0.001)::numeric)      AS lg_customers
    FROM outages o
    JOIN organizations org ON org.org_id = o.org_id
    JOIN sectors s         ON s.sector_id = org.sector_id
),
ref AS (   -- the historical library is the yardstick for every z-score
    SELECT AVG(lg_people)       AS m_p, NULLIF(STDDEV_SAMP(lg_people), 0)       AS s_p,
           AVG(lg_revenue)      AS m_r, NULLIF(STDDEV_SAMP(lg_revenue), 0)      AS s_r,
           AVG(lg_customers)    AS m_c, NULLIF(STDDEV_SAMP(lg_customers), 0)    AS s_c,
           AVG(duration_hours)  AS m_d, NULLIF(STDDEV_SAMP(duration_hours), 0)  AS s_d
    FROM base WHERE is_historical
),
z AS (
    SELECT b.*,
           CASE WHEN b.people_affected IS NULL THEN 0
                ELSE COALESCE((b.lg_people - ref.m_p) / ref.s_p, 0) END       AS z_people,
           CASE WHEN b.revenue_usd_b IS NULL THEN 0
                ELSE COALESCE((b.lg_revenue - ref.m_r) / ref.s_r, 0) END      AS z_revenue,
           CASE WHEN b.customers_m IS NULL THEN 0
                ELSE COALESCE((b.lg_customers - ref.m_c) / ref.s_c, 0) END    AS z_customers,
           COALESCE((b.duration_hours - ref.m_d) / ref.s_d, 0)                AS z_duration
    FROM base b CROSS JOIN ref
)
SELECT z.outage_id, z.org_id, z.org_name, z.sector_id, z.sector, z.criticality_weight,
       z.is_critical_infra, z.start_ts, z.end_ts, z.is_ongoing, z.duration_hours,
       z.people_affected, z.revenue_usd_b, z.customers_m, z.severity, z.cause_category,
       z.cyber_confirmed, z.cascade_of_outage_id, z.is_historical, z.source_type,
       z.source_url, z.official_statement,
       ROUND(z.z_people, 3)    AS z_people,
       ROUND(z.z_revenue, 3)   AS z_revenue,
       ROUND(z.z_customers, 3) AS z_customers,
       ROUND(z.z_duration, 3)  AS z_duration,
       ROUND(0.35 * z.z_people + 0.20 * z.z_revenue + 0.15 * z.z_customers
             + 0.20 * z.criticality_weight + 0.10 * z.z_duration, 3)    AS impact_score,
       -- gap to the previous independent outage in the same set (library vs live)
       CASE WHEN z.cascade_of_outage_id IS NULL THEN
           ROUND((EXTRACT(EPOCH FROM z.start_ts - LAG(z.start_ts) OVER (
               PARTITION BY z.is_historical, (z.cascade_of_outage_id IS NULL)
               ORDER BY z.start_ts)) / 3600)::numeric, 1)
       END                                                              AS hours_since_prev_outage,
       pc.change_id IS NOT NULL                                         AS preceded_by_change,
       pc.change_id          AS preceding_change_id,
       pc.change_type        AS preceding_change_type,
       pc.cve_row_id         AS preceding_cve_row_id,
       pc.rushed             AS preceding_change_rushed,
       ROUND((EXTRACT(EPOCH FROM z.start_ts - pc.change_ts) / 3600)::numeric, 1)
                                                                        AS change_lag_hours
FROM z
LEFT JOIN LATERAL (     -- the latest change for this org in the 72h before the start
    SELECT c.change_id, c.change_ts, c.change_type, c.cve_row_id, c.rushed
    FROM change_events c
    WHERE c.org_id = z.org_id
      AND c.change_ts <= z.start_ts
      AND c.change_ts >= z.start_ts - INTERVAL '72 hours'
    ORDER BY c.change_ts DESC
    LIMIT 1
) pc ON TRUE;

-- Cascades removed: the events that count as independent.
CREATE VIEW v_independent_outages AS
SELECT * FROM v_outage_enriched WHERE cascade_of_outage_id IS NULL;

-- Every vendor each organization depends on, directly (hops = 1) or through
-- vendor -> vendor edges (hops > 1). Recursive CTE; the path array stops loops.
CREATE VIEW v_shared_upstream AS
WITH RECURSIVE up (org_id, vendor_id, hops, path) AS (
    SELECT d.org_id, d.vendor_id, 1, ARRAY[d.vendor_id]
    FROM dependencies d
    UNION ALL
    SELECT up.org_id, vd.depends_on_vendor_id, up.hops + 1, up.path || vd.depends_on_vendor_id
    FROM up
    JOIN vendor_dependencies vd ON vd.vendor_id = up.vendor_id
    WHERE NOT vd.depends_on_vendor_id = ANY (up.path)
      AND up.hops < 6
)
SELECT up.org_id, o.name AS org_name, up.vendor_id, v.name AS vendor_name,
       v.vendor_type, v.market_share, MIN(up.hops) AS hops
FROM up
JOIN organizations o ON o.org_id = up.org_id
JOIN vendors v       ON v.vendor_id = up.vendor_id
GROUP BY up.org_id, o.name, up.vendor_id, v.name, v.vendor_type, v.market_share;

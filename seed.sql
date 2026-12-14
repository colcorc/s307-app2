-- =====================================================================
-- seed.sql: Coincidence Court demo data. Run AFTER schema.sql, in one
-- paste, in the Supabase SQL Editor. Safe to rerun: the TRUNCATE empties
-- every table first (and erases rows you added by hand).
--
-- What is real and what is modeled
--   * The 12 outage rows for Nov 12-17 2026 follow public reporting
--     (sources in source_url). people_affected values are ESTIMATES.
--     Linking the 5 bank outages to Chase as cascades is an Illustrative
--     modeling choice, said so in each statement.
--   * 20 named historical outages (2021-2025) use approximate public figures.
--   * 150 "Composite" background outages (source_type = 'Illustrative') are
--     modeled: they stand in for the many major outages that never make
--     headlines, so the background rate (~2 per 30 days at severity >= 4)
--     comes out of the data. They belong to clearly fictional composite orgs.
--   * Dependencies, most change events and the 2026 CVE ids are Illustrative.
--     Four older CVEs (Log4Shell etc.) are real.
--   * The pseudo-random numbers come from md5(), not random(), so every
--     Postgres produces exactly the same rows.
--
-- Built-in signals the court should find
--   * Bank wave: Chase + 5 banks all use the Zelle rail (share 0.30):
--     P = 0.3^6 = 0.0007 -> Common Cause.
--   * Full week: 5 of 7 independent outages follow a change within 72h vs a
--     ~30% background rate: P(X>=5 | 7, 0.30) ~ 0.029 -> Common Pressure.
--   * Nov 12-14 (Microsoft, FAA, Workday): timing is unusual, but no shared
--     vendor and only 1 of 3 follows a change -> Unexplained Cluster.
--
-- Edge cases
--   * Apple outage is ongoing (end_ts NULL); United's cause is Unknown.
--   * Composite orgs, Google Cloud and Rogers have zero dependencies.
--   * Two single-outage cases (n = 1).
--   * Change Healthcare and CDK Global: confirmed cyberattacks.
--   * CVE-2026-48817 (PHP runtime, KEV) is patched by 4 orgs within 48h.
-- =====================================================================

TRUNCATE TABLE feed_pulls, external_incidents, verdicts, case_outages, cases,
               baselines, weekly_signals, change_events, cves, outages,
               vendor_dependencies, dependencies, vendors, organizations, sectors
RESTART IDENTITY CASCADE;


-- ---------------------------------------------------------------------
-- Sectors
-- ---------------------------------------------------------------------
INSERT INTO sectors (name, criticality_weight) VALUES
    ('Government/Intel', 1.00),
    ('Healthcare',       0.95),
    ('Aviation',         0.90),
    ('Telecom',          0.90),
    ('Banking',          0.85),
    ('Cloud/SaaS',       0.80),
    ('Cybersecurity',    0.70),
    ('HR/Payroll',       0.55),
    ('Consumer Tech',    0.50),
    ('Social Media',     0.45),
    ('Retail',           0.40);


-- ---------------------------------------------------------------------
-- Organizations (approximate public figures; revenue in $B, customers in
-- millions, employees in thousands)
-- ---------------------------------------------------------------------
INSERT INTO organizations (name, sector_id, revenue_usd_b, customers_m, employees_k, is_critical_infra, hq_state)
SELECT v.name, s.sector_id, v.rev, v.cust, v.emp, v.crit, v.st
FROM (VALUES
    ('Microsoft',                       'Cloud/SaaS',       262.0,  450.0,  228.0, TRUE,  'WA'),
    ('Federal Aviation Administration', 'Aviation',          21.0, 1000.0,   45.0, TRUE,  'DC'),
    ('Workday',                         'HR/Payroll',         8.4,    0.011, 20.4, FALSE, 'CA'),
    ('JPMorgan Chase',                  'Banking',          180.0,   82.0,  317.0, TRUE,  'NY'),
    ('United Airlines',                 'Aviation',          57.0,  174.0,  107.0, TRUE,  'IL'),
    ('Bank of America',                 'Banking',          101.0,   69.0,  213.0, TRUE,  'NC'),
    ('Wells Fargo',                     'Banking',           83.0,   70.0,  217.0, TRUE,  'CA'),
    ('U.S. Bank',                       'Banking',           28.0,   20.0,   70.0, TRUE,  'MN'),
    ('Truist',                          'Banking',           20.0,   15.0,   38.0, TRUE,  'NC'),
    ('Capital One',                     'Banking',           39.0,  100.0,   52.0, TRUE,  'VA'),
    ('National Security Agency',        'Government/Intel',  NULL,   NULL,   32.0, TRUE,  'MD'),
    ('Apple',                           'Consumer Tech',    416.0, 1500.0,  166.0, FALSE, 'CA'),
    ('CrowdStrike',                     'Cybersecurity',      4.0,    0.03,   9.5, FALSE, 'TX'),
    ('Amazon Web Services',             'Cloud/SaaS',       108.0,    4.0,  130.0, TRUE,  'WA'),
    ('Google Cloud',                    'Cloud/SaaS',        43.0,    3.0,   30.0, TRUE,  'CA'),
    ('Cloudflare',                      'Cloud/SaaS',         1.7,    0.25,   4.3, TRUE,  'CA'),
    ('Fastly',                          'Cloud/SaaS',         0.55,   0.003,  1.1, FALSE, 'CA'),
    ('Meta Platforms',                  'Social Media',     165.0, 3350.0,   74.0, FALSE, 'CA'),
    ('Rogers Communications',           'Telecom',           15.0,   12.0,   26.0, TRUE,  'ON'),
    ('Southwest Airlines',              'Aviation',          27.0,  140.0,   72.0, TRUE,  'TX'),
    ('AT&T',                            'Telecom',          122.0,  118.0,  140.0, TRUE,  'TX'),
    ('CDK Global',                      'Retail',             2.0,    0.015,  8.0, FALSE, 'IL'),
    ('Change Healthcare',               'Healthcare',         3.5,  100.0,   15.0, TRUE,  'TN'),
    ('Delta Air Lines',                 'Aviation',          61.0,  200.0,  103.0, TRUE,  'GA'),
    ('American Airlines',               'Aviation',          54.0,  226.0,  133.0, TRUE,  'TX'),
    -- fictional composites: one per sector, owners of the modeled background outages
    ('Composite · Cloud/SaaS provider (illustrative)',   'Cloud/SaaS',        12.0,   5.0,   20.0, TRUE,  NULL),
    ('Composite · Airline (illustrative)',               'Aviation',          15.0,  60.0,   40.0, TRUE,  NULL),
    ('Composite · Bank (illustrative)',                  'Banking',           25.0,  18.0,   45.0, TRUE,  NULL),
    ('Composite · Federal agency (illustrative)',        'Government/Intel',  NULL,  NULL,   25.0, TRUE,  NULL),
    ('Composite · Consumer tech platform (illustrative)','Consumer Tech',     30.0, 150.0,   40.0, FALSE, NULL),
    ('Composite · Telecom carrier (illustrative)',       'Telecom',           35.0,  50.0,   60.0, TRUE,  NULL),
    ('Composite · Health system (illustrative)',         'Healthcare',        12.0,   4.0,   60.0, TRUE,  NULL),
    ('Composite · Payroll/HR SaaS (illustrative)',       'HR/Payroll',         4.0,   0.01,  10.0, FALSE, NULL),
    ('Composite · Retail platform (illustrative)',       'Retail',             8.0,  30.0,   25.0, FALSE, NULL),
    ('Composite · Social platform (illustrative)',       'Social Media',      10.0, 400.0,   15.0, FALSE, NULL),
    ('Composite · Security vendor (illustrative)',       'Cybersecurity',      3.0,   0.02,   7.0, FALSE, NULL)
) AS v (name, sector, rev, cust, emp, crit, st)
JOIN sectors s ON s.name = v.sector;


-- ---------------------------------------------------------------------
-- Vendors. market_share = rough chance a large org depends on the vendor
-- (Illustrative); the shared-vendor test uses it as the binomial p.
-- ---------------------------------------------------------------------
INSERT INTO vendors (name, vendor_type, market_share) VALUES
    ('Microsoft Azure',                'Cloud',        0.220),
    ('Amazon Web Services',            'Cloud',        0.300),
    ('Google Cloud',                   'Cloud',        0.120),
    ('Oracle Cloud',                   'Cloud',        0.080),
    ('Cloudflare',                     'CDN',          0.200),
    ('Akamai',                         'CDN',          0.150),
    ('Fastly',                         'CDN',          0.050),
    ('Zelle (Early Warning Services)', 'Payment Rail', 0.300),
    ('Visa',                           'Payment Rail', 0.550),
    ('Mastercard',                     'Payment Rail', 0.450),
    ('Fiserv',                         'Software',     0.300),
    ('FIS',                            'Software',     0.250),
    ('Jack Henry',                     'Software',     0.100),
    ('Lumen',                          'Telecom',      0.200),
    ('AT&T',                           'Telecom',      0.300),
    ('Verizon',                        'Telecom',      0.300),
    ('CrowdStrike',                    'Software',     0.100),
    ('PHP runtime (open source)',      'Software',     0.350),
    ('SITA',                           'Software',     0.060),
    ('Okta',                           'Identity',     0.180),
    ('Equinix',                        'Data Center',  0.150);


-- ---------------------------------------------------------------------
-- Org -> vendor dependencies (by name, not hard-coded ids)
-- ---------------------------------------------------------------------
INSERT INTO dependencies (org_id, vendor_id, criticality, source_type)
SELECT o.org_id, v.vendor_id, d.crit, d.src
FROM (VALUES
    ('Microsoft',                       'Akamai',                         'High',   'Illustrative'),
    ('Microsoft',                       'Lumen',                          'High',   'Illustrative'),
    ('Microsoft',                       'Equinix',                        'Medium', 'Illustrative'),
    ('Federal Aviation Administration', 'Verizon',                        'High',   'Illustrative'),
    ('Federal Aviation Administration', 'AT&T',                           'Medium', 'Illustrative'),
    ('Workday',                         'Amazon Web Services',            'High',   'Illustrative'),
    ('Workday',                         'Okta',                           'Medium', 'Illustrative'),
    ('United Airlines',                 'SITA',                           'High',   'Illustrative'),
    ('United Airlines',                 'Google Cloud',                   'Medium', 'Illustrative'),
    ('United Airlines',                 'CrowdStrike',                    'Medium', 'Reported'),
    ('National Security Agency',        'PHP runtime (open source)',      'High',   'Reported'),
    ('Apple',                           'Google Cloud',                   'High',   'Illustrative'),
    ('Apple',                           'Amazon Web Services',            'Medium', 'Illustrative'),
    ('JPMorgan Chase',                  'Zelle (Early Warning Services)', 'High',   'Reported'),
    ('JPMorgan Chase',                  'Visa',                           'High',   'Illustrative'),
    ('JPMorgan Chase',                  'Mastercard',                     'Medium', 'Illustrative'),
    ('JPMorgan Chase',                  'Amazon Web Services',            'Medium', 'Illustrative'),
    ('Bank of America',                 'Zelle (Early Warning Services)', 'High',   'Reported'),
    ('Bank of America',                 'Visa',                           'High',   'Illustrative'),
    ('Bank of America',                 'Akamai',                         'Medium', 'Illustrative'),
    ('Wells Fargo',                     'Zelle (Early Warning Services)', 'High',   'Reported'),
    ('Wells Fargo',                     'Visa',                           'High',   'Illustrative'),
    ('Wells Fargo',                     'Fiserv',                         'Medium', 'Illustrative'),
    ('U.S. Bank',                       'Zelle (Early Warning Services)', 'High',   'Reported'),
    ('U.S. Bank',                       'Mastercard',                     'High',   'Illustrative'),
    ('U.S. Bank',                       'FIS',                            'Medium', 'Illustrative'),
    ('Truist',                          'Zelle (Early Warning Services)', 'High',   'Reported'),
    ('Truist',                          'Visa',                           'High',   'Illustrative'),
    ('Truist',                          'FIS',                            'Medium', 'Illustrative'),
    ('Capital One',                     'Zelle (Early Warning Services)', 'High',   'Reported'),
    ('Capital One',                     'Mastercard',                     'High',   'Illustrative'),
    ('Capital One',                     'Amazon Web Services',            'High',   'Reported'),
    ('Delta Air Lines',                 'CrowdStrike',                    'High',   'Reported'),
    ('Delta Air Lines',                 'Microsoft Azure',                'Medium', 'Illustrative'),
    ('American Airlines',               'CrowdStrike',                    'High',   'Reported'),
    ('American Airlines',               'Microsoft Azure',                'Low',    'Illustrative'),
    ('Southwest Airlines',              'Lumen',                          'Low',    'Illustrative'),
    ('AT&T',                            'Lumen',                          'Medium', 'Illustrative'),
    ('CDK Global',                      'Amazon Web Services',            'Medium', 'Illustrative'),
    ('Change Healthcare',               'Microsoft Azure',                'Medium', 'Illustrative'),
    ('Meta Platforms',                  'Equinix',                        'Low',    'Illustrative'),
    ('CrowdStrike',                     'Amazon Web Services',            'High',   'Reported'),
    ('Cloudflare',                      'Equinix',                        'Medium', 'Illustrative'),
    ('Fastly',                          'Equinix',                        'Medium', 'Illustrative'),
    ('Amazon Web Services',             'Equinix',                        'Low',    'Illustrative')
) AS d (org, vendor, crit, src)
JOIN organizations o ON o.name = d.org
JOIN vendors v       ON v.name = d.vendor;

-- Vendor -> vendor edges (walked by the recursive view v_shared_upstream)
INSERT INTO vendor_dependencies (vendor_id, depends_on_vendor_id)
SELECT a.vendor_id, b.vendor_id
FROM (VALUES
    ('Fiserv',       'Microsoft Azure'),
    ('FIS',          'Amazon Web Services'),
    ('Okta',         'Amazon Web Services'),
    ('SITA',         'Microsoft Azure'),
    ('Jack Henry',   'Google Cloud'),
    ('Cloudflare',   'Equinix'),
    ('Akamai',       'Equinix'),
    ('Fastly',       'Equinix'),
    ('Verizon',      'Equinix'),
    ('Lumen',        'Equinix'),
    ('Oracle Cloud', 'Equinix')
) AS e (v, up)
JOIN vendors a ON a.name = e.v
JOIN vendors b ON b.name = e.up;


-- ---------------------------------------------------------------------
-- Outages, part 1: named historical library (approximate public figures)
-- ---------------------------------------------------------------------
INSERT INTO outages (org_id, start_ts, end_ts, people_affected, severity, cause_category,
                     official_statement, cyber_confirmed, source_url, source_type, is_historical)
SELECT o.org_id, x.st::timestamptz, x.en::timestamptz, x.ppl, x.sev, x.cause, x.stmt, x.cyber,
       x.url, 'Reported', TRUE
FROM (VALUES
    ('Fastly', '2021-06-08 09:47+00', '2021-06-08 10:36+00', 300000000, 4, 'Latent Defect',
     'A software bug deployed in May was triggered by a valid customer configuration change; most of the CDN returned errors for under an hour (approx. figures).',
     FALSE, 'https://www.fastly.com/blog/summary-of-june-8-outage'),
    ('Meta Platforms', '2021-10-04 15:39+00', '2021-10-04 22:05+00', 3500000000, 5, 'Change/Patch',
     'A command issued during routine backbone maintenance disconnected Meta''s data centers and withdrew its BGP routes (approx. figures).',
     FALSE, 'https://engineering.fb.com/2021/10/05/networking-traffic/outage-details/'),
    ('Amazon Web Services', '2021-12-07 15:30+00', '2021-12-07 22:35+00', 100000000, 4, 'Capacity/Legacy',
     'An automated activity to scale capacity triggered unexpected behavior in the us-east-1 internal network (approx. figures).',
     FALSE, 'https://aws.amazon.com/message/12721/'),
    ('Cloudflare', '2022-06-21 06:27+00', '2022-06-21 07:42+00', 50000000, 4, 'Change/Patch',
     'A network configuration change took 19 data centers offline (approx. figures).',
     FALSE, 'https://blog.cloudflare.com/cloudflare-outage-on-june-21-2022/'),
    ('Rogers Communications', '2022-07-08 08:45+00', '2022-07-09 08:00+00', 12000000, 5, 'Change/Patch',
     'A maintenance update to the core network caused routers to malfunction; wireless, internet and some 911 access were lost (approx. figures).',
     FALSE, 'https://en.wikipedia.org/wiki/2022_Rogers_Communications_outage'),
    ('Southwest Airlines', '2022-12-21 12:00+00', '2022-12-30 00:00+00', 2000000, 5, 'Capacity/Legacy',
     'Legacy crew-scheduling systems were overwhelmed during a winter storm; about 16,700 flights were cancelled (approx. figures).',
     FALSE, 'https://en.wikipedia.org/wiki/2022_Southwest_Airlines_scheduling_crisis'),
    ('Federal Aviation Administration', '2023-01-11 00:30+00', '2023-01-11 14:00+00', 1500000, 5, 'Change/Patch',
     'Contractors unintentionally deleted files while synchronizing NOTAM databases; first nationwide ground stop since 2001 (approx. figures).',
     FALSE, 'https://en.wikipedia.org/wiki/2023_FAA_system_outage'),
    ('Microsoft', '2023-01-25 07:05+00', '2023-01-25 12:43+00', 100000000, 4, 'Change/Patch',
     'A WAN router IP address change caused packets to be forwarded incorrectly; Microsoft 365 and Azure were affected (approx. figures).',
     FALSE, 'https://azure.status.microsoft/en-us/status/history/'),
    ('Change Healthcare', '2024-02-21 08:00+00', '2024-03-20 00:00+00', 100000000, 5, 'Cyberattack',
     'A ransomware attack disrupted claims and pharmacy processing nationwide (approx. figures).',
     TRUE, 'https://en.wikipedia.org/wiki/2024_Change_Healthcare_ransomware_attack'),
    ('AT&T', '2024-02-22 08:30+00', '2024-02-22 19:00+00', 125000000, 4, 'Change/Patch',
     'A misconfigured network element during network expansion; the FCC reported about 92 million blocked calls. Not a cyberattack (approx. figures).',
     FALSE, 'https://www.fcc.gov/document/february-22-2024-att-mobility-network-outage-report'),
    ('CDK Global', '2024-06-19 10:00+00', '2024-07-03 00:00+00', 1000000, 4, 'Cyberattack',
     'A ransomware attack took dealer-management software offline for about 15,000 car dealerships (approx. figures).',
     TRUE, 'https://en.wikipedia.org/wiki/CDK_Global'),
    ('CrowdStrike', '2024-07-19 04:15+00', '2024-07-22 00:00+00', 8500000, 5, 'Change/Patch',
     'A faulty Falcon sensor content update crashed about 8.5 million Windows devices; people_affected counts devices (approx. figures).',
     FALSE, 'https://en.wikipedia.org/wiki/2024_CrowdStrike-related_IT_outages'),
    ('Microsoft', '2024-07-30 11:45+00', '2024-07-30 19:43+00', 50000000, 4, 'Cyberattack',
     'A DDoS attack disrupted Azure Front Door and CDN; an error in the defensive response amplified it (approx. figures).',
     TRUE, 'https://azure.status.microsoft/en-us/status/history/'),
    ('Google Cloud', '2025-06-12 17:51+00', '2025-06-13 01:00+00', 100000000, 4, 'Latent Defect',
     'A policy change with blank fields hit an unprotected code path in Service Control, crashing API management worldwide (approx. figures).',
     FALSE, 'https://status.cloud.google.com/summary'),
    ('Amazon Web Services', '2025-10-20 06:48+00', '2025-10-20 22:00+00', 1000000000, 5, 'Latent Defect',
     'A latent race condition in DynamoDB''s automated DNS management left an empty record in us-east-1 (approx. figures).',
     FALSE, 'https://aws.amazon.com/message/101925/'),
    ('Microsoft', '2025-10-29 15:45+00', '2025-10-30 00:05+00', 100000000, 4, 'Change/Patch',
     'An inadvertent tenant configuration change in Azure Front Door (approx. figures).',
     FALSE, 'https://azure.status.microsoft/en-us/status/history/'),
    ('Cloudflare', '2025-11-18 11:20+00', '2025-11-18 17:06+00', 300000000, 5, 'Change/Patch',
     'A database permissions change doubled a Bot Management feature file and crashed core proxies (approx. figures).',
     FALSE, 'https://blog.cloudflare.com/18-november-2025-outage/')
) AS x (org, st, en, ppl, sev, cause, stmt, cyber, url)
JOIN organizations o ON o.name = x.org;

-- CrowdStrike cascades (Jul 19 2024): airlines that went down because of it
INSERT INTO outages (org_id, start_ts, end_ts, people_affected, severity, cause_category,
                     official_statement, cyber_confirmed, cascade_of_outage_id, source_url,
                     source_type, is_historical)
SELECT o.org_id, x.st::timestamptz, x.en::timestamptz, x.ppl, x.sev, 'Third-Party Cascade', x.stmt,
       FALSE, parent.outage_id,
       'https://en.wikipedia.org/wiki/2024_CrowdStrike-related_IT_outages', 'Reported', TRUE
FROM (VALUES
    ('Delta Air Lines',   '2024-07-19 08:00+00', '2024-07-25 00:00+00', 500000, 5,
     'Crew-tracking systems failed after the CrowdStrike update; about 7,000 flights were cancelled over five days (approx. figures).'),
    ('United Airlines',   '2024-07-19 09:00+00', '2024-07-20 00:00+00', 200000, 4,
     'Ground stop and delays after the CrowdStrike update hit Windows systems (approx. figures).'),
    ('American Airlines', '2024-07-19 09:00+00', '2024-07-19 18:00+00', 150000, 4,
     'All-flights ground stop after the CrowdStrike update hit vendor systems (approx. figures).')
) AS x (org, st, en, ppl, sev, stmt)
JOIN organizations o ON o.name = x.org
JOIN outages parent
  ON parent.org_id = (SELECT org_id FROM organizations WHERE name = 'CrowdStrike')
 AND parent.start_ts::date = DATE '2024-07-19';


-- ---------------------------------------------------------------------
-- Outages, part 2: 150 modeled background outages (Illustrative) spread
-- over Jun 2021 - Oct 2026, one composite org per sector in rotation.
-- u_* are deterministic uniform(0,1) numbers built from md5.
-- ---------------------------------------------------------------------
INSERT INTO outages (org_id, start_ts, end_ts, people_affected, severity, cause_category,
                     official_statement, cyber_confirmed, source_type, is_historical)
SELECT comp.org_id,
       g.st,
       g.st + make_interval(mins => ROUND(60 * (0.5 + 40 * g.u_dur * g.u_dur))::int),
       ROUND(POWER(10, 4.5 + 3 * g.u_ppl))::bigint,
       g.sev,
       g.cause,
       'Illustrative background outage (modeled): ' || lower(g.cause) ||
       '. Stands in for the many major outages that never make national headlines.',
       g.cause = 'Cyberattack',
       'Illustrative',
       TRUE
FROM (
    SELECT i,
           TIMESTAMPTZ '2021-06-01 00:00+00'
               + make_interval(secs => ((i - 1) * 13.19 + 12 * u_t) * 86400) AS st,
           CASE WHEN u_sev < 0.20 THEN 3 WHEN u_sev < 0.90 THEN 4 ELSE 5 END AS sev,
           CASE WHEN u_c < 0.22 THEN 'Change/Patch'
                WHEN u_c < 0.42 THEN 'Latent Defect'
                WHEN u_c < 0.62 THEN 'Capacity/Legacy'
                WHEN u_c < 0.72 THEN 'Physical/Data Center'
                WHEN u_c < 0.82 THEN 'Cyberattack'
                ELSE 'Unknown' END                                        AS cause,
           u_dur, u_ppl,
           ((i - 1) % 11) + 1                                             AS comp_no
    FROM (
        SELECT i,
               ('x' || substr(md5('t'   || i), 1, 7))::bit(28)::int / 268435456.0 AS u_t,
               ('x' || substr(md5('sev' || i), 1, 7))::bit(28)::int / 268435456.0 AS u_sev,
               ('x' || substr(md5('c'   || i), 1, 7))::bit(28)::int / 268435456.0 AS u_c,
               ('x' || substr(md5('d'   || i), 1, 7))::bit(28)::int / 268435456.0 AS u_dur,
               ('x' || substr(md5('p'   || i), 1, 7))::bit(28)::int / 268435456.0 AS u_ppl
        FROM generate_series(1, 150) AS i
    ) u
) g
JOIN (SELECT org_id, ROW_NUMBER() OVER (ORDER BY org_id) AS rn
      FROM organizations WHERE name LIKE 'Composite%') comp
  ON comp.rn = g.comp_no;


-- ---------------------------------------------------------------------
-- Outages, part 3: the Nov 12-17 2026 week (times US Eastern).
-- people_affected values are estimates.
-- ---------------------------------------------------------------------
INSERT INTO outages (org_id, start_ts, end_ts, people_affected, severity, cause_category,
                     official_statement, cyber_confirmed, source_url, source_type, is_historical)
SELECT o.org_id, x.st::timestamptz, x.en::timestamptz, x.ppl, x.sev, x.cause, x.stmt, FALSE,
       x.url, 'Reported', FALSE
FROM (VALUES
    ('Microsoft', '2026-11-12 14:00-05', '2026-11-14 09:00-05', 450000000, 5, 'Latent Defect',
     'Microsoft: a latent software defect in networking gateway servers (from a July fix), plus network traffic changes and reduced server capacity. "Not a cyberattack." Affected services reached ~450M users, including OpenAI and Anthropic (estimate).',
     'https://www.nbcnews.com/news/us-news/microsoft-faa-chase-succession-tech-glitches-rattling-everyday-life-rcna609692'),
    ('Federal Aviation Administration', '2026-11-13 07:30-05', '2026-11-13 13:00-05', 300000, 5, 'Capacity/Legacy',
     'FAA: telecommunications network instability caused by excessive data traffic affecting legacy equipment, with possible issues at Texas and Arkansas facilities; nationwide ground stop. Root cause still under investigation. People affected is an estimate.',
     'https://www.nbcnews.com/news/us-news/microsoft-faa-chase-succession-tech-glitches-rattling-everyday-life-rcna609692'),
    ('Workday', '2026-11-13 10:00-05', '2026-11-14 06:00-05', 5000000, 4, 'Physical/Data Center',
     'Workday: service disruption affecting two data centers; thousands of employer customers affected. People affected (employees of customers) is an estimate.',
     'https://people.com/workday-suffers-outage-one-day-after-microsoft-faced-similar-disruption-12254513'),
    ('JPMorgan Chase', '2026-11-16 09:00-05', '2026-11-16 19:00-05', 30000000, 4, 'Latent Defect',
     'Chase: a software bug affecting an on-premises hardware system delayed transaction processing. "Not cyber-related." Normal by Monday evening. People affected is an estimate.',
     'https://apnews.com/article/bank-outage-chase-wells-fargo-truist-50fee2693c22f597fa6ca51a97ef2cda'),
    ('United Airlines', '2026-11-16 06:00-05', '2026-11-16 14:00-05', 250000, 4, 'Unknown',
     'United: a "software issue" affected crew-facing apps, flight planning software, weather and other systems. No further cause given, so cause is Unknown. People affected is an estimate.',
     'https://www.cnn.com/2026/11/16/us/united-airlines-outage'),
    ('National Security Agency', '2026-11-17 08:00-05', '2026-11-20 12:00-05', 30000, 4, 'Change/Patch',
     'NSA: the handling of software updates for vulnerabilities in PHP crashed NSANet; staff were limited to Fort Meade for about three days. No evidence of a cyberattack. People affected is an estimate.',
     'https://edition.cnn.com/2026/11/20/politics/nsa-highly-classified-network-outage-resolved'),
    ('Apple', '2026-11-17 12:00-05', NULL, 100000000, 4, 'Change/Patch',
     'Apple: iCloud, Apple Pay, App Store, Apple Music and AppleCare problems starting around noon EST, caused by an internal update. "Not a cyberattack." Still ongoing in this dataset. People affected is an estimate.',
     'https://www.reuters.com/business/retail-consumer/apple-works-restore-services-after-outage-caused-by-internal-update-2026-11-17/')
) AS x (org, st, en, ppl, sev, cause, stmt, url)
JOIN organizations o ON o.name = x.org;

-- The bank wave: modeled as cascades of the Chase outage (Illustrative link)
INSERT INTO outages (org_id, start_ts, end_ts, people_affected, severity, cause_category,
                     official_statement, cyber_confirmed, cascade_of_outage_id, source_url,
                     source_type, is_historical)
SELECT o.org_id, x.st::timestamptz, x.en::timestamptz, x.ppl, 4, 'Third-Party Cascade',
       x.stmt || ' Linking this outage to the Chase event as a cascade is an Illustrative modeling choice, not a reported fact. People affected is an estimate.',
       FALSE, chase.outage_id,
       'https://www.cbsnews.com/news/banks-online-service-outages-jpmorgan-chase-bank-of-america-wells-fargo/',
       'Reported', FALSE
FROM (VALUES
    ('Bank of America', '2026-11-16 10:30-05', '2026-11-17 06:00-05', 8000000,
     'Customers reported problems accessing accounts; some Zelle payments were delayed. Bank of America said its own systems were not directly affected.'),
    ('Wells Fargo',     '2026-11-16 10:45-05', '2026-11-17 08:00-05', 7000000,
     'Customers reported problems accessing accounts and processing transactions; some Zelle payments were delayed.'),
    ('U.S. Bank',       '2026-11-16 11:15-05', '2026-11-16 22:00-05', 2000000,
     'Customers reported account-access problems. U.S. Bank said its own systems were not directly affected.'),
    ('Truist',          '2026-11-16 11:30-05', '2026-11-17 02:00-05', 1500000,
     'Customers reported problems accessing accounts and delayed Zelle payments.'),
    ('Capital One',     '2026-11-16 12:00-05', '2026-11-17 09:00-05', 6000000,
     'Customers reported account-access problems. Capital One said its own systems were not directly affected; the Zelle operator said its platform stayed operational.')
) AS x (org, st, en, ppl, stmt)
JOIN organizations o ON o.name = x.org
JOIN outages chase
  ON chase.org_id = (SELECT org_id FROM organizations WHERE name = 'JPMorgan Chase')
 AND chase.is_historical = FALSE;


-- ---------------------------------------------------------------------
-- CVEs: four real ones (Reported) and 2026 ids that are Illustrative.
-- ---------------------------------------------------------------------
INSERT INTO cves (cve_code, published_date, cvss, ai_discovered, kev_listed, product, source_type) VALUES
    ('CVE-2021-44228', '2021-12-10', 10.0, FALSE, TRUE,  'Apache Log4j (Log4Shell)',              'Reported'),
    ('CVE-2023-4966',  '2023-10-10',  9.4, FALSE, TRUE,  'Citrix NetScaler (Citrix Bleed)',       'Reported'),
    ('CVE-2024-3400',  '2024-04-12', 10.0, FALSE, TRUE,  'Palo Alto PAN-OS GlobalProtect',        'Reported'),
    ('CVE-2024-6387',  '2024-07-01',  8.1, FALSE, FALSE, 'OpenSSH server (regreSSHion)',          'Reported'),
    ('CVE-2026-41020', '2026-11-01',  7.5, TRUE,  FALSE, 'Network gateway firmware',              'Illustrative'),
    ('CVE-2026-41377', '2026-11-02',  8.8, TRUE,  TRUE,  'Enterprise VPN appliance',              'Illustrative'),
    ('CVE-2026-42115', '2026-11-03',  6.5, FALSE, FALSE, 'Java web framework',                    'Illustrative'),
    ('CVE-2026-42902', '2026-11-04',  9.1, TRUE,  TRUE,  'Identity provider SAML library',        'Illustrative'),
    ('CVE-2026-43318', '2026-11-05',  5.3, TRUE,  FALSE, 'Container runtime',                     'Illustrative'),
    ('CVE-2026-44001', '2026-11-06',  7.8, FALSE, FALSE, 'Mobile OS kernel',                      'Illustrative'),
    ('CVE-2026-44650', '2026-11-07',  8.1, TRUE,  FALSE, 'Router operating system',               'Illustrative'),
    ('CVE-2026-45233', '2026-11-08',  9.8, TRUE,  TRUE,  'Mail transfer agent',                   'Illustrative'),
    ('CVE-2026-45790', '2026-11-09',  6.1, FALSE, FALSE, 'Web content management system',        'Illustrative'),
    ('CVE-2026-46204', '2026-11-10',  7.2, TRUE,  FALSE, 'Hypervisor management console',         'Illustrative'),
    ('CVE-2026-46811', '2026-11-10',  8.6, TRUE,  TRUE,  'Load balancer control plane',           'Illustrative'),
    ('CVE-2026-47102', '2026-11-12',  7.4, TRUE,  FALSE, 'Mainframe transaction middleware',      'Illustrative'),
    ('CVE-2026-47566', '2026-11-11',  5.9, FALSE, FALSE, 'TLS library',                           'Illustrative'),
    ('CVE-2026-48003', '2026-11-12',  8.2, TRUE,  FALSE, 'Database driver',                       'Illustrative'),
    ('CVE-2026-48817', '2026-11-14',  9.8, TRUE,  TRUE,  'PHP runtime (open source)',             'Illustrative'),
    ('CVE-2026-49120', '2026-11-15',  6.8, TRUE,  FALSE, 'Payment gateway SDK',                   'Illustrative'),
    ('CVE-2026-49544', '2026-11-16',  7.0, FALSE, FALSE, 'Flight-planning data service',          'Illustrative'),
    ('CVE-2026-50031', '2026-11-17',  9.0, TRUE,  TRUE,  'Endpoint management agent',             'Illustrative');


-- ---------------------------------------------------------------------
-- Change events, part 1: hand-entered (named orgs)
-- ---------------------------------------------------------------------
INSERT INTO change_events (org_id, change_ts, change_type, cve_row_id, rushed, description, source_type)
SELECT o.org_id, x.ts::timestamptz, x.ctype, c.cve_row_id, x.rushed, x.descr, x.src
FROM (VALUES
    -- historical triggers that were publicly reported
    ('Fastly',                          '2021-06-08 09:44+00', 'Config Change',    NULL, FALSE, 'Customer pushed a valid configuration change', 'Reported'),
    ('Meta Platforms',                  '2021-10-04 15:30+00', 'Config Change',    NULL, FALSE, 'Backbone maintenance command', 'Reported'),
    ('Amazon Web Services',             '2021-12-07 15:20+00', 'Capacity Change',  NULL, FALSE, 'Automated capacity scaling in the internal network', 'Reported'),
    ('Cloudflare',                      '2022-06-21 06:17+00', 'Config Change',    NULL, FALSE, 'Network configuration rollout to 19 data centers', 'Reported'),
    ('Rogers Communications',           '2022-07-08 08:30+00', 'Software Update',  NULL, FALSE, 'Core network maintenance update', 'Reported'),
    ('Federal Aviation Administration', '2023-01-10 21:00+00', 'Config Change',    NULL, FALSE, 'NOTAM database synchronization by contractors', 'Reported'),
    ('Microsoft',                       '2023-01-25 07:00+00', 'Hardware/Network', NULL, FALSE, 'WAN router IP address change', 'Reported'),
    ('AT&T',                            '2024-02-22 08:15+00', 'Config Change',    NULL, FALSE, 'Network element configured during expansion', 'Reported'),
    ('CrowdStrike',                     '2024-07-19 04:09+00', 'Software Update',  NULL, FALSE, 'Falcon channel file 291 content update', 'Reported'),
    ('Google Cloud',                    '2025-06-12 17:45+00', 'Config Change',    NULL, FALSE, 'Service Control policy change', 'Reported'),
    ('Microsoft',                       '2025-10-29 15:40+00', 'Config Change',    NULL, FALSE, 'Azure Front Door tenant configuration change', 'Reported'),
    ('Cloudflare',                      '2025-11-18 11:05+00', 'Config Change',    NULL, FALSE, 'Database permissions change', 'Reported'),
    -- historical patches tied to real CVEs (Illustrative timing, no outage)
    ('JPMorgan Chase',                  '2021-12-11 22:00+00', 'Security Patch',   'CVE-2021-44228', TRUE,  'Emergency Log4j patch', 'Illustrative'),
    ('Amazon Web Services',             '2021-12-11 18:00+00', 'Security Patch',   'CVE-2021-44228', TRUE,  'Emergency Log4j patch', 'Illustrative'),
    ('Truist',                          '2023-10-12 03:00+00', 'Security Patch',   'CVE-2023-4966',  TRUE,  'NetScaler patch', 'Illustrative'),
    ('U.S. Bank',                       '2024-04-14 04:00+00', 'Security Patch',   'CVE-2024-3400',  TRUE,  'Firewall hotfix', 'Illustrative'),
    -- Nov 2026 (timing Illustrative). 5 of 7 independent outages are preceded
    -- within 72h: Microsoft, Chase, United, NSA, Apple. FAA and Workday are not.
    ('Microsoft',                       '2026-11-11 20:00-05', 'Config Change',    NULL,             FALSE, 'Traffic-routing change on networking gateways', 'Illustrative'),
    ('Federal Aviation Administration', '2026-11-09 10:00-05', 'Hardware/Network', NULL,             FALSE, 'Router installation on the legacy telecom network (more than 72h before the outage)', 'Illustrative'),
    ('Workday',                         '2026-11-05 03:00-05', 'Capacity Change',  NULL,             FALSE, 'Data-center capacity rebalancing', 'Illustrative'),
    ('JPMorgan Chase',                  '2026-11-14 23:00-05', 'Software Update',  'CVE-2026-47102', TRUE,  'Transaction middleware update', 'Illustrative'),
    ('United Airlines',                 '2026-11-15 22:00-05', 'Software Update',  NULL,             FALSE, 'Crew and flight-planning app release', 'Illustrative'),
    -- CVE-2026-48817 (PHP, KEV): patched by 4 orgs within 48h
    ('Wells Fargo',                     '2026-11-15 20:00-05', 'Security Patch',   'CVE-2026-48817', TRUE,  'Emergency PHP runtime patch', 'Illustrative'),
    ('National Security Agency',        '2026-11-16 09:00-05', 'Security Patch',   'CVE-2026-48817', TRUE,  'PHP vulnerability updates across NSANet', 'Illustrative'),
    ('Delta Air Lines',                 '2026-11-16 12:00-05', 'Security Patch',   'CVE-2026-48817', TRUE,  'Emergency PHP runtime patch', 'Illustrative'),
    ('Apple',                           '2026-11-16 22:00-05', 'Security Patch',   'CVE-2026-48817', TRUE,  'Internal update including PHP runtime patch', 'Illustrative'),
    -- other Nov 2026 patching (no outage followed)
    ('Bank of America',                 '2026-11-03 02:00-05', 'Security Patch',   'CVE-2026-41377', TRUE,  'VPN appliance patch', 'Illustrative'),
    ('Capital One',                     '2026-11-05 01:00-05', 'Security Patch',   'CVE-2026-42902', TRUE,  'SAML library patch', 'Illustrative'),
    ('Google Cloud',                    '2026-11-09 03:00-05', 'Security Patch',   'CVE-2026-45233', TRUE,  'Mail transfer agent patch', 'Illustrative'),
    ('Amazon Web Services',             '2026-11-11 04:00-05', 'Security Patch',   'CVE-2026-46811', TRUE,  'Load balancer control-plane patch', 'Illustrative'),
    ('Truist',                          '2026-11-10 02:00-05', 'Software Update',  'CVE-2026-46204', FALSE, 'Hypervisor console update', 'Illustrative')
) AS x (org, ts, ctype, cve, rushed, descr, src)
JOIN organizations o ON o.name = x.org
LEFT JOIN cves c     ON c.cve_code = x.cve;

-- Change events, part 2: the modeled background. Every Change/Patch outage
-- and ~10% of Latent Defect outages get a change 2 to 62 hours before.
INSERT INTO change_events (org_id, change_ts, change_type, rushed, description, source_type)
SELECT o.org_id,
       o.start_ts - make_interval(mins => ROUND(60 * (2 + 60 * u.u_lag))::int),
       CASE WHEN o.cause_category = 'Latent Defect' THEN 'Software Update'
            WHEN u.u_type < 0.40 THEN 'Security Patch'
            WHEN u.u_type < 0.75 THEN 'Software Update'
            ELSE 'Config Change' END,
       u.u_rush < 0.30,
       'Modeled change before a background outage',
       'Illustrative'
FROM outages o
CROSS JOIN LATERAL (
    SELECT ('x' || substr(md5('lag'  || o.outage_id), 1, 7))::bit(28)::int / 268435456.0 AS u_lag,
           ('x' || substr(md5('typ'  || o.outage_id), 1, 7))::bit(28)::int / 268435456.0 AS u_type,
           ('x' || substr(md5('rush' || o.outage_id), 1, 7))::bit(28)::int / 268435456.0 AS u_rush,
           ('x' || substr(md5('ld'   || o.outage_id), 1, 7))::bit(28)::int / 268435456.0 AS u_ld
) u
WHERE o.source_type = 'Illustrative'
  AND (o.cause_category = 'Change/Patch'
       OR (o.cause_category = 'Latent Defect' AND u.u_ld < 0.10));


-- ---------------------------------------------------------------------
-- Weekly signals: 52 weeks to the week of Nov 16 2026. CVE volume is ~800
-- a week in late 2025 and climbs to ~4x by Oct-Nov 2026 (about 96k in
-- 2026, close to the ~100k NVD count cited in the brief). Major outages
-- loosely follow LAST week's CVE count. The last two weeks are the real
-- independent counts (3, then 4). Illustrative, reproducible.
-- ---------------------------------------------------------------------
INSERT INTO weekly_signals (week_start, cve_count, kev_additions, ai_cve_count, major_outages)
SELECT week_start, cve, kev, ROUND(cve * (0.05 + 0.35 * t / 46.0))::int,
       CASE WHEN week_start = DATE '2026-11-09' THEN 3
            WHEN week_start = DATE '2026-11-16' THEN 4
            ELSE GREATEST(0, ROUND(0.2 + COALESCE(LAG(cve) OVER (ORDER BY week_start), 800) / 1500.0
                                   + 1.6 * (u_o - 0.5)))::int END
FROM (
    SELECT w, t, DATE '2025-11-24' + 7 * (w - 1) AS week_start, u_o,
           ROUND(800 + 55 * t + 240 * (u_c - 0.5))::int AS cve,
           ROUND(3 + 0.35 * t + 4 * u_k)::int          AS kev
    FROM (
        SELECT w, GREATEST(0, w - 6) AS t,
               ('x' || substr(md5('wc' || w), 1, 7))::bit(28)::int / 268435456.0 AS u_c,
               ('x' || substr(md5('wk' || w), 1, 7))::bit(28)::int / 268435456.0 AS u_k,
               ('x' || substr(md5('wo' || w), 1, 7))::bit(28)::int / 268435456.0 AS u_o
        FROM generate_series(1, 52) AS w
    ) a
) b;


-- ---------------------------------------------------------------------
-- Baselines: computed from the historical library, never typed in.
-- Period: Jun 1 2021 - Oct 31 2026. One all-sector row per severity floor,
-- plus one row per sector at severity >= 4.
-- ---------------------------------------------------------------------
INSERT INTO baselines (sector_id, min_severity, outages_per_30d, change_failure_rate,
                       period_start, period_end, period_label)
SELECT NULL, s.sev,
       ROUND(COUNT(i.outage_id) * 30.0 / (DATE '2026-10-31' - DATE '2021-06-01'), 3),
       ROUND(COALESCE(AVG(CASE WHEN i.preceded_by_change THEN 1.0 ELSE 0.0 END), 0), 3),
       DATE '2021-06-01', DATE '2026-10-31', 'All sectors, Jun 2021 - Oct 2026'
FROM (VALUES (3), (4), (5)) AS s (sev)
LEFT JOIN v_independent_outages i ON i.is_historical AND i.severity >= s.sev
GROUP BY s.sev;

INSERT INTO baselines (sector_id, min_severity, outages_per_30d, change_failure_rate,
                       period_start, period_end, period_label)
SELECT sec.sector_id, 4,
       ROUND(COUNT(i.outage_id) * 30.0 / (DATE '2026-10-31' - DATE '2021-06-01'), 3),
       ROUND(COALESCE(AVG(CASE WHEN i.preceded_by_change THEN 1.0 ELSE 0.0 END), 0), 3),
       DATE '2021-06-01', DATE '2026-10-31', sec.name || ', Jun 2021 - Oct 2026'
FROM sectors sec
LEFT JOIN v_independent_outages i
       ON i.is_historical AND i.severity >= 4 AND i.sector_id = sec.sector_id
GROUP BY sec.sector_id, sec.name;


-- ---------------------------------------------------------------------
-- Cases and the outages on trial (by org name + Eastern date)
-- ---------------------------------------------------------------------
INSERT INTO cases (title, window_start, window_end, min_severity, created_on, status) VALUES
    ('Nov 12-17 2026 full week',                     '2026-11-12', '2026-11-17', 4, '2026-11-14', 'Open'),
    ('Nov 16 2026 bank wave',                        '2026-11-16', '2026-11-17', 4, '2026-11-16', 'Ruled'),
    ('Nov 12-14 2026 Microsoft + FAA + Workday',     '2026-11-12', '2026-11-14', 4, '2026-11-14', 'Ruled'),
    ('Nov 17 2026 NSA + Apple',                      '2026-11-17', '2026-11-17', 4, '2026-11-18', 'Ruled'),
    ('Nov 17 2026 Apple (single, ongoing)',          '2026-11-17', '2026-11-17', 4, '2026-11-18', 'Ruled'),
    ('Jul 2024 CrowdStrike week',                    '2024-07-18', '2024-07-21', 4, '2026-11-19', 'Ruled'),
    ('Oct 2025 cloud fortnight',                     '2025-10-18', '2025-10-31', 4, '2026-11-19', 'Ruled'),
    ('Nov 18 2025 Cloudflare (single)',              '2025-11-18', '2025-11-18', 4, '2026-11-19', 'Ruled'),
    ('Jan 2023 FAA NOTAM + Microsoft WAN',           '2023-01-10', '2023-01-25', 4, '2026-11-19', 'Ruled'),
    ('Feb 2024 Change Healthcare + AT&T',            '2024-02-21', '2024-02-22', 4, '2026-11-19', 'Ruled');

INSERT INTO case_outages (case_id, outage_id)
SELECT c.case_id, o.outage_id
FROM (VALUES
    ('Nov 12-17 2026 full week', 'Microsoft', '2026-11-12'),
    ('Nov 12-17 2026 full week', 'Federal Aviation Administration', '2026-11-13'),
    ('Nov 12-17 2026 full week', 'Workday', '2026-11-13'),
    ('Nov 12-17 2026 full week', 'JPMorgan Chase', '2026-11-16'),
    ('Nov 12-17 2026 full week', 'United Airlines', '2026-11-16'),
    ('Nov 12-17 2026 full week', 'Bank of America', '2026-11-16'),
    ('Nov 12-17 2026 full week', 'Wells Fargo', '2026-11-16'),
    ('Nov 12-17 2026 full week', 'U.S. Bank', '2026-11-16'),
    ('Nov 12-17 2026 full week', 'Truist', '2026-11-16'),
    ('Nov 12-17 2026 full week', 'Capital One', '2026-11-16'),
    ('Nov 12-17 2026 full week', 'National Security Agency', '2026-11-17'),
    ('Nov 12-17 2026 full week', 'Apple', '2026-11-17'),
    ('Nov 16 2026 bank wave', 'JPMorgan Chase', '2026-11-16'),
    ('Nov 16 2026 bank wave', 'Bank of America', '2026-11-16'),
    ('Nov 16 2026 bank wave', 'Wells Fargo', '2026-11-16'),
    ('Nov 16 2026 bank wave', 'U.S. Bank', '2026-11-16'),
    ('Nov 16 2026 bank wave', 'Truist', '2026-11-16'),
    ('Nov 16 2026 bank wave', 'Capital One', '2026-11-16'),
    ('Nov 12-14 2026 Microsoft + FAA + Workday', 'Microsoft', '2026-11-12'),
    ('Nov 12-14 2026 Microsoft + FAA + Workday', 'Federal Aviation Administration', '2026-11-13'),
    ('Nov 12-14 2026 Microsoft + FAA + Workday', 'Workday', '2026-11-13'),
    ('Nov 17 2026 NSA + Apple', 'National Security Agency', '2026-11-17'),
    ('Nov 17 2026 NSA + Apple', 'Apple', '2026-11-17'),
    ('Nov 17 2026 Apple (single, ongoing)', 'Apple', '2026-11-17'),
    ('Jul 2024 CrowdStrike week', 'CrowdStrike', '2024-07-19'),
    ('Jul 2024 CrowdStrike week', 'Delta Air Lines', '2024-07-19'),
    ('Jul 2024 CrowdStrike week', 'United Airlines', '2024-07-19'),
    ('Jul 2024 CrowdStrike week', 'American Airlines', '2024-07-19'),
    ('Oct 2025 cloud fortnight', 'Amazon Web Services', '2025-10-20'),
    ('Oct 2025 cloud fortnight', 'Microsoft', '2025-10-29'),
    ('Nov 18 2025 Cloudflare (single)', 'Cloudflare', '2025-11-18'),
    ('Jan 2023 FAA NOTAM + Microsoft WAN', 'Federal Aviation Administration', '2023-01-10'),
    ('Jan 2023 FAA NOTAM + Microsoft WAN', 'Microsoft', '2023-01-25'),
    ('Feb 2024 Change Healthcare + AT&T', 'Change Healthcare', '2024-02-21'),
    ('Feb 2024 Change Healthcare + AT&T', 'AT&T', '2024-02-22')
) AS x (case_title, org, d)
JOIN cases c         ON c.title = x.case_title
JOIN organizations g ON g.name = x.org
JOIN outages o       ON o.org_id = g.org_id
                    AND (o.start_ts AT TIME ZONE 'America/New_York')::date = x.d::date;


-- ---------------------------------------------------------------------
-- Verdicts: one pre-written ruling per case (the full week has two, to
-- show the ruling changing as outages arrived). The numbers were computed
-- by stats.py on this exact data, so "Re-try the case" reproduces them.
-- ---------------------------------------------------------------------
INSERT INTO verdicts (case_id, ruled_at, ruling, p_timing, p_shared_vendor, top_vendor_id, p_trigger,
                      top_cve_row_id, fingerprint_cohesion, p_fingerprint, relatedness_index, p_fisher,
                      explanation, generated_by)
SELECT c.case_id, x.ruled_at::timestamptz, x.ruling, x.pt, x.pv, ven.vendor_id, x.pg, cv.cve_row_id,
       x.coh, x.pf, x.ri, x.pfi, x.expl, 'LLM'
FROM (VALUES
    ('Nov 12-17 2026 full week', '2026-11-14 18:00-05', 'Unexplained Cluster', 0.0013896698704750768, 0.42525, 'Equinix', 0.6743393279999998, NULL, -0.01817868488206029, 0.6316368363163684, 36.8, 0.01572699603647092, 'Ruling so far: Unexplained Cluster. With the first three outages in (Microsoft, the FAA and Workday), the timing is already unusual (p = 0.001), but there is no shared vendor (p = 0.425) and only one of three followed a known change (p = 0.674). The case stays open: the court will re-try it as new outages file in.'),
    ('Nov 12-17 2026 full week', '2026-11-18 09:00-05', 'Common Pressure', 5.273941866297151e-14, 1.0, 'Amazon Web Services', 0.034118097054329735, 'CVE-2026-48817', 0.2819711233160139, 0.0007999200079992001, 99.9, 1.0999506158229137e-12, 'Ruling: Common Pressure. Twelve organizations went down in six days when about 0.43 outages would be normal for a window that size (p = 5.3e-14); even counting only the 7 independent events, the odds are 1 in 3.2 million, so this was not a coincidence. No single vendor explains it: the most shared one, Amazon Web Services, reaches 6 of 12 organizations, about what market share predicts (corrected p = 1.000). What the outages share is timing after changes: 5 of 7 independent outages followed a change within 72 hours, against about 2.2 expected from the 31% background rate (p = 0.034), and the KEV-listed PHP flaw CVE-2026-48817 appears in changes at 3 of the organizations. Change logs showing that the FAA and Workday outages also followed changes would strengthen this ruling; confirmed shared infrastructure behind Microsoft, Apple and the banks would move it toward Common Cause.'),
    ('Nov 16 2026 bank wave', '2026-11-17 10:00-05', 'Common Cause', 1.0322885807658467e-08, 0.006560999999999998, 'Zelle (Early Warning Services)', 0.312, NULL, 0.7985972038685574, 9.999000099990002e-05, 100.0, 6.9241919174225624e-09, 'Ruling: Common Cause. Six banks went down within about a day, when 0.14 outages would be normal for two days (p = 1.0e-08). All 6 of them depend on Zelle (Early Warning Services), a rail used by about 30% of large organizations, so chance alone gives p = 7.3e-04, or 0.007 after correcting for the 9 vendors tested. Only Chase is an independent event, so the change test cannot say much (p = 0.312). Several banks said their own systems were not affected, which fits a shared upstream failure. Evidence that the Zelle operator or another shared processor had no incident that day would weaken this ruling.'),
    ('Nov 12-14 2026 Microsoft + FAA + Workday', '2026-11-14 18:30-05', 'Unexplained Cluster', 0.0013896698704750768, 0.42525, 'Equinix', 0.6743393279999998, NULL, -0.01817868488206029, 0.6316368363163684, 36.8, 0.01572699603647092, 'Ruling: Unexplained Cluster. Three major outages in three days is unusual: about 0.21 would be normal (p = 0.001). But no shared vendor stands out (top: Equinix, 2 of 3, corrected p = 0.425), and only 1 of 3 outages followed a known change (p = 0.674). The court cannot name a connection yet. Collect change logs from the FAA and Workday and confirm the Illustrative dependency data; either could turn this into Common Pressure or Common Cause.'),
    ('Nov 17 2026 NSA + Apple', '2026-11-18 11:00-05', 'Unexplained Cluster', 0.002423138741644695, 0.6768, 'Google Cloud', 0.097344, 'CVE-2026-48817', 0.0793459351152142, 0.49645035496450357, 50.4, 0.007656264113338549, 'Ruling: Unexplained Cluster. Two major outages on the same day is unusual (p = 0.002), and both followed patches for the same KEV-listed PHP flaw, CVE-2026-48817. With only two events, though, 2 of 2 changes is not enough evidence on its own (p = 0.097 against a 31% background rate), and the two share no vendor (p = 0.677). Read this together with the full-week case, where the same pattern across seven outages is significant. Apple''s root-cause report naming the patch would settle it.'),
    ('Nov 17 2026 Apple (single, ongoing)', '2026-11-18 11:30-05', 'Coincidence', 0.06880272224208267, 0.24, 'Google Cloud', 0.312, NULL, NULL, NULL, NULL, 0.10379266881016269, 'Ruling: Coincidence. A single outage cannot be a cluster: one major outage in a day happens about 7% of the time (p = 0.069). Apple''s outage is still ongoing in this dataset and did follow a rushed security patch, so it belongs in the full-week case, where the pattern across organizations can be tested. Re-try this case if Apple reports a shared vendor or cause.'),
    ('Jul 2024 CrowdStrike week', '2026-11-19 12:00-05', 'Common Cause', 0.00021948860491592274, 0.018500000000000003, 'CrowdStrike', 0.312, NULL, 0.3523026793327859, 0.04079592040795921, 95.9, 0.00013526926168010796, 'Ruling: Common Cause. Four organizations went down on July 19, 2024, when about 0.29 outages would be normal for the window (p = 2.2e-04). 3 of the 4 depend on CrowdStrike, a vendor used by about 10% of large organizations: p = 0.004 by chance, 0.019 after correction. This is the textbook case the court should catch: one faulty update at one vendor, many organizations down. The match with public reporting is a check that the method works.'),
    ('Oct 2025 cloud fortnight', '2026-11-19 12:00-05', 'Coincidence', 0.26349717591762317, 0.0675, 'Equinix', 0.526656, NULL, 0.772054303389204, 0.009499050094990502, 99.1, 0.15528421565483166, 'Ruling: Coincidence. Two large cloud outages in two weeks sounds alarming, but about 1.00 major outages are normal in a 14-day window, so two is not unusual (p = 0.263). They also had different causes: a latent DNS race condition at AWS and a configuration change at Azure Front Door. The two do look alike (Relatedness 99/100), because both are cloud platform failures, but similar is not connected.'),
    ('Nov 18 2025 Cloudflare (single)', '2026-11-19 12:00-05', 'Coincidence', 0.06880272224208267, 0.15, 'Equinix', 0.312, NULL, NULL, NULL, NULL, 0.07471261302828883, 'Ruling: Coincidence. One outage cannot be a cluster (p = 0.069). Cloudflare''s November 18, 2025 outage was large and followed a database permissions change, but it stands alone in its window. It remains in the historical library as part of the background rate the court compares new clusters against.'),
    ('Jan 2023 FAA NOTAM + Microsoft WAN', '2026-11-19 12:00-05', 'Coincidence', 0.3157863569953124, 0.11249999999999999, 'Equinix', 0.097344, NULL, 0.4177016209706415, 0.16278372162783722, 83.7, 0.07858647177924731, 'Ruling: Coincidence. The FAA NOTAM failure and the Microsoft WAN outage were 15 days apart, and about 1.14 major outages are normal in a 16-day window (p = 0.316). Both followed changes (2 of 2), but with two events that is weak evidence (p = 0.097). Two change-driven outages in a fortnight is ordinary background.'),
    ('Feb 2024 Change Healthcare + AT&T', '2026-11-19 12:00-05', 'Unexplained Cluster', 0.009246654987619748, 0.8325, 'Equinix', 0.526656, NULL, 0.2758597365311145, 0.28617138286171384, 71.4, 0.08788176517096769, 'Ruling: Unexplained Cluster. Change Healthcare and AT&T went down a day apart, which is unusual (p = 0.009), but they share no vendor (p = 0.833) and only one followed a change (p = 0.527). One was a confirmed ransomware attack and the other a misconfiguration, so the likeliest story is two unrelated failures. A threat-intelligence link between them would change the ruling.')
) AS x (title, ruled_at, ruling, pt, pv, vendor, pg, cve, coh, pf, ri, pfi, expl)
JOIN cases c         ON c.title = x.title
LEFT JOIN vendors ven ON ven.name = x.vendor
LEFT JOIN cves cv     ON cv.cve_code = x.cve;


-- ---------------------------------------------------------------------
-- Live-feed panel and sync log: example rows (Illustrative) so the
-- dashboard isn't empty before the first real /sync.
-- ---------------------------------------------------------------------
INSERT INTO external_incidents (source, external_id, title, scope, started_at, ended_at, url, source_type, pulled_at) VALUES
    ('Cloudflare Radar', 'seed-01', 'Illustrative: regional power outage reduces traffic',         'US-TX',              '2026-11-02 14:00+00', '2026-11-02 19:00+00', NULL, 'Illustrative', '2026-11-18 12:00+00'),
    ('Cloudflare Radar', 'seed-02', 'Illustrative: cable cut disrupts connectivity',                'Undersea cable',     '2026-11-05 03:00+00', '2026-11-06 10:00+00', NULL, 'Illustrative', '2026-11-18 12:00+00'),
    ('Cloudflare Radar', 'seed-03', 'Illustrative: major cloud provider traffic drop',              'AS8075',             '2026-11-12 19:10+00', '2026-11-14 14:00+00', NULL, 'Illustrative', '2026-11-18 12:00+00'),
    ('Cloudflare Radar', 'seed-04', 'Illustrative: carrier routing incident',                       'US-AR',              '2026-11-13 12:20+00', '2026-11-13 18:00+00', NULL, 'Illustrative', '2026-11-18 12:00+00'),
    ('Cloudflare Radar', 'seed-05', 'Illustrative: government-directed shutdown',                   'Non-US',             '2026-11-14 06:00+00', '2026-11-15 06:00+00', NULL, 'Illustrative', '2026-11-18 12:00+00'),
    ('Cloudflare Radar', 'seed-06', 'Illustrative: payments traffic anomaly',                       'US banking ASNs',    '2026-11-16 15:00+00', '2026-11-17 13:00+00', NULL, 'Illustrative', '2026-11-18 12:00+00'),
    ('Cloudflare Radar', 'seed-07', 'Illustrative: consumer cloud traffic drop',                    'AS714',              '2026-11-17 17:00+00', NULL,                  NULL, 'Illustrative', '2026-11-18 12:00+00'),
    ('Statuspage',       'seed-08', 'Illustrative: degraded API performance',                       'Identity provider',  '2026-11-10 09:00+00', '2026-11-10 11:30+00', NULL, 'Illustrative', '2026-11-18 12:00+00'),
    ('Statuspage',       'seed-09', 'Illustrative: elevated error rates in one region',             'Developer platform', '2026-11-15 21:00+00', '2026-11-15 23:00+00', NULL, 'Illustrative', '2026-11-18 12:00+00'),
    ('Statuspage',       'seed-10', 'Illustrative: scheduled maintenance overran',                  'Messaging service',  '2026-11-16 04:00+00', '2026-11-16 07:00+00', NULL, 'Illustrative', '2026-11-18 12:00+00');

INSERT INTO feed_pulls (source, pulled_at, rows_added, ok, message) VALUES
    ('CISA KEV',         '2026-11-03 12:00+00', 4,  TRUE,  'Example pull (illustrative seed row)'),
    ('NVD',              '2026-11-03 12:01+00', 38, TRUE,  'Example pull (illustrative seed row)'),
    ('CISA KEV',         '2026-11-10 12:00+00', 6,  TRUE,  'Example pull (illustrative seed row)'),
    ('NVD',              '2026-11-10 12:01+00', 41, TRUE,  'Example pull (illustrative seed row)'),
    ('Cloudflare Radar', '2026-11-10 12:02+00', 0,  FALSE, 'No CLOUDFLARE_API_TOKEN set; kept the seeded panel (illustrative seed row)'),
    ('Statuspage',       '2026-11-10 12:03+00', 2,  TRUE,  'Example pull (illustrative seed row)'),
    ('CISA KEV',         '2026-11-17 12:00+00', 9,  TRUE,  'Example pull (illustrative seed row)'),
    ('NVD',              '2026-11-17 12:01+00', 0,  FALSE, 'NVD rate limit (HTTP 403); try again in 30 seconds (illustrative seed row)'),
    ('NVD',              '2026-11-17 12:05+00', 57, TRUE,  'Example pull (illustrative seed row)'),
    ('Statuspage',       '2026-11-18 12:00+00', 1,  TRUE,  'Example pull (illustrative seed row)');


-- ---------------------------------------------------------------------
-- Check your work: row counts per table
-- ---------------------------------------------------------------------
SELECT 'sectors' AS tbl, COUNT(*) AS n FROM sectors
UNION ALL SELECT 'organizations', COUNT(*) FROM organizations
UNION ALL SELECT 'vendors', COUNT(*) FROM vendors
UNION ALL SELECT 'dependencies', COUNT(*) FROM dependencies
UNION ALL SELECT 'vendor_dependencies', COUNT(*) FROM vendor_dependencies
UNION ALL SELECT 'outages', COUNT(*) FROM outages
UNION ALL SELECT 'cves', COUNT(*) FROM cves
UNION ALL SELECT 'change_events', COUNT(*) FROM change_events
UNION ALL SELECT 'weekly_signals', COUNT(*) FROM weekly_signals
UNION ALL SELECT 'baselines', COUNT(*) FROM baselines
UNION ALL SELECT 'cases', COUNT(*) FROM cases
UNION ALL SELECT 'case_outages', COUNT(*) FROM case_outages
UNION ALL SELECT 'verdicts', COUNT(*) FROM verdicts
UNION ALL SELECT 'external_incidents', COUNT(*) FROM external_incidents
UNION ALL SELECT 'feed_pulls', COUNT(*) FROM feed_pulls;

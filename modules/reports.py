"""Reports: analytical SQL queries, each with a caption, a table, a chart and the SQL itself.

Plain parameterized psycopg SQL (CTEs, window functions, a recursive view,
GROUP BY / HAVING, CASE). One bad query shows an error in its own card and
never takes the page down.
"""
from datetime import date, datetime
from decimal import Decimal

import psycopg
from flask import Blueprint, render_template, request

import db
import evidence

bp = Blueprint("reports", __name__)

NOV_START, NOV_END = "2026-11-12", "2026-11-17"

# ---------------------------------------------------------------------
# The queries
# ---------------------------------------------------------------------

SQL_SECTOR = """\
SELECT sector,
       COUNT(*) FILTER (WHERE NOT is_historical)                         AS nov_outages,
       COALESCE(SUM(people_affected) FILTER (WHERE NOT is_historical), 0) AS nov_people,
       ROUND(AVG(impact_score) FILTER (WHERE NOT is_historical), 2)      AS nov_avg_impact,
       COUNT(*) FILTER (WHERE is_historical)                             AS library_outages,
       COALESCE(SUM(people_affected) FILTER (WHERE is_historical), 0)    AS library_people,
       ROUND(AVG(impact_score) FILTER (WHERE is_historical), 2)          AS library_avg_impact
FROM v_outage_enriched
GROUP BY sector
ORDER BY nov_outages DESC, library_outages DESC;"""

SQL_GAPS = """\
WITH gaps AS (
    SELECT date_trunc('month', start_ts AT TIME ZONE 'America/New_York')::date AS month,
           is_historical,
           hours_since_prev_outage AS gap_h      -- LAG() over independent outages, in the view
    FROM v_independent_outages
    WHERE hours_since_prev_outage IS NOT NULL
),
library AS (SELECT AVG(gap_h) AS avg_gap_h FROM gaps WHERE is_historical)
SELECT to_char(g.month, 'YYYY-MM')                    AS month,
       COUNT(*)                                       AS gaps_counted,
       ROUND(AVG(g.gap_h), 1)                         AS mean_hours_between,
       ROUND(l.avg_gap_h, 1)                          AS library_average,
       CASE WHEN AVG(g.gap_h) < 0.5 * l.avg_gap_h THEN 'much faster than normal'
            WHEN AVG(g.gap_h) < l.avg_gap_h       THEN 'faster than normal'
            ELSE 'normal or slower' END               AS reading
FROM gaps g CROSS JOIN library l
GROUP BY g.month, l.avg_gap_h
ORDER BY g.month;"""

SQL_LAG = """\
WITH preceded AS (
    SELECT CASE WHEN is_historical THEN 'Library' ELSE 'Nov 2026' END AS period,
           CASE WHEN change_lag_hours <  6 THEN '0-6 h'
                WHEN change_lag_hours < 24 THEN '6-24 h'
                WHEN change_lag_hours < 48 THEN '24-48 h'
                ELSE '48-72 h' END                                   AS bucket,
           CASE WHEN change_lag_hours <  6 THEN 1
                WHEN change_lag_hours < 24 THEN 2
                WHEN change_lag_hours < 48 THEN 3 ELSE 4 END         AS ord
    FROM v_independent_outages
    WHERE preceded_by_change
)
SELECT bucket,
       COUNT(*) FILTER (WHERE period = 'Library')  AS library_outages,
       ROUND(100.0 * COUNT(*) FILTER (WHERE period = 'Library')
             / NULLIF(SUM(COUNT(*) FILTER (WHERE period = 'Library')) OVER (), 0), 1) AS library_pct,
       COUNT(*) FILTER (WHERE period = 'Nov 2026') AS nov_outages,
       ROUND(100.0 * COUNT(*) FILTER (WHERE period = 'Nov 2026')
             / NULLIF(SUM(COUNT(*) FILTER (WHERE period = 'Nov 2026')) OVER (), 0), 1) AS nov_pct
FROM preceded
GROUP BY bucket, ord
ORDER BY ord;"""

SQL_VENDOR = """\
WITH crit AS (
    SELECT COUNT(*) AS total FROM organizations WHERE is_critical_infra
),
reach AS (                 -- v_shared_upstream is a recursive CTE view (hops = 1 is direct)
    SELECT u.vendor_id, u.vendor_name, u.vendor_type,
           COUNT(DISTINCT u.org_id) FILTER (WHERE u.hops = 1)  AS direct_orgs,
           COUNT(DISTINCT u.org_id) FILTER (WHERE u.hops >= 2) AS indirect_orgs,
           COUNT(DISTINCT u.org_id)                            AS total_orgs
    FROM v_shared_upstream u
    JOIN organizations o ON o.org_id = u.org_id
    WHERE o.is_critical_infra
    GROUP BY u.vendor_id, u.vendor_name, u.vendor_type
)
SELECT RANK() OVER (ORDER BY r.total_orgs DESC)    AS rank,
       r.vendor_name, r.vendor_type,
       r.direct_orgs, r.indirect_orgs, r.total_orgs,
       ROUND(100.0 * r.total_orgs / c.total, 1)    AS share_of_critical_pct
FROM reach r CROSS JOIN crit c
ORDER BY rank, r.vendor_name
LIMIT 12;"""

SQL_CASCADE_PERIOD = """\
SELECT CASE WHEN is_historical THEN to_char(start_ts AT TIME ZONE 'America/New_York', 'YYYY')
            ELSE to_char(start_ts AT TIME ZONE 'America/New_York', 'Mon YYYY') END AS period,
       COUNT(*)                                                 AS outage_rows,
       COUNT(*) FILTER (WHERE cascade_of_outage_id IS NOT NULL) AS cascade_rows,
       ROUND(100.0 * COUNT(*) FILTER (WHERE cascade_of_outage_id IS NOT NULL)
             / COUNT(*), 1)                                     AS cascade_share_pct
FROM outages
GROUP BY 1, is_historical
ORDER BY is_historical DESC, MIN(start_ts);"""

SQL_CASCADE_WINDOW = """\
-- reported events: each independent outage, plus each cascade wave counted once
-- (the 5 banks are one "bank wave" event, separate from the Chase outage itself)
SELECT COUNT(*)                                                    AS outage_rows,
       COUNT(*) FILTER (WHERE cascade_of_outage_id IS NULL)
         + COUNT(DISTINCT cascade_of_outage_id)                    AS reported_events,
       COUNT(*) FILTER (WHERE cascade_of_outage_id IS NULL)        AS independent_rows,
       COUNT(*) FILTER (WHERE cascade_of_outage_id IS NOT NULL)    AS cascade_rows
FROM outages
WHERE NOT is_historical
  AND (start_ts AT TIME ZONE 'America/New_York')::date BETWEEN %s AND %s;"""

SQL_SEVERITY = """\
WITH lib AS (
    SELECT COALESCE(sector, 'ALL SECTORS') AS sector,
           COUNT(*) AS n, AVG(severity) AS sev, AVG(impact_score) AS impact,
           AVG((cause_category = 'Cyberattack')::int) AS cyber,
           AVG(preceded_by_change::int)                AS chg
    FROM v_outage_enriched WHERE is_historical
    GROUP BY ROLLUP (sector)
    HAVING COUNT(*) >= 3                       -- only sectors with enough history
),
nov AS (
    SELECT COALESCE(sector, 'ALL SECTORS') AS sector,
           COUNT(*) AS n, AVG(severity) AS sev, AVG(impact_score) AS impact,
           AVG((cause_category = 'Cyberattack')::int) AS cyber,
           AVG(preceded_by_change::int)                AS chg
    FROM v_outage_enriched WHERE NOT is_historical
    GROUP BY ROLLUP (sector)
)
SELECT l.sector,
       l.n AS library_n,  ROUND(l.sev, 2) AS library_sev,    ROUND(l.impact, 2) AS library_impact,
       ROUND(100 * l.cyber) AS library_cyber_pct,            ROUND(100 * l.chg) AS library_change_pct,
       n.n AS nov_n,      ROUND(n.sev, 2) AS nov_sev,        ROUND(n.impact, 2) AS nov_impact,
       ROUND(100 * n.cyber) AS nov_cyber_pct,                ROUND(100 * n.chg) AS nov_change_pct,
       CASE WHEN n.sector IS NULL            THEN 'no Nov 2026 outage'
            WHEN n.sev - l.sev >= 0.5        THEN 'Nov 2026 worse'
            WHEN n.sev - l.sev <= -0.5       THEN 'Nov 2026 milder'
            ELSE 'similar' END                                  AS verdict
FROM lib l
LEFT JOIN nov n ON n.sector = l.sector
ORDER BY (l.sector = 'ALL SECTORS') DESC, l.n DESC;"""

SQL_SCENARIO = """\
SELECT o.outage_id, o.org_name, o.sector, o.severity, o.cause_category,
       to_char(o.start_ts AT TIME ZONE 'America/New_York', 'Mon DD HH24:MI') AS start_et,
       MIN(u.hops) AS hops_to_vendor,
       COUNT(*) OVER () AS outages_explained
FROM v_outage_enriched o
JOIN v_shared_upstream u ON u.org_id = o.org_id AND u.vendor_id = %s
WHERE NOT o.is_historical AND o.severity >= %s
GROUP BY o.outage_id, o.org_name, o.sector, o.severity, o.cause_category, o.start_ts
ORDER BY o.start_ts;"""


def _is_nov(row, key="month"):
    return str(row.get(key, "")).startswith("2026-11")


def _fmt(v):
    if v is None:
        return "–"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int,)):
        return f"{v:,}"
    if isinstance(v, (float, Decimal)):
        f = float(v)
        return f"{int(f):,}" if f == int(f) else f"{f:,.2f}".rstrip("0").rstrip(".")
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return str(v)


REPORTS = [
    {"id": "sector", "title": "1. Outages and people affected by sector",
     "caption": "Which sectors keep failing, and is Nov 2026 hitting the same places the library says it should?",
     "sql": SQL_SECTOR, "params": (),
     "chart": {"type": "bar", "label": "sector", "pct": True,
               "series": [("nov_outages", "Nov 2026 (share of outages)", "#f5a524"),
                          ("library_outages", "Library (share of outages)", "#60a5fa")]}},
    {"id": "gaps", "title": "2. Mean hours between independent outages, by month",
     "caption": "The watchdog's core question: is the time between failures shorter than normal?",
     "sql": SQL_GAPS, "params": (),
     "chart": {"type": "bar", "label": "month",
               "series": [("mean_hours_between", "Mean hours between outages", "#60a5fa")],
               "highlight": "2026-11", "line": "library_average", "line_label": "Library average"},
     "hl": _is_nov},
    {"id": "lag", "title": "3. Change-to-failure lag (hours from change to outage)",
     "caption": "If a change caused the failure it usually fails fast; a lag shifted earlier than normal points to a shared rushed patch.",
     "sql": SQL_LAG, "params": (),
     "chart": {"type": "bar", "label": "bucket",
               "series": [("library_pct", "Library %", "#60a5fa"), ("nov_pct", "Nov 2026 %", "#f5a524")]}},
    {"id": "vendor", "title": "4. Vendor concentration across critical infrastructure",
     "caption": "One vendor reaching many critical organizations is a single point of failure that a cluster of outages could share.",
     "sql": SQL_VENDOR, "params": (),
     "chart": {"type": "bar", "label": "vendor_name", "horizontal": True,
               "series": [("direct_orgs", "Direct (1 hop)", "#f5a524"), ("indirect_orgs", "Indirect (2+ hops)", "#c084fc")],
               "stacked": True}},
    {"id": "cascade", "title": "5. Cascade share and the Nov 12-17 count",
     "caption": "Cascades are an organization going down because of someone else; counting them as separate events overstates how many independent failures happened.",
     "sql": SQL_CASCADE_PERIOD, "params": (),
     "chart": {"type": "bar", "label": "period",
               "series": [("cascade_share_pct", "Cascade share of outage rows (%)", "#fb7185")]},
     "extra": {"title": "Nov 12-17 2026: rows vs reported events vs independent", "sql": SQL_CASCADE_WINDOW,
               "params": (NOV_START, NOV_END)}},
    {"id": "severity", "title": "6. Library vs Nov 2026 severity, by sector",
     "caption": "Is this week worse than what each sector normally suffers? Only sectors with at least 3 library outages are compared.",
     "sql": SQL_SEVERITY, "params": ()},
]


def _run(conn, sql, params):
    with conn.cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def _build(conn, rep):
    card = {"id": rep["id"], "title": rep["title"], "caption": rep["caption"], "sql": rep["sql"],
            "error": None, "cols": [], "rows": [], "chart": None, "extra": None, "hl": []}
    try:
        rows = _run(conn, rep["sql"], rep["params"])
        card["cols"] = list(rows[0].keys()) if rows else []
        card["rows"] = [[_fmt(v) for v in r.values()] for r in rows]
        if rep.get("hl"):
            card["hl"] = [bool(rep["hl"](r)) for r in rows]
        elif rep["id"] == "severity":
            card["hl"] = [r["sector"] == "ALL SECTORS" for r in rows]
        spec = rep.get("chart")
        if spec and rows:
            card["chart"] = evidence.json_safe({
                "type": spec["type"], "horizontal": spec.get("horizontal", False),
                "stacked": spec.get("stacked", False), "pct": spec.get("pct", False),
                "labels": [r[spec["label"]] for r in rows],
                "series": [{"label": lab, "color": col, "data": [r[k] for r in rows]}
                           for k, lab, col in spec["series"]],
                "highlight": [str(r[spec["label"]]).startswith(spec["highlight"]) for r in rows] if spec.get("highlight") else None,
                "line": {"label": spec["line_label"], "data": [r[spec["line"]] for r in rows]} if spec.get("line") else None})
        if rep.get("extra"):
            ex = rep["extra"]
            erows = _run(conn, ex["sql"], ex["params"])
            card["extra"] = {"title": ex["title"], "sql": ex["sql"], "cols": list(erows[0].keys()) if erows else [],
                             "rows": [[_fmt(v) for v in r.values()] for r in erows]}
    except psycopg.Error as exc:
        conn.rollback()
        card["error"] = f"This query failed: {str(exc).splitlines()[0] if str(exc) else exc.__class__.__name__}"
    return card


@bp.route("/reports")
def index():
    conn = db.get_db()
    cards = [_build(conn, rep) for rep in REPORTS]

    # Optional 7th report: what-if a vendor fails
    vendors, scenario = [], {"vendor": None, "min_sev": 4, "error": None, "cols": [], "rows": [],
                             "sql": SQL_SCENARIO, "vendor_name": None}
    try:
        vendors = _run(conn, "SELECT vendor_id, name FROM vendors ORDER BY name;", ())
    except psycopg.Error:
        conn.rollback()
    raw_v, raw_s = request.args.get("vendor", ""), request.args.get("min_sev", "4")
    min_sev = int(raw_s) if raw_s.isdigit() and 1 <= int(raw_s) <= 5 else 4
    scenario["min_sev"] = min_sev
    if raw_v.isdigit() and int(raw_v) < 2**31:
        vid = int(raw_v)
        scenario["vendor"] = vid
        scenario["vendor_name"] = next((v["name"] for v in vendors if v["vendor_id"] == vid), None)
        try:
            rows = _run(conn, SQL_SCENARIO, (vid, min_sev))
            scenario["cols"] = [c for c in (rows[0].keys() if rows else []) if c != "outages_explained"]
            scenario["rows"] = [[_fmt(v) for k, v in r.items() if k != "outages_explained"] for r in rows]
        except psycopg.Error as exc:
            conn.rollback()
            scenario["error"] = f"This query failed: {str(exc).splitlines()[0]}"
    elif raw_v:
        scenario["error"] = "Pick a vendor from the list."
    return render_template("reports/index.html", cards=cards, scenario=scenario, vendors=vendors)

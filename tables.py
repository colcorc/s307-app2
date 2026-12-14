"""
tables.py: the ONE place that describes your tables to the app.

Every table listed here automatically gets four pages:
    /t/<table>                 list all rows
    /t/<table>/add             add a row
    /t/<table>/<id>/edit       edit a row
    /t/<table>/<id>/delete     delete a row (button on the list page)

Domain: Coincidence Court (S307 case 2). Every cluster of outages goes on
trial; the court rules Coincidence, Common Cause, Common Pressure or
Unexplained Cluster.

Column "type" values the forms understand:
    text      one-line text box
    textarea  multi-line text box
    email     text box that must contain an @
    int       whole number
    decimal   number with decimals (add "fmt": "p" to show it as a p-value,
              or "fmt": "3" for three decimals)
    date      date picker (YYYY-MM-DD)
    datetime  timestamp with time zone, typed as text, e.g.
              2026-11-17 12:00-05 (Postgres parses it); listed in UTC
    bool      checkbox (true/false); "default": False leaves it unticked on Add
    choice    dropdown; list the allowed values in "options"
    fk        dropdown of rows from another table; name it in "ref"

Optional keys on a column:
    required: True   the form refuses an empty value
    min: 0           smallest allowed number (int and decimal only)
    show: False      hide the column on the list page (still on the form)

Optional keys on a table:
    detail: "<endpoint>"   the list page links each row (and every fk that
                           points at this table) to that page, if the
                           endpoint exists (module Blueprints are optional)
    link_column: "name"    which column carries that link
    nav: True              show the table in the main nav (others go under "Data")

Every "choice" list below matches the CHECK constraint in schema.sql.
"""

SECTORS = ["Cloud/SaaS", "Aviation", "Banking", "Government/Intel", "Consumer Tech",
           "Telecom", "Healthcare", "HR/Payroll", "Retail", "Social Media", "Cybersecurity"]
VENDOR_TYPES = ["Cloud", "CDN", "Payment Rail", "Telecom", "Software", "Data Center", "Identity"]
CRITICALITY = ["Low", "Medium", "High"]
SOURCE_TYPES = ["Reported", "Illustrative"]
CAUSES = ["Change/Patch", "Latent Defect", "Capacity/Legacy", "Physical/Data Center",
          "Third-Party Cascade", "Cyberattack", "Unknown"]
CHANGE_TYPES = ["Security Patch", "Software Update", "Config Change", "Hardware/Network",
                "Capacity Change"]
CASE_STATUS = ["Open", "Ruled"]
RULINGS = ["Coincidence", "Common Cause", "Common Pressure", "Unexplained Cluster"]
GENERATED_BY = ["LLM", "Offline Template"]
INCIDENT_SOURCES = ["Cloudflare Radar", "Statuspage"]
FEED_SOURCES = ["CISA KEV", "NVD", "Cloudflare Radar", "Statuspage"]

TABLES = {
    "outages": {
        "label": "Outages",
        "pk": "outage_id",
        "order_by": "start_ts DESC, outage_id DESC",
        "display": "(SELECT o.name FROM organizations o WHERE o.org_id = outages.org_id)"
                   " || ' · ' || to_char(start_ts AT TIME ZONE 'America/New_York', 'YYYY-MM-DD')",
        "columns": [
            {"name": "org_id", "label": "Organization", "type": "fk", "ref": "organizations", "required": True},
            {"name": "start_ts", "label": "Start (e.g. 2026-11-17 12:00-05)", "type": "datetime", "required": True},
            {"name": "end_ts", "label": "End (blank = ongoing)", "type": "datetime"},
            {"name": "people_affected", "label": "People affected", "type": "int", "min": 0},
            {"name": "severity", "label": "Severity (1-5)", "type": "int", "required": True, "min": 1},
            {"name": "cause_category", "label": "Cause", "type": "choice", "options": CAUSES, "required": True},
            {"name": "official_statement", "label": "Official statement", "type": "textarea", "show": False},
            {"name": "cyber_confirmed", "label": "Cyber confirmed", "type": "bool", "default": False},
            {"name": "cascade_of_outage_id", "label": "Cascade of", "type": "fk", "ref": "outages"},
            {"name": "source_url", "label": "Source URL", "type": "text", "show": False},
            {"name": "source_type", "label": "Source", "type": "choice", "options": SOURCE_TYPES, "required": True},
            {"name": "is_historical", "label": "Historical", "type": "bool", "default": False},
        ],
    },
    "organizations": {
        "label": "Organizations",
        "pk": "org_id",
        "order_by": "name",
        "display": "name",
        "columns": [
            {"name": "name", "label": "Name", "type": "text", "required": True},
            {"name": "sector_id", "label": "Sector", "type": "fk", "ref": "sectors", "required": True},
            {"name": "revenue_usd_b", "label": "Revenue ($B)", "type": "decimal", "min": 0},
            {"name": "customers_m", "label": "Customers (M)", "type": "decimal", "min": 0, "fmt": "3"},
            {"name": "employees_k", "label": "Employees (K)", "type": "decimal", "min": 0},
            {"name": "is_critical_infra", "label": "Critical infra", "type": "bool", "default": False},
            {"name": "hq_state", "label": "HQ state", "type": "text"},
        ],
    },
    "sectors": {
        "label": "Sectors",
        "pk": "sector_id",
        "order_by": "criticality_weight DESC, name",
        "display": "name",
        "columns": [
            {"name": "name", "label": "Name", "type": "choice", "options": SECTORS, "required": True},
            {"name": "criticality_weight", "label": "Criticality (0-1)", "type": "decimal", "required": True, "min": 0},
        ],
    },
    "vendors": {
        "label": "Vendors",
        "pk": "vendor_id",
        "order_by": "name",
        "display": "name",
        "detail": "blast.vendor_detail",
        "link_column": "name",
        "columns": [
            {"name": "name", "label": "Name", "type": "text", "required": True},
            {"name": "vendor_type", "label": "Type", "type": "choice", "options": VENDOR_TYPES, "required": True},
            {"name": "market_share", "label": "Market share (0-1)", "type": "decimal", "required": True, "min": 0, "fmt": "3"},
        ],
    },
    "dependencies": {
        "label": "Dependencies",
        "pk": "dependency_id",
        "order_by": "org_id, vendor_id",
        "display": "(SELECT o.name FROM organizations o WHERE o.org_id = dependencies.org_id)"
                   " || ' → ' || (SELECT v.name FROM vendors v WHERE v.vendor_id = dependencies.vendor_id)",
        "columns": [
            {"name": "org_id", "label": "Organization", "type": "fk", "ref": "organizations", "required": True},
            {"name": "vendor_id", "label": "Vendor", "type": "fk", "ref": "vendors", "required": True},
            {"name": "criticality", "label": "Criticality", "type": "choice", "options": CRITICALITY, "required": True},
            {"name": "source_type", "label": "Source", "type": "choice", "options": SOURCE_TYPES, "required": True},
        ],
    },
    "vendor_dependencies": {
        "label": "Vendor → vendor",
        "pk": "vendor_dependency_id",
        "order_by": "vendor_id, depends_on_vendor_id",
        "display": "'Edge #' || vendor_dependency_id",
        "columns": [
            {"name": "vendor_id", "label": "Vendor", "type": "fk", "ref": "vendors", "required": True},
            {"name": "depends_on_vendor_id", "label": "Depends on", "type": "fk", "ref": "vendors", "required": True},
        ],
    },
    "cves": {
        "label": "CVEs",
        "pk": "cve_row_id",
        "order_by": "published_date DESC, cve_code",
        "display": "cve_code",
        "columns": [
            {"name": "cve_code", "label": "CVE", "type": "text", "required": True},
            {"name": "published_date", "label": "Published", "type": "date", "required": True},
            {"name": "cvss", "label": "CVSS", "type": "decimal", "min": 0},
            {"name": "ai_discovered", "label": "AI-discovered", "type": "bool", "default": False},
            {"name": "kev_listed", "label": "CISA KEV", "type": "bool", "default": False},
            {"name": "product", "label": "Product", "type": "text"},
            {"name": "source_type", "label": "Source", "type": "choice", "options": SOURCE_TYPES, "required": True},
        ],
    },
    "change_events": {
        "label": "Change events",
        "pk": "change_id",
        "order_by": "change_ts DESC, change_id DESC",
        "display": "(SELECT o.name FROM organizations o WHERE o.org_id = change_events.org_id)"
                   " || ' · ' || change_type || ' · ' || to_char(change_ts AT TIME ZONE 'America/New_York', 'YYYY-MM-DD')",
        "columns": [
            {"name": "org_id", "label": "Organization", "type": "fk", "ref": "organizations", "required": True},
            {"name": "change_ts", "label": "When (e.g. 2026-11-16 09:00-05)", "type": "datetime", "required": True},
            {"name": "change_type", "label": "Type", "type": "choice", "options": CHANGE_TYPES, "required": True},
            {"name": "cve_row_id", "label": "CVE", "type": "fk", "ref": "cves"},
            {"name": "rushed", "label": "Rushed (< 72h)", "type": "bool", "default": False},
            {"name": "description", "label": "Description", "type": "text"},
            {"name": "source_type", "label": "Source", "type": "choice", "options": SOURCE_TYPES, "required": True},
        ],
    },
    "weekly_signals": {
        "label": "Weekly signals",
        "pk": "signal_id",
        "order_by": "week_start DESC",
        "display": "'Week of ' || week_start",
        "columns": [
            {"name": "week_start", "label": "Week of", "type": "date", "required": True},
            {"name": "cve_count", "label": "CVEs", "type": "int", "required": True, "min": 0},
            {"name": "kev_additions", "label": "KEV adds", "type": "int", "required": True, "min": 0},
            {"name": "ai_cve_count", "label": "AI-found CVEs", "type": "int", "required": True, "min": 0},
            {"name": "major_outages", "label": "Major outages", "type": "int", "required": True, "min": 0},
        ],
    },
    "baselines": {
        "label": "Baselines",
        "pk": "baseline_id",
        "order_by": "sector_id NULLS FIRST, min_severity",
        "display": "period_label || ' (sev ≥ ' || min_severity || ')'",
        "columns": [
            {"name": "sector_id", "label": "Sector (blank = all)", "type": "fk", "ref": "sectors"},
            {"name": "min_severity", "label": "Min severity", "type": "int", "required": True, "min": 1},
            {"name": "outages_per_30d", "label": "Outages / 30 days", "type": "decimal", "required": True, "min": 0, "fmt": "3"},
            {"name": "change_failure_rate", "label": "Change-failure rate", "type": "decimal", "required": True, "min": 0, "fmt": "3"},
            {"name": "period_start", "label": "Period start", "type": "date", "required": True},
            {"name": "period_end", "label": "Period end", "type": "date", "required": True},
            {"name": "period_label", "label": "Label", "type": "text", "required": True},
        ],
    },
    "cases": {
        "label": "Cases",
        "pk": "case_id",
        "order_by": "created_on DESC, case_id",
        "display": "title",
        "detail": "court.case_detail",
        "link_column": "title",
        "columns": [
            {"name": "title", "label": "Title", "type": "text", "required": True},
            {"name": "window_start", "label": "Window start", "type": "date", "required": True},
            {"name": "window_end", "label": "Window end", "type": "date", "required": True},
            {"name": "min_severity", "label": "Min severity", "type": "int", "required": True, "min": 1},
            {"name": "created_on", "label": "Created", "type": "date", "required": True},
            {"name": "status", "label": "Status", "type": "choice", "options": CASE_STATUS, "required": True},
        ],
    },
    "case_outages": {
        "label": "Case outages",
        "pk": "case_outage_id",
        "order_by": "case_id, outage_id",
        "display": "'Case ' || case_id || ' · outage ' || outage_id",
        "columns": [
            {"name": "case_id", "label": "Case", "type": "fk", "ref": "cases", "required": True},
            {"name": "outage_id", "label": "Outage", "type": "fk", "ref": "outages", "required": True},
        ],
    },
    "verdicts": {
        "label": "Verdicts",
        "pk": "verdict_id",
        "order_by": "ruled_at DESC, verdict_id DESC",
        "display": "'Verdict #' || verdict_id || ' · ' || ruling",
        "columns": [
            {"name": "case_id", "label": "Case", "type": "fk", "ref": "cases", "required": True},
            {"name": "ruled_at", "label": "Ruled at", "type": "datetime", "required": True},
            {"name": "ruling", "label": "Ruling", "type": "choice", "options": RULINGS, "required": True},
            {"name": "p_timing", "label": "p timing", "type": "decimal", "fmt": "p"},
            {"name": "p_shared_vendor", "label": "p vendor", "type": "decimal", "fmt": "p"},
            {"name": "top_vendor_id", "label": "Top vendor", "type": "fk", "ref": "vendors"},
            {"name": "p_trigger", "label": "p trigger", "type": "decimal", "fmt": "p"},
            {"name": "top_cve_row_id", "label": "Top CVE", "type": "fk", "ref": "cves"},
            {"name": "fingerprint_cohesion", "label": "Cohesion", "type": "decimal", "fmt": "3", "show": False},
            {"name": "p_fingerprint", "label": "p fingerprint", "type": "decimal", "fmt": "p", "show": False},
            {"name": "relatedness_index", "label": "Relatedness", "type": "decimal"},
            {"name": "p_fisher", "label": "p Fisher", "type": "decimal", "fmt": "p"},
            {"name": "explanation", "label": "Explanation", "type": "textarea", "show": False},
            {"name": "generated_by", "label": "Generated by", "type": "choice", "options": GENERATED_BY, "required": True},
        ],
    },
    "external_incidents": {
        "label": "External incidents",
        "pk": "incident_id",
        "order_by": "started_at DESC",
        "display": "title",
        "columns": [
            {"name": "source", "label": "Source", "type": "choice", "options": INCIDENT_SOURCES, "required": True},
            {"name": "external_id", "label": "External id", "type": "text", "required": True, "show": False},
            {"name": "title", "label": "Title", "type": "text", "required": True},
            {"name": "scope", "label": "Scope", "type": "text"},
            {"name": "started_at", "label": "Started", "type": "datetime", "required": True},
            {"name": "ended_at", "label": "Ended", "type": "datetime"},
            {"name": "url", "label": "URL", "type": "text", "show": False},
            {"name": "source_type", "label": "Data", "type": "choice", "options": SOURCE_TYPES, "required": True},
            {"name": "pulled_at", "label": "Pulled", "type": "datetime", "required": True, "show": False},
        ],
    },
    "feed_pulls": {
        "label": "Feed pulls",
        "pk": "pull_id",
        "order_by": "pulled_at DESC, pull_id DESC",
        "display": "source || ' · ' || to_char(pulled_at, 'YYYY-MM-DD HH24:MI')",
        "columns": [
            {"name": "source", "label": "Source", "type": "choice", "options": FEED_SOURCES, "required": True},
            {"name": "pulled_at", "label": "Pulled at", "type": "datetime", "required": True},
            {"name": "rows_added", "label": "Rows added", "type": "int", "required": True, "min": 0},
            {"name": "ok", "label": "OK", "type": "bool", "default": False},
            {"name": "message", "label": "Message", "type": "text"},
        ],
    },
}

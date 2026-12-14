"""
evidence.py: loads the numbers for a case from Postgres and runs stats.py.

Shared by every module (court, methods, fingerprint, dashboard), so nobody
re-implements the queries. Plain parameterized SQL with psycopg 3.

Main entry points
    try_case(conn, case_id, alpha=0.05, draws=10_000) -> results dict (see CONTRACT.md)
    save_verdict(conn, case_id, results, explanation, generated_by) -> verdict_id
    fingerprint_for(conn, outage_ids, draws=10_000) -> stats.permutation_cohesion dict
    closest_precedents(conn, outage_id, top=5) -> [{outage row + similarity}]
"""
import math
from datetime import date

import stats

SECTORS = ["Cloud/SaaS", "Aviation", "Banking", "Government/Intel", "Consumer Tech",
           "Telecom", "Healthcare", "HR/Payroll", "Retail", "Social Media", "Cybersecurity"]
CAUSES = ["Change/Patch", "Latent Defect", "Capacity/Legacy", "Physical/Data Center",
          "Third-Party Cascade", "Cyberattack", "Unknown"]
EASTERN = "America/New_York"


def _q(conn, sql, params=None, one=False):
    with conn.cursor() as cur:
        cur.execute(sql, params or ())
        return cur.fetchone() if one else cur.fetchall()


def _f(v):
    return None if v is None else float(v)


# ---------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------

OUTAGE_COLS = """
    e.outage_id, e.org_id, e.org_name, e.sector, e.criticality_weight, e.is_critical_infra,
    e.start_ts, e.end_ts, e.is_ongoing, e.duration_hours, e.people_affected,
    e.revenue_usd_b, e.customers_m, e.severity, e.cause_category, e.cyber_confirmed,
    e.cascade_of_outage_id, e.is_historical, e.source_type, e.source_url, e.official_statement,
    e.z_people, e.z_revenue, e.z_customers, e.z_duration, e.impact_score,
    e.hours_since_prev_outage, e.preceded_by_change, e.preceding_change_id,
    e.preceding_change_type, e.preceding_cve_row_id, e.preceding_change_rushed,
    e.change_lag_hours,
    (e.start_ts AT TIME ZONE 'America/New_York') AS start_et,
    (e.end_ts AT TIME ZONE 'America/New_York')   AS end_et,
    EXTRACT(HOUR FROM e.start_ts AT TIME ZONE 'America/New_York')::int AS hour_et
"""


def get_case(conn, case_id):
    return _q(conn, "SELECT * FROM cases WHERE case_id = %s;", (case_id,), one=True)


def case_rows(conn, case_id):
    """Every outage on trial (cascades included), from v_outage_enriched."""
    return _q(conn, f"""
        SELECT {OUTAGE_COLS}
        FROM case_outages co
        JOIN v_outage_enriched e ON e.outage_id = co.outage_id
        WHERE co.case_id = %s
        ORDER BY e.start_ts;""", (case_id,))


def outages_by_ids(conn, outage_ids):
    if not outage_ids:
        return []
    return _q(conn, f"""
        SELECT {OUTAGE_COLS} FROM v_outage_enriched e
        WHERE e.outage_id = ANY(%s) ORDER BY e.start_ts;""", (list(outage_ids),))


def baseline(conn, min_severity):
    """The all-sector baseline row for a severity floor (falls back to the
    closest floor that exists)."""
    return _q(conn, """
        SELECT * FROM baselines WHERE sector_id IS NULL
        ORDER BY ABS(min_severity - %s), min_severity DESC LIMIT 1;""",
              (min_severity,), one=True)


def history_counts(conn, min_severity, period_start, period_end):
    """Historical outages at severity >= s inside the baseline period, live."""
    row = _q(conn, """
        SELECT COUNT(*) AS n_all,
               COUNT(*) FILTER (WHERE cascade_of_outage_id IS NULL) AS n_indep
        FROM v_outage_enriched
        WHERE is_historical AND severity >= %s
          AND (start_ts AT TIME ZONE 'America/New_York')::date BETWEEN %s AND %s;""",
             (min_severity, period_start, period_end), one=True)
    return {"all": row["n_all"], "independent": row["n_indep"],
            "days": (period_end - period_start).days}


def vendor_counts(conn, org_ids):
    """For every vendor reached by at least one of these orgs (directly or
    through vendor -> vendor edges): k = how many of them reach it."""
    if not org_ids:
        return []
    rows = _q(conn, """
        SELECT u.vendor_id, u.vendor_name AS name, u.vendor_type, u.market_share AS share,
               COUNT(DISTINCT u.org_id) AS k,
               ARRAY_AGG(DISTINCT u.org_name ORDER BY u.org_name) AS orgs,
               MIN(u.hops) AS min_hops
        FROM v_shared_upstream u
        WHERE u.org_id = ANY(%s)
        GROUP BY u.vendor_id, u.vendor_name, u.vendor_type, u.market_share
        ORDER BY k DESC, u.vendor_name;""", (list(org_ids),))
    return [{**r, "share": float(r["share"])} for r in rows]


def shared_cve(conn, case_rows_, case):
    """The CVE that appears in changes at >= 2 case orgs between 3 days before
    the window and its end (KEV and higher CVSS break ties), or None."""
    org_ids = sorted({r["org_id"] for r in case_rows_})
    if not org_ids:
        return None
    row = _q(conn, """
        SELECT c.cve_row_id, c.cve_code, c.kev_listed, c.ai_discovered, c.cvss, c.product,
               ARRAY_AGG(DISTINCT o.name ORDER BY o.name) AS orgs,
               COUNT(DISTINCT ch.org_id) AS n_orgs
        FROM change_events ch
        JOIN cves c          ON c.cve_row_id = ch.cve_row_id
        JOIN organizations o ON o.org_id = ch.org_id
        WHERE ch.org_id = ANY(%s)
          AND (ch.change_ts AT TIME ZONE 'America/New_York')::date
              BETWEEN %s::date - 3 AND %s::date
        GROUP BY c.cve_row_id, c.cve_code, c.kev_listed, c.ai_discovered, c.cvss, c.product
        HAVING COUNT(DISTINCT ch.org_id) >= 2
        ORDER BY n_orgs DESC, c.kev_listed DESC, c.cvss DESC NULLS LAST
        LIMIT 1;""", (org_ids, case["window_start"], case["window_end"]), one=True)
    return dict(row) if row else None


# ---------------------------------------------------------------------
# Fingerprint vectors
# ---------------------------------------------------------------------

def _library_ref(conn):
    """Mean and sd of the impact score in the historical library."""
    row = _q(conn, """SELECT AVG(impact_score) AS m, STDDEV_SAMP(impact_score) AS s
                      FROM v_outage_enriched WHERE is_historical;""", one=True)
    return _f(row["m"]) or 0.0, _f(row["s"]) or 1.0


def outage_vector(row, impact_ref):
    """z impact, z log people, z duration, hour of day as sin/cos, sector
    one-hot, cause one-hot, preceded_by_change. Documented on /methods."""
    m, s = impact_ref
    hour = row["hour_et"] or 0
    vec = [
        stats.zscore(_f(row["impact_score"]), m, s),
        _f(row["z_people"]) or 0.0,
        _f(row["z_duration"]) or 0.0,
        math.sin(2 * math.pi * hour / 24),
        math.cos(2 * math.pi * hour / 24),
    ]
    vec += [1.0 if row["sector"] == name else 0.0 for name in SECTORS]
    vec += [1.0 if row["cause_category"] == name else 0.0 for name in CAUSES]
    vec.append(1.0 if row["preceded_by_change"] else 0.0)
    return vec


VECTOR_LABELS = (["z impact", "z log people", "z duration", "sin hour", "cos hour"]
                 + [f"sector: {s}" for s in SECTORS] + [f"cause: {c}" for c in CAUSES]
                 + ["preceded by change"])

_LIBRARY_CACHE = {}


def library(conn):
    """(rows, vectors, PairLookup) for the historical library, cached until
    the library changes (keyed on its size and newest id)."""
    key_row = _q(conn, "SELECT COUNT(*) AS n, MAX(outage_id) AS mx FROM outages WHERE is_historical;",
                 one=True)
    key = (key_row["n"], key_row["mx"])
    cached = _LIBRARY_CACHE.get("lib")
    if cached and cached[0] == key:
        return cached[1]
    ref = _library_ref(conn)
    rows = _q(conn, f"SELECT {OUTAGE_COLS} FROM v_outage_enriched e "
                    "WHERE e.is_historical ORDER BY e.outage_id;")
    vectors = [outage_vector(r, ref) for r in rows]
    value = (rows, vectors, stats.PairLookup(vectors), ref)
    _LIBRARY_CACHE["lib"] = (key, value)
    return value


def fingerprint_for(conn, outage_ids, draws=stats.PERMUTATION_DRAWS):
    rows = outages_by_ids(conn, outage_ids)
    lib_rows, lib_vecs, pairs, ref = library(conn)
    vecs = [outage_vector(r, ref) for r in rows]
    out = stats.permutation_cohesion(vecs, lib_vecs, draws=draws, pairs=pairs)
    out["outages"] = rows
    out["vectors"] = vecs
    out["similarity"] = stats.similarity_matrix(vecs) if len(vecs) >= 2 else None
    return out


def closest_precedents(conn, outage_id, top=5, named_only=False):
    """The `top` most similar historical outages to one outage."""
    rows = outages_by_ids(conn, [outage_id])
    if not rows:
        return []
    lib_rows, lib_vecs, pairs, ref = library(conn)
    v = outage_vector(rows[0], ref)
    scored = []
    for r, lv in zip(lib_rows, lib_vecs):
        if r["outage_id"] == outage_id or (named_only and r["source_type"] != "Reported"):
            continue
        scored.append({**r, "similarity": stats.cosine(v, lv)})
    scored.sort(key=lambda r: r["similarity"], reverse=True)
    return scored[:top]


# ---------------------------------------------------------------------
# What to collect next (for Unexplained Cluster and the Methods page)
# ---------------------------------------------------------------------

def collect_next(conn, rows):
    org_ids = sorted({r["org_id"] for r in rows})
    notes = []
    if not rows:
        return ["Add outages to the case."]
    deps = _q(conn, """
        SELECT o.org_id, o.name, COUNT(d.dependency_id) AS n,
               COUNT(d.dependency_id) FILTER (WHERE d.source_type = 'Illustrative') AS n_ill
        FROM organizations o LEFT JOIN dependencies d ON d.org_id = o.org_id
        WHERE o.org_id = ANY(%s) GROUP BY o.org_id, o.name ORDER BY o.name;""", (org_ids,))
    missing = [d["name"] for d in deps if d["n"] == 0]
    if missing:
        notes.append(f"No dependency data for {len(missing)} org(s): {', '.join(missing)}. "
                     "Map their cloud, CDN, telecom and payment vendors.")
    n_edges = sum(d["n"] for d in deps)
    n_ill = sum(d["n_ill"] for d in deps)
    if n_ill:
        notes.append(f"{n_ill} of {n_edges} dependency edges are Illustrative. Confirm them from "
                     "vendor customer lists, SEC filings or status-page subscriptions.")
    indep = [r for r in rows if r["cascade_of_outage_id"] is None]
    no_change = [r["org_name"] for r in indep if not r["preceded_by_change"]]
    if no_change:
        notes.append(f"No change found in the 72h before the outage at: {', '.join(no_change)}. "
                     "Request change logs or maintenance notices.")
    unknown = [r["org_name"] for r in rows if r["cause_category"] == "Unknown"]
    if unknown:
        notes.append(f"Cause is Unknown for {', '.join(unknown)}. Follow up on the official statement.")
    no_people = [r["org_name"] for r in rows if r["people_affected"] is None]
    if no_people:
        notes.append(f"No people-affected estimate for {', '.join(no_people)}.")
    ongoing = [r["org_name"] for r in rows if r["is_ongoing"]]
    if ongoing:
        notes.append(f"Still ongoing: {', '.join(ongoing)}. Re-try the case when it ends.")
    cyber = [r["org_name"] for r in rows if r["cyber_confirmed"]]
    if cyber:
        notes.append(f"Confirmed cyberattack at {', '.join(cyber)}: check threat-intel feeds for a "
                     "shared actor (not modeled by these tests).")
    return notes


# ---------------------------------------------------------------------
# Trying a case
# ---------------------------------------------------------------------

def try_case(conn, case_id, alpha=stats.ALPHA, draws=stats.PERMUTATION_DRAWS):
    """Run all four tests for a case. Returns None if the case doesn't exist.

    results = {
      case, rows (outages on trial at severity >= min), n_rows, n_orgs,
      n_independent, baseline, history,
      timing, vendor, trigger, fingerprint, fisher,   # stats.py dicts
      verdict: {ruling, alpha, significant: [{test, p}]},
      collect_next: [str],
      p_timing, p_shared_vendor, top_vendor_id, top_vendor_name,
      p_trigger, top_cve_row_id, top_cve_code,
      fingerprint_cohesion, p_fingerprint, relatedness_index, p_fisher
    }"""
    case = get_case(conn, case_id)
    if case is None:
        return None
    min_sev = case["min_severity"]
    rows = [r for r in case_rows(conn, case_id) if r["severity"] >= min_sev]
    indep = [r for r in rows if r["cascade_of_outage_id"] is None]
    org_ids = sorted({r["org_id"] for r in rows})

    base = baseline(conn, min_sev)
    hist = history_counts(conn, min_sev, base["period_start"], base["period_end"])
    window_days = (case["window_end"] - case["window_start"]).days + 1
    starts = sorted(r["start_ts"] for r in indep)
    gaps = [(b - a).total_seconds() / 3600 for a, b in zip(starts, starts[1:])]
    timing = stats.timing_test(len(rows), len(indep), hist["all"], hist["independent"],
                               hist["days"], window_days, gaps or None, alpha)

    vendor = stats.shared_vendor_test(len(org_ids), vendor_counts(conn, org_ids), alpha)

    cve = shared_cve(conn, rows, case)
    preceded = [r for r in indep if r["preceded_by_change"]]
    rushed = sum(1 for r in preceded if r["preceding_change_rushed"])
    trigger = stats.trigger_test(len(indep), len(preceded), float(base["change_failure_rate"]),
                                 cve, rushed, alpha)

    fp = fingerprint_for(conn, [r["outage_id"] for r in rows], draws=draws)
    fisher = stats.fisher_combined([timing["p"], vendor["p"], trigger["p"]])
    verdict = stats.rule(timing, vendor, trigger, alpha)
    top = vendor["top_vendor"]

    return {
        "case": case, "rows": rows, "n_rows": len(rows), "n_orgs": len(org_ids),
        "n_independent": len(indep), "window_days": window_days,
        "baseline": base, "history": hist,
        "timing": timing, "vendor": vendor, "trigger": trigger,
        "fingerprint": fp, "fisher": fisher, "verdict": verdict,
        "collect_next": collect_next(conn, rows),
        "p_timing": timing["p"],
        "p_shared_vendor": vendor["p"],
        "top_vendor_id": top["vendor_id"] if top else None,
        "top_vendor_name": top["name"] if top else None,
        "p_trigger": trigger["p"],
        "top_cve_row_id": cve["cve_row_id"] if cve else None,
        "top_cve_code": cve["cve_code"] if cve else None,
        "fingerprint_cohesion": fp["cohesion"],
        "p_fingerprint": fp["p"],
        "relatedness_index": fp["relatedness_index"],
        "p_fisher": fisher["p"],
    }


def save_verdict(conn, case_id, results, explanation, generated_by):
    """Insert a verdicts row from try_case results; returns verdict_id.
    The case's status becomes 'Ruled'. Commits."""
    ri = results["relatedness_index"]
    row = _q(conn, """
        INSERT INTO verdicts (case_id, ruling, p_timing, p_shared_vendor, top_vendor_id,
                              p_trigger, top_cve_row_id, fingerprint_cohesion, p_fingerprint,
                              relatedness_index, p_fisher, explanation, generated_by)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING verdict_id;""",
             (case_id, results["verdict"]["ruling"], results["p_timing"],
              results["p_shared_vendor"], results["top_vendor_id"], results["p_trigger"],
              results["top_cve_row_id"], results["fingerprint_cohesion"],
              results["p_fingerprint"], round(ri, 1) if ri is not None else None,
              results["p_fisher"], explanation, generated_by), one=True)
    _q_exec(conn, "UPDATE cases SET status = 'Ruled' WHERE case_id = %s;", (case_id,))
    conn.commit()
    return row["verdict_id"]


def _q_exec(conn, sql, params=None):
    with conn.cursor() as cur:
        cur.execute(sql, params or ())


def verdict_history(conn, case_id):
    return _q(conn, """
        SELECT v.*, ven.name AS top_vendor_name, c.cve_code AS top_cve_code
        FROM verdicts v
        LEFT JOIN vendors ven ON ven.vendor_id = v.top_vendor_id
        LEFT JOIN cves c      ON c.cve_row_id = v.top_cve_row_id
        WHERE v.case_id = %s
        ORDER BY v.ruled_at DESC, v.verdict_id DESC;""", (case_id,))


def latest_verdicts(conn):
    """The newest verdict per case, with the case title (for lists and the dashboard)."""
    return _q(conn, """
        SELECT DISTINCT ON (c.case_id) c.case_id, c.title, c.status, c.window_start,
               c.window_end, v.verdict_id, v.ruling, v.p_timing, v.p_shared_vendor,
               v.p_trigger, v.relatedness_index, v.p_fisher, v.ruled_at, v.generated_by
        FROM cases c LEFT JOIN verdicts v ON v.case_id = c.case_id
        ORDER BY c.case_id, v.ruled_at DESC NULLS LAST, v.verdict_id DESC;""")


def candidate_outages(conn, window_start, window_end, min_severity):
    """Outages that start (Eastern date) inside a window at severity >= s:
    what a new case auto-fills with."""
    return _q(conn, f"""
        SELECT {OUTAGE_COLS} FROM v_outage_enriched e
        WHERE (e.start_ts AT TIME ZONE 'America/New_York')::date BETWEEN %s AND %s
          AND e.severity >= %s
        ORDER BY e.start_ts;""", (window_start, window_end, min_severity))


def json_safe(v):
    """Decimals -> float, dates -> ISO strings, recursively (for |tojson)."""
    from decimal import Decimal
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, dict):
        return {k: json_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [json_safe(x) for x in v]
    return v

"""Patch Weather: an outage-risk forecast driven by CVE and CISA KEV volume.

Loads the 52 weekly signals, runs stats.patch_weather (lag correlations, a
least-squares line, a Poisson forecast) and shows the work. Also finds the
"most-patched CVE this week" from change_events.
"""
import psycopg
from flask import Blueprint, render_template

import db
import evidence
import stats

bp = Blueprint("weather", __name__)

BAND_COLORS = {"Low": "green", "Moderate": "blue", "High": "amber", "Severe": "red"}
BAND_HEX = {"Low": "#3ddc84", "Moderate": "#60a5fa", "High": "#f5a524", "Severe": "#ef4444"}


def load_signals(conn):
    with conn.cursor() as cur:
        cur.execute("""SELECT week_start, cve_count, kev_additions, ai_cve_count, major_outages
                       FROM weekly_signals ORDER BY week_start;""")
        return cur.fetchall()


def most_patched_cve(conn):
    """The CVE patched by the most distinct organizations in the 7 days up to
    the newest change event (the seed ends in Nov 2026, so "now" is the data's
    own max change_ts, not the wall clock)."""
    with conn.cursor() as cur:
        cur.execute("SELECT MAX(change_ts) AS t FROM change_events;")
        now = cur.fetchone()["t"]
        if now is None:
            return None
        cur.execute("""
            SELECT c.cve_row_id, c.cve_code, c.cvss, c.kev_listed, c.ai_discovered, c.product,
                   c.published_date, c.source_type,
                   COUNT(DISTINCT ce.org_id) AS n_orgs,
                   COUNT(*) FILTER (WHERE ce.rushed) AS n_rushed,
                   COUNT(*) AS n_changes
            FROM change_events ce JOIN cves c ON c.cve_row_id = ce.cve_row_id
            WHERE ce.change_ts > %s::timestamptz - INTERVAL '7 days'
            GROUP BY c.cve_row_id
            ORDER BY n_orgs DESC, n_changes DESC, c.cvss DESC NULLS LAST, c.cve_code
            LIMIT 1;""", (now,))
        top = cur.fetchone()
        if top is None:
            return None
        cur.execute("""
            SELECT o.name AS org_name, ce.change_ts, ce.rushed, ce.source_type,
                   EXTRACT(EPOCH FROM (ce.change_ts - c.published_date::timestamptz)) / 3600.0 AS hours_after
            FROM change_events ce
            JOIN organizations o ON o.org_id = ce.org_id
            JOIN cves c ON c.cve_row_id = ce.cve_row_id
            WHERE ce.cve_row_id = %s AND ce.change_ts > %s::timestamptz - INTERVAL '7 days'
            ORDER BY ce.change_ts;""", (top["cve_row_id"], now))
        top["orgs"] = cur.fetchall()
        top["now"] = now
        top["any_illustrative"] = any(o["source_type"] == "Illustrative" for o in top["orgs"])
        return top


@bp.route("/weather")
def index():
    conn = db.get_db()
    try:
        rows = load_signals(conn)
        top = most_patched_cve(conn)
    except psycopg.Error:
        conn.rollback()
        rows, top = [], None
    if len(rows) < 6:
        return render_template("weather/index.html", ready=False, n_weeks=len(rows))

    cve = [int(r["cve_count"]) for r in rows]
    kev = [int(r["kev_additions"]) for r in rows]
    ai = [int(r["ai_cve_count"]) for r in rows]
    out = [int(r["major_outages"]) for r in rows]
    w = stats.patch_weather(cve, kev, out)
    band = w["band"]
    fit = w["fit"]

    chart = {
        "weeks": [r["week_start"].strftime("%b %d") for r in rows],
        "cve": cve, "kev": kev, "outages": out,
        "scatter": [{"x": x, "y": y} for x, y in zip(cve[:-1], out[1:])],
        "line": [{"x": min(cve), "y": fit["a"] + fit["b"] * min(cve)},
                 {"x": max(cve), "y": fit["a"] + fit["b"] * max(cve)}],
        "now": {"x": w["x_now"], "y": w["forecast_mu"]},
        "band_color": BAND_HEX[band],
    }
    return render_template(
        "weather/index.html", ready=True, w=w, band=band, band_color=BAND_COLORS[band],
        kev_now=kev[-1], ai_now=ai[-1], cve_now=cve[-1], ai_share=(ai[-1] / cve[-1]) if cve[-1] else 0,
        week_now=rows[-1]["week_start"], n_weeks=len(rows), top=top,
        lag_rows=list(zip(w["lags"]["cve"], w["lags"]["kev"])),
        sign="-" if fit["a"] < 0 else "+", a_abs=abs(fit["a"]),
        chart=evidence.json_safe(chart),
    )

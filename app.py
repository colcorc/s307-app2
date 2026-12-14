"""
app.py: Coincidence Court (S307 case 2). The dashboard, the generic CRUD
pages, the health checks, and Blueprint registration for the modules.

Modules live in modules/<name>.py as Flask Blueprints. Each one is
registered only if it imports cleanly, and the nav shows a module's link
only when its Blueprint is registered, so the app always runs even if an
add-on isn't built yet.
"""
import importlib
import logging
import os
from datetime import timezone

import psycopg
from dotenv import load_dotenv
from flask import Flask, abort, flash, jsonify, redirect, render_template, request, url_for

import ai
import crud
import db
import evidence
import stats
from tables import TABLES

load_dotenv()

# static files live in public/static so the same project runs on your
# laptop, on Render, and on Vercel (which serves anything in public/
# directly). Templates still link to them with url_for('static', ...).
app = Flask(__name__, static_folder="public/static", static_url_path="/static")
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-me")
db.init_app(app)
log = logging.getLogger(__name__)


# ---------------------------------------------------------------------
# Modules (Blueprints). Order = order in the nav.
#   (module file, nav label, nav endpoint, group)  group: core | addon | data
# ---------------------------------------------------------------------
MODULES = [
    ("court",       "Court",         "court.index",       "core"),
    ("intake",      "Add Outage",    "intake.index",      "core"),
    ("methods",     "Methods",       "methods.index",     "core"),
    ("reports",     "Reports",       "reports.index",     "core"),
    ("weather",     "Patch Weather", "weather.index",     "addon"),
    ("blast",       "Blast Radius",  "blast.index",       "addon"),
    ("fingerprint", "Fingerprint",   "fingerprint.index", "addon"),
    ("sync",        "Live feeds",    "sync.index",        "data"),
]
REGISTERED = []
for _name, _label, _endpoint, _group in MODULES:
    try:
        _mod = importlib.import_module(f"modules.{_name}")
        app.register_blueprint(_mod.bp)
        REGISTERED.append({"name": _name, "label": _label, "endpoint": _endpoint, "group": _group})
    except ImportError as e:      # an add-on that isn't built yet: skip it, keep running
        log.warning("module %s not loaded: %s", _name, e)


@app.context_processor
def inject_globals():
    """TABLES (Data menu), registered modules (nav), the endpoint set (so
    templates can check url_for targets exist) and the AI mode."""
    return {
        "TABLES": TABLES,
        "NAV": REGISTERED,
        "ENDPOINTS": set(app.view_functions),
        "AI_ON": ai.ai_enabled(),
        "AI_MODEL": ai.model_name(),
    }


# ---------------------------------------------------------------------
# Template filters (see docs/CONTRACT.md)
# ---------------------------------------------------------------------

@app.template_filter("pval")
def pval_filter(p):
    """0.0291 -> '0.029'; 2.3e-07 -> '2.3e-07'; None -> 'n/a'."""
    return stats.fmt_p(None if p is None else float(p))


@app.template_filter("one_in")
def one_in_filter(p):
    """0.00000023 -> '1 in 4,300,000'."""
    return stats.one_in(None if p is None else float(p))


@app.template_filter("pclass")
def pclass_filter(p, alpha=stats.ALPHA):
    """CSS class for a p-value badge: 'sig' if p < alpha, else 'ns'."""
    return "sig" if p is not None and float(p) < alpha else "ns"


@app.template_filter("utc")
def utc_filter(ts):
    """timestamptz -> '2026-11-17 17:00 UTC'."""
    if ts is None:
        return ""
    if getattr(ts, "tzinfo", None) is not None:
        ts = ts.astimezone(timezone.utc)
        return ts.strftime("%Y-%m-%d %H:%M UTC")
    return ts.strftime("%Y-%m-%d %H:%M")


@app.template_filter("et")
def et_filter(ts):
    """Naive Eastern timestamp (e.g. start_et from evidence.OUTAGE_COLS) -> 'Nov 17, 12:00 ET'."""
    if ts is None:
        return ""
    return ts.strftime("%b %d, %Y %H:%M ET").replace(" 0", " ")


@app.template_filter("bignum")
def bignum_filter(n):
    """450000000 -> '450M'; 30000 -> '30K'."""
    if n is None:
        return "–"
    n = float(n)
    for div, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(n) >= div:
            v = n / div
            return f"{v:.1f}{suffix}".replace(".0" + suffix, suffix)
    return f"{n:,.0f}"


RULING_CLASS = {"Coincidence": "v-coincidence", "Common Cause": "v-cause",
                "Common Pressure": "v-pressure", "Unexplained Cluster": "v-unexplained"}


@app.template_filter("ruling_class")
def ruling_class_filter(ruling):
    return RULING_CLASS.get(ruling, "v-none")


def table_or_404(table):
    cfg = crud.get_table(table)
    if cfg is None:
        abort(404)
    return cfg


def query(conn, sql_text, params=None, one=False):
    with conn.cursor() as cur:
        cur.execute(sql_text, params or ())
        return cur.fetchone() if one else cur.fetchall()


# ---------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------

CAUSE_COLORS = {
    "Change/Patch": "#f5a524", "Latent Defect": "#c084fc", "Capacity/Legacy": "#60a5fa",
    "Physical/Data Center": "#94a3b8", "Third-Party Cascade": "#fb7185",
    "Cyberattack": "#ef4444", "Unknown": "#64748b",
}


def featured_case(conn):
    """The case the dashboard features: the Nov 12-17 full week if it exists,
    otherwise the newest Open case, otherwise the newest case."""
    return query(conn, """
        SELECT * FROM cases
        ORDER BY (title ILIKE 'Nov 12-17 2026%%') DESC, (status = 'Open') DESC,
                 created_on DESC, case_id DESC
        LIMIT 1;""", one=True)


@app.route("/")
def index():
    conn = db.get_db()
    base = evidence.baseline(conn, 4)

    # Live (non-historical) outages: the "last 30 days of data" ends at the
    # newest one, so the dashboard reads the same whenever it's opened.
    live = query(conn, f"""
        SELECT {evidence.OUTAGE_COLS} FROM v_outage_enriched e
        WHERE NOT e.is_historical ORDER BY e.start_ts;""")
    recent = query(conn, """
        WITH last AS (SELECT MAX(start_ts) AS t FROM outages WHERE NOT is_historical)
        SELECT COUNT(*) FILTER (WHERE cascade_of_outage_id IS NULL AND severity >= 4) AS n_indep,
               COUNT(*) FILTER (WHERE severity >= 4) AS n_all,
               COUNT(*) FILTER (WHERE cascade_of_outage_id IS NULL AND severity >= 4
                                AND preceded_by_change) AS n_preceded,
               MAX(start_ts) AS last_ts
        FROM v_outage_enriched, last
        WHERE NOT is_historical AND start_ts > last.t - INTERVAL '30 days';""", one=True)

    case = featured_case(conn)
    verdict = None
    if case:
        hist = evidence.verdict_history(conn, case["case_id"])
        verdict = hist[0] if hist else None
    last_sync = query(conn, """
        SELECT source, pulled_at, rows_added, ok, message FROM feed_pulls
        ORDER BY pulled_at DESC, pull_id DESC LIMIT 1;""", one=True)
    incidents = query(conn, """
        SELECT source, title, scope, started_at, ended_at, url, source_type
        FROM external_incidents ORDER BY started_at DESC LIMIT 6;""")
    cases = evidence.latest_verdicts(conn)

    # Timeline: one bubble per live outage, y = organization, size = impact,
    # color = cause; cascades get a line back to their parent.
    orgs = []
    for r in live:
        if r["org_name"] not in orgs:
            orgs.append(r["org_name"])
    by_id = {r["outage_id"]: r for r in live}
    impacts = [float(r["impact_score"]) for r in live] or [0.0]
    lo, hi = min(impacts), max(impacts)
    points = []
    for r in live:
        imp = float(r["impact_score"])
        points.append({
            "x": r["start_ts"].timestamp() * 1000,
            "y": orgs.index(r["org_name"]),
            "r": 7 + 18 * ((imp - lo) / (hi - lo) if hi > lo else 0.5),
            "org": r["org_name"], "cause": r["cause_category"], "impact": round(imp, 2),
            "severity": r["severity"], "when": r["start_et"].strftime("%b %d %H:%M ET"),
            "cascade": r["cascade_of_outage_id"] is not None,
            "preceded": bool(r["preceded_by_change"]),
            "color": CAUSE_COLORS.get(r["cause_category"], "#64748b"),
        })
    links = []
    for r in live:
        parent = by_id.get(r["cascade_of_outage_id"])
        if parent:
            links.append([{"x": parent["start_ts"].timestamp() * 1000, "y": orgs.index(parent["org_name"])},
                          {"x": r["start_ts"].timestamp() * 1000, "y": orgs.index(r["org_name"])}])

    n_ind = recent["n_indep"] or 0
    return render_template(
        "index.html",
        base=base, recent=recent, case=case, verdict=verdict, last_sync=last_sync,
        incidents=incidents, cases=cases,
        share_preceded=(recent["n_preceded"] / n_ind) if n_ind else None,
        timeline={"points": points, "orgs": orgs, "links": links,
                  "causes": CAUSE_COLORS},
    )


# ---------------------------------------------------------------------
# Generic CRUD for every table in tables.py
# ---------------------------------------------------------------------

@app.route("/add")
def add_menu():
    return render_template("add.html")


@app.route("/t/<table>")
def list_table(table):
    cfg = table_or_404(table)
    conn = db.get_db()
    rows = crud.list_rows(conn, table)
    # {column: {id: label}} so the list shows names instead of raw fk ids
    fk_labels = {col: dict(opts) for col, opts in crud.fk_lookups(conn, table).items()}
    return render_template("list.html", table=table, cfg=cfg, rows=rows, fk_labels=fk_labels)


@app.route("/t/<table>/add", methods=["GET", "POST"])
def add_row(table):
    cfg = table_or_404(table)
    conn = db.get_db()
    if request.method == "POST":
        try:
            values = crud.parse_form(table, request.form)
            crud.insert_row(conn, table, values)
        except crud.FormError as e:
            flash(str(e))
        except psycopg.errors.IntegrityError as e:
            conn.rollback()
            flash(friendly_db_error(e))
        except psycopg.errors.DataError:
            conn.rollback()
            flash("A value isn't in the right format (dates: YYYY-MM-DD; times: YYYY-MM-DD HH:MM-05).")
        else:
            flash(f"Saved to {cfg['label']}.")
            return redirect(url_for("list_table", table=table))
    return render_template(
        "form.html", table=table, cfg=cfg, row=request.form or None,
        lookups=crud.fk_lookups(conn, table), mode="add",
    )


@app.route("/t/<table>/<int:row_id>/edit", methods=["GET", "POST"])
def edit_row(table, row_id):
    cfg = table_or_404(table)
    conn = db.get_db()
    row = crud.get_row(conn, table, row_id)
    if row is None:
        abort(404)
    if request.method == "POST":
        try:
            values = crud.parse_form(table, request.form)
            crud.update_row(conn, table, row_id, values)
        except crud.FormError as e:
            flash(str(e))
            row = request.form
        except psycopg.errors.IntegrityError as e:
            conn.rollback()
            flash(friendly_db_error(e))
            row = request.form
        except psycopg.errors.DataError:
            conn.rollback()
            flash("A value isn't in the right format (dates: YYYY-MM-DD; times: YYYY-MM-DD HH:MM-05).")
            row = request.form
        else:
            flash("Changes saved.")
            return redirect(url_for("list_table", table=table))
    return render_template(
        "form.html", table=table, cfg=cfg, row=row, row_id=row_id,
        lookups=crud.fk_lookups(conn, table), mode="edit",
    )


@app.route("/t/<table>/<int:row_id>/delete", methods=["POST"])
def delete_row(table, row_id):
    table_or_404(table)
    conn = db.get_db()
    try:
        crud.delete_row(conn, table, row_id)
        flash("Deleted.")
    except psycopg.errors.ForeignKeyViolation:
        conn.rollback()
        flash("Can't delete that row: other rows still point to it. Delete those first.")
    return redirect(url_for("list_table", table=table))


def friendly_db_error(e):
    if isinstance(e, psycopg.errors.UniqueViolation):
        return "That value is already used by another row (it must be unique)."
    if isinstance(e, psycopg.errors.ForeignKeyViolation):
        return "That choice points to a row that doesn't exist."
    if isinstance(e, psycopg.errors.CheckViolation):
        return "A value breaks one of the table's rules (CHECK constraint)."
    if isinstance(e, psycopg.errors.NotNullViolation):
        return "A required value is missing."
    return "The database rejected that change."


# ---------------------------------------------------------------------
# Health checks
# ---------------------------------------------------------------------

@app.route("/healthz")
def healthz():
    """Render pings this to know the app started. No database needed, so a
    paused Supabase project can't make Render restart the app in a loop."""
    return "ok", 200


@app.route("/health/db")
def health_db():
    """Open this in a browser to confirm the live site can reach Supabase."""
    try:
        conn = db.get_db()
        with conn.cursor() as cur:
            cur.execute("SELECT 1 AS ok;")
            cur.fetchone()
        return jsonify(status="ok", database="connected")
    except Exception as e:  # shows the error type only, never the connection string
        return jsonify(status="error", database="unreachable", error=type(e).__name__), 503


if __name__ == "__main__":
    app.run(debug=True)

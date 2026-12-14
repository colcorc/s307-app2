"""Court: list cases, create a case, the case page (hero screen), Re-try."""
from datetime import date

import psycopg
from flask import (Blueprint, abort, flash, redirect, render_template, request,
                   url_for)

import ai
import db
import evidence

bp = Blueprint("court", __name__)


def _parse_date(s):
    try:
        return date.fromisoformat((s or "").strip())
    except ValueError:
        return None


def _parse_sev(s, default=4):
    try:
        return max(1, min(5, int(s)))
    except (TypeError, ValueError):
        return default


@bp.route("/court", methods=["GET", "POST"])
def index():
    conn = db.get_db()
    if request.method == "POST":
        return _create_case(conn)

    start = _parse_date(request.args.get("start"))
    end = _parse_date(request.args.get("end"))
    sev = _parse_sev(request.args.get("sev"))
    candidates = None
    if request.args.get("start") or request.args.get("end"):
        if not start or not end:
            flash("Enter both window dates as YYYY-MM-DD.")
        elif end < start:
            flash("The window end must be on or after the start.")
        else:
            candidates = evidence.candidate_outages(conn, start, end, sev)
    cases = evidence.latest_verdicts(conn)
    return render_template("court/index.html", cases=cases, candidates=candidates,
                           start=start, end=end, sev=sev,
                           title_in=request.args.get("title", ""))


def _create_case(conn):
    title = (request.form.get("title") or "").strip()
    start = _parse_date(request.form.get("start"))
    end = _parse_date(request.form.get("end"))
    sev = _parse_sev(request.form.get("sev"))
    ids = []
    for v in request.form.getlist("outage_id"):
        try:
            ids.append(int(v))
        except ValueError:
            pass
    back = url_for("court.index", start=request.form.get("start"), end=request.form.get("end"),
                   sev=sev, title=title)
    if not title:
        flash("Give the case a title.")
        return redirect(back)
    if len(title) > 120:
        flash("The title can be at most 120 characters.")
        return redirect(back)
    if not start or not end or end < start:
        flash("Enter a valid window: the end date must be on or after the start date.")
        return redirect(back)
    if not ids:
        flash("Select at least one outage for the case.")
        return redirect(back)
    try:
        with conn.cursor() as cur:
            cur.execute("""INSERT INTO cases (title, window_start, window_end, min_severity)
                           VALUES (%s, %s, %s, %s) RETURNING case_id;""",
                        (title, start, end, sev))
            case_id = cur.fetchone()["case_id"]
            for oid in sorted(set(ids)):
                cur.execute("""INSERT INTO case_outages (case_id, outage_id)
                               VALUES (%s, %s) ON CONFLICT DO NOTHING;""", (case_id, oid))
        conn.commit()
    except psycopg.errors.UniqueViolation:
        conn.rollback()
        flash(f"A case titled '{title}' already exists. Pick a different title.")
        return redirect(back)
    except (psycopg.errors.DataError, psycopg.errors.IntegrityError) as e:
        conn.rollback()
        flash(f"Could not create the case: {getattr(e, 'diag', None) and e.diag.message_primary or e}")
        return redirect(back)
    msg = _rule_and_save(conn, case_id)
    flash(f"Case created. {msg}")
    return redirect(url_for("court.case_detail", row_id=case_id))


def _rule_and_save(conn, case_id):
    results = evidence.try_case(conn, case_id)
    if results is None:
        return "The case could not be tried."
    text, by = ai.explain_verdict(results["case"], results)
    evidence.save_verdict(conn, case_id, results, text, by)
    return f"Ruled: {results['verdict']['ruling']} ({by})"


@bp.route("/court/<int:row_id>")
def case_detail(row_id):
    conn = db.get_db()
    case = evidence.get_case(conn, row_id)
    if case is None:
        abort(404)
    results = evidence.try_case(conn, row_id)
    history = evidence.verdict_history(conn, row_id)
    latest = history[0] if history else None
    live_ruling = results["verdict"]["ruling"] if results else None
    stale = bool(latest and live_ruling and latest["ruling"] != live_ruling)
    explanation = None
    if latest is None and results:
        explanation = None
    rows = results["rows"] if results else []
    charts = _chart_data(results) if results else {}
    return render_template("court/case.html", case=case, results=results, history=history,
                           latest=latest, live_ruling=live_ruling, stale=stale, rows=rows,
                           charts=evidence.json_safe(charts), explanation=explanation)


def _chart_data(r):
    t, v, g, f = r["timing"], r["vendor"], r["trigger"], r["fingerprint"]
    top = (v.get("vendors") or [])[:5]
    return {
        "timing": {"k_all": t["inputs"]["k_all"], "k_ind": t["inputs"]["k_independent"],
                   "lam_all": t["lambda"], "lam_ind": t["lambda_independent"]},
        "vendor": {"labels": [x["name"] for x in top], "k": [x["k"] for x in top],
                   "expected": [round(x["expected"], 2) for x in top]},
        "trigger": {"m": g["inputs"]["m"], "expected": g["expected"], "n": g["inputs"]["n"]},
        "fp": {"null": f.get("null"), "cohesion": f.get("cohesion")},
    }


@bp.route("/court/<int:row_id>/retry", methods=["POST"])
def retry(row_id):
    conn = db.get_db()
    if evidence.get_case(conn, row_id) is None:
        abort(404)
    results = evidence.try_case(conn, row_id)
    text, by = ai.explain_verdict(results["case"], results)
    evidence.save_verdict(conn, row_id, results, text, by)
    flash(f"Re-tried: {results['verdict']['ruling']} ({by})")
    return redirect(url_for("court.case_detail", row_id=row_id))

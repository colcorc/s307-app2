"""Add Outage: friendly intake form with the AI clerk."""
import psycopg
from flask import Blueprint, flash, redirect, render_template, request, url_for

import ai
import db
import tables

bp = Blueprint("intake", __name__)

EXAMPLES = [
    {"label": "Truist follow-up (Nov 18, fictional)",
     "text": ("Nov 18 2026: Truist says a third-party payment processor's emergency security patch "
              "for CVE-2026-48817 caused online banking errors for about 2 million customers; "
              "not a cyberattack.")},
    {"label": "Regional airline (fictional)",
     "text": ("Nov 19 2026: A regional airline grounded flights nationwide after a routine software "
              "update to its crew scheduling system failed. Roughly 300,000 passengers were affected. "
              "The company said there is no evidence of a cyberattack.")},
]

DEFAULT_FORM = {"org_id": "", "start_ts": "2026-11-18 09:00-05", "end_ts": "", "people_affected": "",
                "severity": "4", "cause_category": "Unknown", "cyber_confirmed": False,
                "cascade_of_outage_id": "", "official_statement": "", "source_url": "",
                "source_type": "Reported", "log_change": False, "change_type": "Security Patch",
                "change_ts": "", "cve_code": ""}


def _lookups(conn):
    with conn.cursor() as cur:
        cur.execute("""SELECT org_id, name FROM organizations
                       WHERE name NOT LIKE 'Composite%%' ORDER BY name;""")
        orgs = cur.fetchall()
        cur.execute("""SELECT o.outage_id, g.name, o.start_ts AT TIME ZONE 'America/New_York' AS start_et
                       FROM outages o JOIN organizations g ON g.org_id = o.org_id
                       WHERE NOT o.is_historical ORDER BY o.start_ts DESC LIMIT 60;""")
        cascades = cur.fetchall()
        cur.execute("SELECT case_id, title || ' (' || status || ')' AS title FROM cases ORDER BY case_id DESC;")
        open_cases = cur.fetchall()
        cur.execute("SELECT name FROM vendors ORDER BY name;")
        vendors = [r["name"] for r in cur.fetchall()]
    return orgs, cascades, open_cases, vendors


def _form_from_request():
    f = dict(DEFAULT_FORM)
    for k in f:
        if k in ("cyber_confirmed", "log_change"):
            f[k] = request.form.get(k) == "on"
        else:
            f[k] = (request.form.get(k) if k in request.form else f[k]).strip()
    return f


@bp.route("/add-outage", methods=["GET", "POST"])
def index():
    conn = db.get_db()
    orgs, cascades, open_cases, vendors = _lookups(conn)
    ctx = dict(form=dict(DEFAULT_FORM), clerk=None, clerk_by=None, clerk_text="",
               saved=None)
    action = request.form.get("action") if request.method == "POST" else None

    if action == "clerk":
        text = (request.form.get("clerk_text") or "").strip()
        ctx["clerk_text"] = text
        ctx["form"] = _form_from_request()
        if not text:
            flash("Paste a statement for the clerk to read.")
        else:
            fields, by = ai.clerk_extract(text, vendors, [o["name"] for o in orgs])
            ctx["clerk"], ctx["clerk_by"] = fields, by
            f = ctx["form"]
            f["cause_category"] = fields.get("cause_category") or "Unknown"
            f["cyber_confirmed"] = bool(fields.get("cyber_confirmed"))
            f["severity"] = str(fields.get("severity") or 3)
            if fields.get("people_affected") is not None:
                f["people_affected"] = str(int(fields["people_affected"]))
            f["official_statement"] = text
            name = (fields.get("org_name") or "").lower()
            match = next((o for o in orgs if o["name"].lower() == name), None) if name else None
            if match:
                f["org_id"] = str(match["org_id"])
            if fields.get("change_type") in tables.CHANGE_TYPES:
                f["change_type"] = fields["change_type"]
                f["log_change"] = True
            if fields.get("cves"):
                f["cve_code"] = fields["cves"][0]
            flash(f"The clerk read the statement ({by}). Review the fields, then save.")
    elif action == "save":
        form = _form_from_request()
        ctx["form"] = form
        ctx["clerk_text"] = request.form.get("clerk_text", "")
        saved = _save(conn, form)
        if saved:
            case_id = request.form.get("add_to_case")
            if case_id and case_id.isdigit():
                return _link_case(conn, saved, int(case_id))
            flash(f"Outage #{saved} saved.")
            return redirect(url_for("intake.index", saved=saved))
    elif action == "addcase":
        try:
            oid, cid = int(request.form.get("outage_id", "")), int(request.form.get("case_id", ""))
        except ValueError:
            flash("Pick a case to add the outage to.")
            return redirect(url_for("intake.index"))
        return _link_case(conn, oid, cid)

    saved_id = request.args.get("saved", type=int)
    if saved_id:
        with conn.cursor() as cur:
            cur.execute("""SELECT o.outage_id, g.name AS org_name FROM outages o
                           JOIN organizations g ON g.org_id = o.org_id WHERE o.outage_id = %s;""",
                        (saved_id,))
            ctx["saved"] = cur.fetchone()
    return render_template("intake/index.html", orgs=orgs, cascades=cascades, open_cases=open_cases,
                           causes=tables.CAUSES, change_types=tables.CHANGE_TYPES,
                           source_types=tables.SOURCE_TYPES, examples=EXAMPLES, **ctx)


def _link_case(conn, outage_id, case_id):
    try:
        with conn.cursor() as cur:
            cur.execute("""INSERT INTO case_outages (case_id, outage_id) VALUES (%s, %s)
                           ON CONFLICT DO NOTHING;""", (case_id, outage_id))
        conn.commit()
    except psycopg.Error:
        conn.rollback()
        flash("Could not add the outage to that case.")
        return redirect(url_for("intake.index"))
    flash(f"Outage #{outage_id} added to the case. Press Re-try the case to rule again.")
    return redirect(url_for("court.case_detail", row_id=case_id))


def _int(s):
    s = (s or "").replace(",", "").strip()
    return int(s) if s else None


def _save(conn, f):
    """Insert the outage (and optionally a change event). Returns outage_id or None."""
    try:
        org_id = _int(f["org_id"])
        severity = _int(f["severity"])
        people = _int(f["people_affected"])
        cascade = _int(f["cascade_of_outage_id"])
    except ValueError:
        flash("Organization, severity, people affected and cascade must be whole numbers.")
        return None
    if not org_id:
        flash("Choose an organization.")
        return None
    if not f["start_ts"]:
        flash("Enter the start time, for example 2026-11-18 09:00-05.")
        return None
    if severity is None or not 1 <= severity <= 5:
        flash("Severity must be between 1 and 5.")
        return None
    if people is not None and people < 0:
        flash("People affected can't be negative.")
        return None
    if f["cause_category"] not in tables.CAUSES or f["source_type"] not in tables.SOURCE_TYPES:
        flash("Pick a valid cause and source type.")
        return None
    try:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO outages (org_id, start_ts, end_ts, people_affected, severity, cause_category,
                                     official_statement, cyber_confirmed, cascade_of_outage_id,
                                     source_url, source_type, is_historical)
                VALUES (%s, %s::timestamptz, %s::timestamptz, %s, %s, %s, %s, %s, %s, %s, %s, FALSE)
                RETURNING outage_id;""",
                        (org_id, f["start_ts"], f["end_ts"] or None, people, severity,
                         f["cause_category"], f["official_statement"] or None, f["cyber_confirmed"],
                         cascade, f["source_url"] or None, f["source_type"]))
            outage_id = cur.fetchone()["outage_id"]
            if f["log_change"]:
                if f["change_type"] not in tables.CHANGE_TYPES:
                    raise ValueError("change type")
                cve_id = None
                if f["cve_code"]:
                    cur.execute("SELECT cve_row_id FROM cves WHERE cve_code = %s;",
                                (f["cve_code"].upper(),))
                    row = cur.fetchone()
                    cve_id = row["cve_row_id"] if row else None
                if f["change_ts"]:
                    ts_sql, ts_param = "%s::timestamptz", f["change_ts"]
                else:
                    ts_sql, ts_param = "%s::timestamptz - interval '12 hours'", f["start_ts"]
                cur.execute(f"""
                    INSERT INTO change_events (org_id, change_ts, change_type, cve_row_id, rushed,
                                               description, source_type)
                    VALUES (%s, {ts_sql}, %s, %s,
                            -- rushed = deployed less than 72h after the CVE was published
                            COALESCE((SELECT {ts_sql} < c.published_date + INTERVAL '72 hours'
                                      FROM cves c WHERE c.cve_row_id = %s), FALSE),
                            %s, 'Illustrative');""",
                            (org_id, ts_param, f["change_type"], cve_id, ts_param, cve_id,
                             "Logged from the Add Outage form (AI clerk)"))
        conn.commit()
        return outage_id
    except (psycopg.errors.DataError, psycopg.errors.IntegrityError) as e:
        conn.rollback()
        msg = e.diag.message_primary if getattr(e, "diag", None) and e.diag.message_primary else str(e)
        flash(f"Could not save the outage: {msg}. Check the times (format 2026-11-18 09:00-05) and the other fields.")
    except (ValueError, psycopg.Error) as e:
        conn.rollback()
        flash(f"Could not save the outage: {e}")
    return None

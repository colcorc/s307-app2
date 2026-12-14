"""Outage Fingerprint: 0-100 relatedness index for any set of outages.

/fingerprint?case=<id> or ?ids=1,2,3 [&precedent=<id>] [&named=0]
"""
from flask import Blueprint, render_template, request

import db
import evidence

bp = Blueprint("fingerprint", __name__)

MAX_IDS = 40


def _parse_ids(raw):
    ids = []
    for part in (raw or "").replace(";", ",").split(","):
        part = part.strip()
        if part.isdigit() and int(part) < 2**31 and int(part) not in ids:
            ids.append(int(part))
    return ids[:MAX_IDS]


def _int(raw):
    raw = (raw or "").strip()
    return int(raw) if raw.isdigit() and int(raw) < 2**31 else None


@bp.route("/fingerprint")
def index():
    conn = db.get_db()
    cases = evidence._q(conn, "SELECT case_id, title FROM cases ORDER BY case_id;")
    picker = evidence._q(conn, """
        SELECT e.outage_id, e.org_name, e.sector, e.severity, e.is_historical, e.source_type,
               (e.start_ts AT TIME ZONE 'America/New_York')::date AS day
        FROM v_outage_enriched e
        WHERE NOT e.is_historical OR e.source_type = 'Reported'
        ORDER BY e.is_historical, e.start_ts;""")

    ids = _parse_ids(request.args.get("ids"))
    case_id = _int(request.args.get("case"))
    case = None
    if not ids:
        if case_id is not None:
            case = next((c for c in cases if c["case_id"] == case_id), None)
        if case is None and "ids" not in request.args:
            case = next((c for c in cases if c["title"].startswith("Nov 12-17 2026")),
                        cases[0] if cases else None)
        if case is not None:
            ids = [r["outage_id"] for r in evidence.case_rows(conn, case["case_id"])]

    out = None
    error = None
    if ids:
        try:
            out = evidence.fingerprint_for(conn, ids)
        except Exception as exc:                     # never 500 the page
            conn.rollback()
            error = f"Could not compute the fingerprint: {exc}"
    rows = out["outages"] if out else []
    found_ids = [r["outage_id"] for r in rows]

    precedent_id = _int(request.args.get("precedent"))
    if precedent_id is None and found_ids:
        precedent_id = found_ids[0]
    named_only = request.args.get("named", "1") != "0"
    precedents, precedent_row = [], None
    if precedent_id is not None:
        try:
            precedents = evidence.closest_precedents(conn, precedent_id, top=5, named_only=named_only)
            got = evidence.outages_by_ids(conn, [precedent_id])
            precedent_row = got[0] if got else None
        except Exception as exc:
            conn.rollback()
            error = error or f"Could not load precedents: {exc}"

    chart = None
    if out and out.get("null"):
        chart = evidence.json_safe({"edges": out["null"]["edges"], "counts": out["null"]["counts"],
                                    "observed": out["cohesion"], "null_mean": out["null_mean"]})
    sim = out["similarity"] if out else None
    labels = [f'{r["org_name"][:22]} {r["start_et"].strftime("%b %d")}' for r in rows]
    return render_template(
        "fingerprint/index.html", cases=cases, case=case, picker=picker, selected=set(found_ids),
        ids=found_ids, out=out, rows=rows, chart=chart, sim=sim, labels=labels, error=error,
        precedents=precedents, precedent_id=precedent_id, precedent_row=precedent_row,
        named_only=named_only, labels_vec=evidence.VECTOR_LABELS,
        n_requested=len(ids))

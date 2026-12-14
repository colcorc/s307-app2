"""Methods: one card per statistical test with live numbers for a case."""
import evidence
import db
import stats
from flask import Blueprint, render_template, request

bp = Blueprint("methods", __name__)

WEIGHT_FIELDS = [("w_people", "people"), ("w_revenue", "revenue"), ("w_customers", "customers"),
                 ("w_crit", "criticality"), ("w_duration", "duration")]


def _float_arg(name, default, lo=None, hi=None):
    try:
        v = float(request.args.get(name, ""))
    except ValueError:
        return default
    if v != v or (lo is not None and v < lo) or (hi is not None and v > hi):
        return default
    return v


def _tex_p(p):
    """A p-value as TeX (scientific notation for small values)."""
    if p is None:
        return r"\text{n/a}"
    if p == 0:
        return "0"
    if p < 0.001:
        mant, exp = f"{p:.2e}".split("e")
        return rf"{mant} \times 10^{{{int(exp)}}}"
    return f"{p:.4f}"


@bp.route("/methods")
def index():
    conn = db.get_db()
    cases = evidence.latest_verdicts(conn)
    try:
        case_id = int(request.args.get("case", ""))
    except ValueError:
        case_id = cases[0]["case_id"] if cases else None
    if case_id is None or not any(c["case_id"] == case_id for c in cases):
        case_id = cases[0]["case_id"] if cases else None
    alpha = _float_arg("alpha", stats.ALPHA, 0.0001, 0.5)
    weights = {key: _float_arg(arg, stats.IMPACT_WEIGHTS[key], 0, 5) for arg, key in WEIGHT_FIELDS}

    r = evidence.try_case(conn, case_id, alpha=alpha, draws=10_000) if case_id else None

    # Case 1 (the week) and the bank wave, for the closing "why not a coincidence" card
    week = next((c for c in cases if c["title"].startswith("Nov 12-17 2026")), None)
    week_r = None
    if week is not None:
        week_r = r if (r and r["case"]["case_id"] == week["case_id"] and alpha == stats.ALPHA) \
            else evidence.try_case(conn, week["case_id"], draws=10_000)
    if week_r is None:
        week_r = r
    bank = next((c for c in cases if "bank" in c["title"].lower()), None)

    impact_rows = []
    if r:
        for o in r["rows"]:
            dflt = float(o["impact_score"]) if o["impact_score"] is not None else None
            new = stats.impact_score(o["z_people"], o["z_revenue"], o["z_customers"],
                                     o["criticality_weight"], o["z_duration"], weights)
            impact_rows.append({"o": o, "default": dflt, "new": new})

    calc = _calc(r, alpha) if r else {}
    chart = None
    if r and r["fingerprint"].get("null"):
        chart = evidence.json_safe({"null": r["fingerprint"]["null"],
                                    "cohesion": r["fingerprint"]["cohesion"]})
    return render_template(
        "methods/index.html", cases=cases, case_id=case_id, r=r, alpha=alpha, weights=weights,
        default_weights=stats.IMPACT_WEIGHTS, impact_rows=impact_rows, calc=calc, chart=chart,
        week=week, week_r=week_r, bank=bank, labels=evidence.VECTOR_LABELS,
        week_calc=_calc(week_r, stats.ALPHA) if week_r else {})


def _calc(r, alpha):
    """TeX lines with the live numbers substituted in."""
    t, v, g, f, fi = r["timing"], r["vendor"], r["trigger"], r["fingerprint"], r["fisher"]
    k = t["inputs"]["k_all"]
    out = {}
    out["timing"] = (rf"\lambda = \frac{{{t['inputs']['hist_all']}}}{{{t['inputs']['hist_days']}}}"
                     rf" \times {t['inputs']['window_days']} = {t['lambda']:.3f}"
                     rf"\qquad p = P(X \ge {k}) = {_tex_p(t['p'])}")
    out["timing_ind"] = (rf"\lambda_{{ind}} = {t['lambda_independent']:.3f},\ k = {t['inputs']['k_independent']}"
                         rf"\ \Rightarrow\ p = {_tex_p(t['p_independent'])}")
    top = v.get("top_vendor")
    if top:
        out["vendor"] = (rf"p_V = P(X \ge {top['k']}),\ X \sim \mathrm{{Bin}}({v['inputs']['n']}, {top['share']:.2f})"
                         rf" = {_tex_p(top['p_raw'])}\qquad"
                         rf"p = \min(1,\ {v['inputs']['m_vendors_tested']} \times {_tex_p(top['p_raw'])}) = {_tex_p(v['p'])}")
    ti = g["inputs"]
    out["trigger"] = (rf"p = P(X \ge {ti['m']}),\ X \sim \mathrm{{Bin}}({ti['n']}, {ti['r']:.3f})"
                      rf" = {_tex_p(g['p'])}\qquad E[X] = {g['expected']:.2f}")
    if f.get("cohesion") is not None:
        out["fingerprint"] = (rf"C = {f['cohesion']:.3f},\quad p = \frac{{{f['draws_at_least_observed']} + 1}}"
                              rf"{{{f['inputs']['draws']} + 1}} = {_tex_p(f['p'])},\quad "
                              rf"\text{{index}} = {f['relatedness_index']:.1f}")
    if fi.get("chi2") is not None:
        lns = " + ".join("\\ln(" + _tex_p(p) + ")" for p in [t["p"], v["p"], g["p"]] if p is not None)
        out["fisher"] = (rf"X = -2\,({lns})"
                         rf" = {fi['chi2']:.2f},\quad \mathrm{{df}} = {fi['df']},\quad p = {_tex_p(fi['p'])}")
    return out

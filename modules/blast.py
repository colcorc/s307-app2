"""Blast Radius Map: who goes down when a vendor fails.

The ranking and the detail page both lean on the recursive view
v_shared_upstream (org -> vendor -> vendor ...), plus one recursive CTE here
that keeps the full vendor chain so we can print paths like
"Wells Fargo -> Fiserv -> Microsoft Azure".
"""
from flask import Blueprint, abort, render_template, request

import db
import evidence

bp = Blueprint("blast", __name__)

# One query, one GROUP BY: blast radius of every vendor.
# %(total)s-style denominators come from a scalar subquery so the share is
# "of all critical-infrastructure organizations" (Composite placeholders excluded).
RANKING_SQL = """
SELECT v.vendor_id, v.name, v.vendor_type, v.market_share,
       COUNT(*)                                          AS orgs_reached,
       COUNT(*) FILTER (WHERE o.is_critical_infra)       AS crit_reached,
       COUNT(*) FILTER (WHERE su.hops = 1)               AS direct_orgs,
       ROUND(COUNT(*) FILTER (WHERE o.is_critical_infra)::numeric
             / NULLIF((SELECT COUNT(*) FROM organizations
                       WHERE is_critical_infra AND name NOT LIKE %s), 0), 3) AS concentration,
       COALESCE(SUM(o.customers_m), 0) * 1000000         AS people_exposed,
       COUNT(*) FILTER (WHERE EXISTS (
            SELECT 1 FROM outages x WHERE x.org_id = o.org_id AND NOT x.is_historical)) AS orgs_with_outage
FROM v_shared_upstream su
JOIN organizations o ON o.org_id = su.org_id
JOIN vendors v       ON v.vendor_id = su.vendor_id
WHERE o.name NOT LIKE %s
GROUP BY v.vendor_id, v.name, v.vendor_type, v.market_share
ORDER BY orgs_reached DESC, crit_reached DESC, v.name
"""

# Every organization downstream of one vendor, with the vendor chain.
DOWNSTREAM_SQL = """
WITH RECURSIVE up (org_id, vendor_id, hops, path) AS (
    SELECT d.org_id, d.vendor_id, 1, ARRAY[d.vendor_id]
    FROM dependencies d
    UNION ALL
    SELECT up.org_id, vd.depends_on_vendor_id, up.hops + 1, up.path || vd.depends_on_vendor_id
    FROM up
    JOIN vendor_dependencies vd ON vd.vendor_id = up.vendor_id
    WHERE NOT vd.depends_on_vendor_id = ANY (up.path) AND up.hops < 6
), best AS (
    SELECT DISTINCT ON (org_id) org_id, hops, path
    FROM up WHERE vendor_id = %s
    ORDER BY org_id, hops
)
SELECT o.org_id, o.name, s.name AS sector, o.is_critical_infra, o.customers_m,
       b.hops, b.path,
       d.criticality, d.source_type,
       lo.outage_id AS last_outage_id, lo.start_et AS last_outage_et, lo.is_historical AS last_hist,
       EXISTS (SELECT 1 FROM outages x WHERE x.org_id = o.org_id AND NOT x.is_historical) AS has_live_outage
FROM best b
JOIN organizations o ON o.org_id = b.org_id
JOIN sectors s       ON s.sector_id = o.sector_id
JOIN dependencies d  ON d.org_id = o.org_id AND d.vendor_id = b.path[1]
LEFT JOIN LATERAL (
    SELECT outage_id, is_historical, start_ts AT TIME ZONE 'America/New_York' AS start_et
    FROM outages x WHERE x.org_id = o.org_id ORDER BY start_ts DESC LIMIT 1
) lo ON TRUE
WHERE o.name NOT LIKE %s
ORDER BY b.hops, o.is_critical_infra DESC, o.name
"""

COMPOSITE = "Composite%"


def _ranking(conn):
    cur = conn.execute(RANKING_SQL, (COMPOSITE, COMPOSITE))
    return cur.fetchall()


@bp.route("/blast")
def index():
    conn = db.get_db()
    try:
        vendors = conn.execute(
            "SELECT vendor_id, name, vendor_type FROM vendors ORDER BY name").fetchall()
        ranking = _ranking(conn)
        n_crit = conn.execute(
            "SELECT COUNT(*) AS n FROM organizations WHERE is_critical_infra AND name NOT LIKE %s",
            (COMPOSITE,)).fetchone()["n"]
    except Exception:
        conn.rollback()
        vendors, ranking, n_crit = [], [], 0
    top = [{"name": r["name"], "orgs": r["orgs_reached"], "crit": r["crit_reached"]}
           for r in ranking[:10]]
    return render_template("blast/index.html", vendors=vendors, ranking=ranking,
                           n_crit=n_crit, chart=evidence.json_safe(top))


def _bfs_vendors(edges, start):
    """edges: {vendor: [vendors]} -> {vendor: distance} reachable from start (excl. start)."""
    dist, frontier = {}, [start]
    d = 0
    while frontier:
        d += 1
        nxt = []
        for v in frontier:
            for w in edges.get(v, []):
                if w != start and w not in dist:
                    dist[w] = d
                    nxt.append(w)
        frontier = nxt
    return dist


@bp.route("/blast/vendor/<int:row_id>")
def vendor_detail(row_id):
    conn = db.get_db()
    vendor = conn.execute("SELECT * FROM vendors WHERE vendor_id = %s", (row_id,)).fetchone()
    if vendor is None:
        abort(404)

    vmap = {v["vendor_id"]: v for v in conn.execute("SELECT * FROM vendors").fetchall()}
    vedges = conn.execute("SELECT vendor_id, depends_on_vendor_id FROM vendor_dependencies").fetchall()
    up_edges, down_edges = {}, {}
    for e in vedges:
        up_edges.setdefault(e["vendor_id"], []).append(e["depends_on_vendor_id"])
        down_edges.setdefault(e["depends_on_vendor_id"], []).append(e["vendor_id"])
    upstream = _bfs_vendors(up_edges, row_id)       # what this vendor depends on
    down_vendors = _bfs_vendors(down_edges, row_id)  # vendors built on this one

    orgs = conn.execute(DOWNSTREAM_SQL, (row_id, COMPOSITE)).fetchall()
    for o in orgs:
        chain = [vmap[x]["name"] for x in o["path"]]
        o["chain"] = " \u2192 ".join([o["name"]] + chain)

    rank = next((r for r in _ranking(conn) if r["vendor_id"] == row_id), None)
    n_crit = conn.execute(
        "SELECT COUNT(*) AS n FROM organizations WHERE is_critical_infra AND name NOT LIKE %s",
        (COMPOSITE,)).fetchone()["n"]
    people = float(sum(float(o["customers_m"] or 0) for o in orgs)) * 1e6
    crit = sum(1 for o in orgs if o["is_critical_infra"])
    direct = sum(1 for o in orgs if o["hops"] == 1)
    stats = {"orgs": len(orgs), "crit": crit, "n_crit": n_crit,
             "concentration": (crit / n_crit) if n_crit else 0.0,
             "people": people, "direct": direct, "indirect": len(orgs) - direct,
             "with_outage": sum(1 for o in orgs if o["has_live_outage"])}

    # Live (non-historical) outages and, for each, the vendors its org depends on.
    outages = conn.execute("""
        SELECT x.outage_id, o.org_id, o.name AS org_name, x.severity, x.cause_category,
               x.start_ts AT TIME ZONE 'America/New_York' AS start_et
        FROM outages x JOIN organizations o ON o.org_id = x.org_id
        WHERE NOT x.is_historical AND o.name NOT LIKE %s
        ORDER BY x.start_ts""", (COMPOSITE,)).fetchall()
    ups = {}
    for r in conn.execute("""
            SELECT org_id, vendor_id, vendor_name, hops FROM v_shared_upstream
            ORDER BY org_id, hops, vendor_name""").fetchall():
        ups.setdefault(r["org_id"], []).append(
            {"vendor_id": r["vendor_id"], "name": r["vendor_name"], "hops": r["hops"]})
    for x in outages:
        x["n_upstream"] = len(ups.get(x["org_id"], []))
        x["in_radius"] = any(o["org_id"] == x["org_id"] for o in orgs)
    selected = request.args.get("outage", type=int)
    if selected not in {x["outage_id"] for x in outages}:
        selected = None

    # Graph: center, upstream vendors, downstream vendors, downstream orgs.
    nodes, edges = [], []
    nodes.append({"id": f"v{row_id}", "label": vendor["name"], "kind": "center", "level": 0,
                  "vendor_id": row_id})
    for vid, d in upstream.items():
        nodes.append({"id": f"v{vid}", "label": vmap[vid]["name"], "kind": "vendor", "level": -d,
                      "vendor_id": vid, "link": True})
    for vid, d in down_vendors.items():
        nodes.append({"id": f"v{vid}", "label": vmap[vid]["name"], "kind": "vendor", "level": d,
                      "vendor_id": vid, "link": True})
    in_graph = {row_id, *upstream, *down_vendors}
    for v in in_graph:
        for w in up_edges.get(v, []):
            if w in in_graph:
                edges.append({"from": f"v{v}", "to": f"v{w}", "label": ""})
    for o in orgs:
        nodes.append({"id": f"o{o['org_id']}", "label": o["name"],
                      "kind": "org_crit" if o["is_critical_infra"] else "org",
                      "level": o["hops"], "hops": o["hops"], "org_id": o["org_id"],
                      "outage": bool(o["has_live_outage"]), "sector": o["sector"]})
        first = o["path"][0]
        edges.append({"from": f"o{o['org_id']}", "to": f"v{first}", "label": o["criticality"],
                      "crit": o["criticality"]})
    graph = evidence.json_safe({
        "nodes": nodes, "edges": edges, "center": f"v{row_id}",
        "upstream": ups, "selected": selected,
        "outages": [{"outage_id": x["outage_id"], "org_id": x["org_id"]} for x in outages]})

    cases = []
    try:
        cases = conn.execute("""
            SELECT DISTINCT c.case_id, c.title FROM verdicts vd
            JOIN cases c ON c.case_id = vd.case_id
            WHERE vd.top_vendor_id = %s ORDER BY c.case_id""", (row_id,)).fetchall()
    except Exception:
        conn.rollback()

    return render_template("blast/vendor.html", vendor=vendor, orgs=orgs, stats=stats,
                           rank=rank, outages=outages, selected=selected, graph=graph,
                           upstream=[(vmap[v], d) for v, d in sorted(upstream.items(), key=lambda t: t[1])],
                           down_vendors=[(vmap[v], d) for v, d in sorted(down_vendors.items(), key=lambda t: t[1])],
                           cases=cases)

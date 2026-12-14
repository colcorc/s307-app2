"""Live feeds: CISA KEV, NVD, Cloudflare Radar, Atlassian Statuspage.

Each "Pull now" button makes ONE HTTP request (Render cuts requests at 30 s),
upserts on natural keys with parameterized SQL, and logs the attempt to
feed_pulls (success or failure). Nothing here raises: on any error the user
gets a friendly flash and the seeded data stays as it was.

Fetch + parse functions are pure (no DB) so they can be unit-tested; the
`fetch_json` function is looked up at call time, so tests can monkeypatch
`modules.sync.fetch_json`.
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

import psycopg
from flask import Blueprint, flash, redirect, render_template, request, url_for

import db

bp = Blueprint("sync", __name__)

TIMEOUT = 10  # seconds, per contract

KEV_URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
NVD_URL = "https://services.nvd.nist.gov/rest/json/cves/2.0"
CLOUDFLARE_URL = "https://api.cloudflare.com/client/v4/radar/annotations/outages"
STATUSPAGE_HOST = "www.githubstatus.com"        # any public Atlassian Statuspage works
STATUSPAGE_URL = f"https://{STATUSPAGE_HOST}/api/v2/incidents.json"

KEV_WINDOW_DAYS = 120
KEV_CAP = 200
NVD_PAGE = 100
CVE_RE = re.compile(r"^CVE-[0-9]{4}-[0-9]{4,}$")

# key -> display info (order = card order)
SOURCES = {
    "kev": {"name": "CISA KEV", "url": KEV_URL, "env": None, "needs_key": False,
            "blurb": "Known Exploited Vulnerabilities: CVEs attackers are using right now. Adds recent entries to the cves table and counts them into weekly KEV additions."},
    "nvd": {"name": "NVD", "url": NVD_URL, "env": "NVD_API_KEY", "needs_key": False,
            "blurb": "National Vulnerability Database: pulls the newest complete week of published CVEs (up to 100 rows) and refreshes that week's CVE count. A key is optional and only raises the rate limit."},
    "cloudflare": {"name": "Cloudflare Radar", "url": CLOUDFLARE_URL, "env": "CLOUDFLARE_API_TOKEN", "needs_key": True,
                   "blurb": "Internet outage annotations from the last 7 days (country and network level). Needs a free API token with Radar read access."},
    "statuspage": {"name": "Statuspage", "url": STATUSPAGE_URL, "env": None, "needs_key": False,
                   "blurb": f"Recent incidents from a public vendor status page ({STATUSPAGE_HOST}), stored with the other external incidents. No key needed."},
}


# =====================================================================
# Fetch (no DB)
# =====================================================================

def fetch_json(url, headers=None):
    """GET `url` and parse the JSON body. Raises on network/HTTP/JSON errors
    (the callers catch and turn them into a flash + a feed_pulls row)."""
    req = urllib.request.Request(url, headers={"User-Agent": "coincidence-court-class-prototype",
                                               "Accept": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def friendly_error(e):
    if isinstance(e, urllib.error.HTTPError):
        hint = {401: " (check the API key)", 403: " (access denied; check the API key)",
                404: " (URL not found)", 429: " (rate limited; wait a minute and retry)"}.get(e.code, "")
        return f"The feed answered HTTP {e.code}{hint}."
    if isinstance(e, TimeoutError) or "timed out" in str(e).lower():
        return f"The feed did not answer within {TIMEOUT} seconds."
    if isinstance(e, urllib.error.URLError):
        return "Could not reach the feed (no network, or the host is down)."
    if isinstance(e, (json.JSONDecodeError, UnicodeDecodeError)):
        return "The feed returned something that is not valid JSON."
    if isinstance(e, psycopg.Error):
        return "The database rejected the update; nothing was changed."
    return f"Unexpected problem ({type(e).__name__}); nothing was changed."


# =====================================================================
# Parse (no DB, no network)
# =====================================================================

def _parse_dt(s):
    """ISO-8601 string (with Z or offset, or naive = UTC) -> aware datetime, or None."""
    if not s or not isinstance(s, str):
        return None
    try:
        d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_kev(data, today=None, days=KEV_WINDOW_DAYS, cap=KEV_CAP):
    """CISA KEV JSON -> [{cve_code, published, product}], newest first, only
    entries added within `days` of `today`, at most `cap`."""
    today = today or datetime.now(timezone.utc).date()
    cutoff = today - timedelta(days=days)
    rows = []
    for v in (data or {}).get("vulnerabilities") or []:
        code = (v.get("cveID") or "").strip().upper()
        try:
            added = date.fromisoformat((v.get("dateAdded") or "")[:10])
        except ValueError:
            continue
        if not CVE_RE.match(code) or added < cutoff:
            continue
        product = " ".join(x for x in (v.get("vendorProject"), v.get("product")) if x)[:120] or None
        rows.append({"cve_code": code, "published": added, "product": product})
    rows.sort(key=lambda r: (r["published"], r["cve_code"]), reverse=True)
    return rows[:cap]


def nvd_url(start, end, per_page=NVD_PAGE):
    """start/end: datetimes (UTC). NVD wants ISO-8601 with milliseconds; range <= 120 days."""
    fmt = "%Y-%m-%dT%H:%M:%S.000"
    q = urllib.parse.urlencode({"pubStartDate": start.strftime(fmt), "pubEndDate": end.strftime(fmt),
                                "resultsPerPage": per_page})
    return f"{NVD_URL}?{q}"


def parse_nvd(data):
    """NVD CVE API 2.0 JSON -> ([{cve_code, published, cvss, product}], totalResults)."""
    rows = []
    for item in (data or {}).get("vulnerabilities") or []:
        c = item.get("cve") or {}
        code = (c.get("id") or "").strip().upper()
        pub = _parse_dt(c.get("published"))
        if not CVE_RE.match(code) or pub is None:
            continue
        cvss = None
        metrics = c.get("metrics") or {}
        for key in ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30", "cvssMetricV2"):
            try:
                cvss = float(metrics[key][0]["cvssData"]["baseScore"])
                break
            except (KeyError, IndexError, TypeError, ValueError):
                continue
        product = None
        try:   # cpe:2.3:a:vendor:product:version...
            crit = c["configurations"][0]["nodes"][0]["cpeMatch"][0]["criteria"]
            parts = crit.split(":")
            product = f"{parts[3]} {parts[4]}".replace("_", " ")[:120]
        except (KeyError, IndexError, TypeError):
            pass
        if not product:
            for d in c.get("descriptions") or []:
                if d.get("lang") == "en" and d.get("value"):
                    product = d["value"][:100]
                    break
        rows.append({"cve_code": code, "published": pub.date(),
                     "cvss": cvss if cvss is not None and 0 <= cvss <= 10 else None,
                     "product": product})
    total = (data or {}).get("totalResults")
    return rows, total if isinstance(total, int) else None


def cloudflare_url():
    return CLOUDFLARE_URL + "?" + urllib.parse.urlencode({"dateRange": "7d", "format": "json"})


def parse_cloudflare(data, cap=50):
    """Radar annotations/outages JSON -> [{external_id, title, scope, started_at, ended_at, url}]."""
    result = (data or {}).get("result") or {}
    items = result.get("annotations") or []
    rows = []
    for a in items:
        started = _parse_dt(a.get("startDate"))
        if started is None:
            continue
        outage = a.get("outage") or {}
        scope_bits = list(a.get("locations") or [])[:6] + [f"AS{n}" for n in (a.get("asns") or [])[:3]]
        title = (a.get("description") or outage.get("outageCause") or a.get("eventType")
                 or "Internet outage")
        ext = str(a.get("id") or f"{started.isoformat()}|{','.join(scope_bits)}")[:80]
        rows.append({"external_id": ext, "title": str(title)[:200],
                     "scope": (", ".join(scope_bits) or None) and ", ".join(scope_bits)[:120],
                     "started_at": started, "ended_at": _parse_dt(a.get("endDate")),
                     "url": a.get("linkedUrl") or None})
        if len(rows) >= cap:
            break
    return rows


def parse_statuspage(data, host=STATUSPAGE_HOST, cap=50):
    """Statuspage incidents.json -> [{external_id, title, scope, started_at, ended_at, url}]."""
    rows = []
    for i in (data or {}).get("incidents") or []:
        started = _parse_dt(i.get("started_at") or i.get("created_at"))
        if started is None or not i.get("id"):
            continue
        rows.append({"external_id": str(i["id"])[:80], "title": str(i.get("name") or "Incident")[:200],
                     "scope": f"{host} · impact {i.get('impact') or 'unknown'}"[:120],
                     "started_at": started,
                     "ended_at": _parse_dt(i.get("resolved_at")),
                     "url": i.get("shortlink") or None})
        if len(rows) >= cap:
            break
    return rows


# =====================================================================
# Database (parameterized SQL)
# =====================================================================

def monday(d):
    return d - timedelta(days=d.weekday())


def log_pull(conn, source, rows_added, ok, message):
    """Record every attempt. Never raises."""
    try:
        with conn.cursor() as cur:
            cur.execute("""INSERT INTO feed_pulls (source, rows_added, ok, message)
                           VALUES (%s, %s, %s, %s);""",
                        (source, max(0, int(rows_added)), bool(ok), (message or "")[:300]))
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass


def upsert_kev(conn, rows):
    """KEV rows -> cves (new rows 'Reported'; existing rows just get kev_listed = TRUE),
    and bump weekly_signals.kev_additions for newly-listed CVEs in weeks that exist.
    Returns the number of newly KEV-listed CVEs. Commits."""
    if not rows:
        return 0
    with conn.cursor() as cur:
        cur.execute("SELECT cve_code, kev_listed FROM cves WHERE cve_code = ANY(%s);",
                    ([r["cve_code"] for r in rows],))
        known = {r["cve_code"]: r["kev_listed"] for r in cur.fetchall()}
        newly = [r for r in rows if not known.get(r["cve_code"])]
        for r in rows:
            cur.execute("""
                INSERT INTO cves (cve_code, published_date, ai_discovered, kev_listed, product, source_type)
                VALUES (%s, %s, FALSE, TRUE, %s, 'Reported')
                ON CONFLICT (cve_code) DO UPDATE SET kev_listed = TRUE;""",
                        (r["cve_code"], r["published"], r["product"]))
        per_week = {}
        for r in newly:
            per_week[monday(r["published"])] = per_week.get(monday(r["published"]), 0) + 1
        for wk, n in per_week.items():   # only weeks that already exist; never invent one
            cur.execute("""UPDATE weekly_signals SET kev_additions = kev_additions + %s
                           WHERE week_start = %s;""", (n, wk))
    conn.commit()
    return len(newly)


def upsert_nvd(conn, rows, week_start=None, total=None):
    """NVD rows -> cves (new rows 'Reported', ai_discovered FALSE; existing rows
    only fill in a missing cvss). If the fetch covered the whole week
    `week_start`, set that week's cve_count to NVD's totalResults (never below
    ai_cve_count). Returns (new_rows, week_updated). Commits."""
    new = 0
    updated = False
    with conn.cursor() as cur:
        for r in rows:
            cur.execute("""
                INSERT INTO cves (cve_code, published_date, cvss, ai_discovered, kev_listed, product, source_type)
                VALUES (%s, %s, %s, FALSE, FALSE, %s, 'Reported')
                ON CONFLICT (cve_code) DO UPDATE SET cvss = COALESCE(cves.cvss, EXCLUDED.cvss)
                RETURNING (xmax = 0) AS inserted;""",
                        (r["cve_code"], r["published"], r["cvss"], r["product"]))
            new += 1 if cur.fetchone()["inserted"] else 0
        if week_start is not None and total is not None:
            cur.execute("""UPDATE weekly_signals SET cve_count = %s
                           WHERE week_start = %s AND ai_cve_count <= %s;""",
                        (total, week_start, total))
            updated = cur.rowcount > 0
    conn.commit()
    return new, updated


def upsert_incidents(conn, source, rows):
    """external_incidents upsert on UNIQUE (source, external_id). Returns the
    number of NEW incidents. Commits."""
    new = 0
    with conn.cursor() as cur:
        for r in rows:
            cur.execute("""
                INSERT INTO external_incidents
                    (source, external_id, title, scope, started_at, ended_at, url, source_type, pulled_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, 'Reported', NOW())
                ON CONFLICT (source, external_id) DO UPDATE
                    SET title = EXCLUDED.title, ended_at = EXCLUDED.ended_at, pulled_at = NOW()
                RETURNING (xmax = 0) AS inserted;""",
                        (source, r["external_id"], r["title"], r["scope"], r["started_at"],
                         r["ended_at"], r["url"]))
            new += 1 if cur.fetchone()["inserted"] else 0
    conn.commit()
    return new


def latest_full_week(conn, now=None):
    """Most recent weekly_signals week that has fully ended (Mon..next Mon), or None.
    The newest row is skipped so a pull never moves the live forecast input."""
    now = now or datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute("""SELECT week_start FROM weekly_signals
                       WHERE week_start + 7 <= %s::date
                         AND week_start < (SELECT MAX(week_start) FROM weekly_signals)
                       ORDER BY week_start DESC LIMIT 1;""",
                    (now.date(),))
        r = cur.fetchone()
    return r["week_start"] if r else None


# =====================================================================
# One puller per feed: (conn) -> (rows_added, message). Raise on failure;
# pull() catches, logs and flashes.
# =====================================================================

class NoToken(Exception):
    pass


def pull_kev(conn):
    rows = parse_kev(fetch_json(KEV_URL))
    if not rows:
        return 0, "KEV feed answered but had no entries from the last 120 days."
    n = upsert_kev(conn, rows)
    return n, f"{len(rows)} recent KEV entries read; {n} newly marked as known-exploited."


def pull_nvd(conn):
    key = os.environ.get("NVD_API_KEY")
    wk = latest_full_week(conn)
    if wk:
        start = datetime(wk.year, wk.month, wk.day)
        end = start + timedelta(days=7) - timedelta(milliseconds=1)
    else:
        end = datetime.now(timezone.utc).replace(tzinfo=None)
        start = end - timedelta(days=7)
    data = fetch_json(nvd_url(start, end), {"apiKey": key} if key else None)
    rows, total = parse_nvd(data)
    # the week count is only trustworthy if we asked for exactly one whole week
    new, upd = upsert_nvd(conn, rows, wk if wk else None, total if wk else None)
    msg = f"{len(rows)} CVEs read ({new} new)"
    if upd:
        msg += f"; week of {wk} now has {total:,} CVEs per NVD"
    return new, msg + "."


def pull_cloudflare(conn):
    token = os.environ.get("CLOUDFLARE_API_TOKEN")
    if not token:
        raise NoToken("No CLOUDFLARE_API_TOKEN is set, so Cloudflare Radar was skipped. "
                      "Create a free API token (Radar read) and add it to the environment.")
    rows = parse_cloudflare(fetch_json(cloudflare_url(), {"Authorization": f"Bearer {token}"}))
    new = upsert_incidents(conn, "Cloudflare Radar", rows)
    return new, f"{len(rows)} outage annotations read ({new} new)."


def pull_statuspage(conn):
    rows = parse_statuspage(fetch_json(STATUSPAGE_URL))
    new = upsert_incidents(conn, "Statuspage", rows)
    return new, f"{len(rows)} incidents read from {STATUSPAGE_HOST} ({new} new)."


PULLERS = {"kev": pull_kev, "nvd": pull_nvd, "cloudflare": pull_cloudflare, "statuspage": pull_statuspage}


def pull(conn, key):
    """Run one feed. Returns (ok, message); always logs a feed_pulls row; never raises."""
    name = SOURCES[key]["name"]
    try:
        n, msg = PULLERS[key](conn)
    except NoToken as e:
        conn.rollback()
        log_pull(conn, name, 0, False, str(e))
        return False, f"{name}: {e}"
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        msg = friendly_error(e)
        log_pull(conn, name, 0, False, msg)
        return False, f"{name}: {msg} The seeded data is unchanged."
    log_pull(conn, name, n, True, msg)
    return True, f"{name}: {msg}"


# =====================================================================
# Routes
# =====================================================================

@bp.route("/sync", methods=["GET", "POST"])
def index():
    conn = db.get_db()
    if request.method == "POST":
        key = request.form.get("source", "")
        if key in SOURCES:
            ok, msg = pull(conn, key)
            flash(msg)
        else:
            flash("Unknown feed.")
        return redirect(url_for("sync.index"))

    try:
        with conn.cursor() as cur:
            cur.execute("""SELECT pull_id, source, pulled_at, rows_added, ok, message FROM feed_pulls
                           ORDER BY pulled_at DESC, pull_id DESC LIMIT 20;""")
            history = cur.fetchall()
            cur.execute("""SELECT DISTINCT ON (source) source, pulled_at, rows_added, ok
                           FROM feed_pulls ORDER BY source, pulled_at DESC, pull_id DESC;""")
            last = {r["source"]: r for r in cur.fetchall()}
    except psycopg.Error:
        conn.rollback()
        history, last = [], {}
    cards = []
    for key, s in SOURCES.items():
        has_key = bool(os.environ.get(s["env"])) if s["env"] else None
        cards.append({**s, "key": key, "has_key": has_key, "last": last.get(s["name"]),
                      "blocked": s["needs_key"] and not has_key})
    return render_template("sync/index.html", cards=cards, history=history)

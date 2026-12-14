"""
check_env.py: checks your .env before you run or deploy the app.

Run it from the project folder, with your .venv active:

    python check_env.py

It checks DATABASE_URL and SECRET_KEY, then tries to connect to Supabase
and lists your tables with their row counts. It never prints your password.
"""
import os
import sys
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv()

problems = []
warnings = []


def ok(msg):
    print(f"  OK    {msg}")


# --- DATABASE_URL -----------------------------------------------------
print("Checking DATABASE_URL")
url = os.environ.get("DATABASE_URL", "").strip()
if not url:
    problems.append("DATABASE_URL is missing. Copy .env.example to .env and fill it in.")
elif url.startswith("paste-your"):
    problems.append("DATABASE_URL still has the placeholder text from .env.example.")
elif not url.startswith(("postgresql://", "postgres://")):
    problems.append("DATABASE_URL must start with postgresql://. In Supabase: Connect > Session pooler > copy the URI.")
else:
    ok("starts with postgresql://")
    if "[" in url or "]" in url or "YOUR-PASSWORD" in url:
        problems.append("Remove [YOUR-PASSWORD] and the square brackets; put your real database password there.")
        url_ok = False
    else:
        url_ok = True
    try:
        parsed = urlparse(url if url_ok else url.replace("[", "").replace("]", ""))
    except ValueError:
        problems.append("DATABASE_URL isn't a valid address. Copy it again from Supabase: Connect > Session pooler.")
        parsed = urlparse("postgresql://x")
    if not url_ok:
        pass
    elif not parsed.password:
        problems.append("No password found in DATABASE_URL.")
    else:
        ok("password is filled in")
    host = parsed.hostname or ""
    if host.startswith("db.") and host.endswith(".supabase.co"):
        problems.append("That's the Direct connection string. Use the Session pooler one (host ends in pooler.supabase.com).")
    elif "pooler.supabase.com" in host:
        ok("host is the Supabase pooler")
        if parsed.port == 6543:
            problems.append("Port 6543 is the Transaction pooler. Use the Session pooler string (port 5432).")
        elif parsed.port == 5432:
            ok("port 5432 (Session pooler)")
    else:
        warnings.append(f"Host '{host}' isn't a Supabase pooler address. Fine if that's on purpose.")
    if parsed.username and parsed.username == "postgres":
        warnings.append("Username is plain 'postgres'. Session pooler usernames look like postgres.<project-ref>.")

# --- SECRET_KEY -------------------------------------------------------
print("Checking SECRET_KEY")
secret = os.environ.get("SECRET_KEY", "").strip()
if not secret:
    problems.append("SECRET_KEY is missing. Add any long random text to .env.")
elif secret in ("change-me-to-something-random", "dev-only-change-me"):
    warnings.append("SECRET_KEY is still the example value. Fine on your laptop; use random text on Render.")
else:
    ok("set")

# --- Try the connection ------------------------------------------------
if not problems:
    print("Connecting to the database")
    try:
        import psycopg

        with psycopg.connect(url, connect_timeout=10) as conn, conn.cursor() as cur:
            ok("connected")
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name;"
            )
            tables = [r[0] for r in cur.fetchall()]
            if not tables:
                warnings.append("Connected, but there are no tables yet. Run schema.sql then seed.sql in Supabase.")
            for t in tables:
                cur.execute(f'SELECT COUNT(*) FROM "{t}";')
                print(f"        table {t}: {cur.fetchone()[0]} rows")
            from tables import TABLES
            missing = [t for t in TABLES if t not in tables]
            if missing:
                problems.append(f"tables.py lists tables the database doesn't have: {', '.join(missing)}. "
                                "Run schema.sql then seed.sql in Supabase.")
            cur.execute("SELECT COUNT(*) FROM information_schema.views WHERE table_schema = 'public' "
                        "AND table_name IN ('v_outage_enriched', 'v_independent_outages', 'v_shared_upstream');")
            n_views = cur.fetchone()[0]
            if n_views == 3:
                ok("3 analytics views present")
            else:
                problems.append(f"Only {n_views} of the 3 views exist. Run schema.sql again.")
    except Exception as e:
        msg = str(e).replace(url, "<DATABASE_URL>")
        problems.append(f"Could not connect: {msg.strip()[:300]}\n"
                        "        If Supabase paused your project, open the dashboard and click Resume.")

# --- Optional settings ----------------------------------------------------
print("Checking optional settings")
for key, what in (("OPENAI_API_KEY", "AI clerk and verdict explanations (else: offline templates)"),
                  ("NVD_API_KEY", "higher NVD rate limit on /sync"),
                  ("CLOUDFLARE_API_TOKEN", "Cloudflare Radar on /sync")):
    print(f"  {'OK  ' if os.environ.get(key, '').strip() else 'skip'}  {key}: {what}")

# --- Result --------------------------------------------------------------
print()
for w in warnings:
    print(f"  WARN  {w}")
for p in problems:
    print(f"  FAIL  {p}")
if problems:
    print("\nFix the FAIL lines above, then run this again.")
    sys.exit(1)
print("\nAll good. Run:  python app.py")

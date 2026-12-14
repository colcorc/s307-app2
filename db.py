import os
from flask import g
import psycopg
from psycopg.rows import dict_row


def get_db():
    """Return a request-scoped Postgres connection, creating it if needed."""
    if "db" not in g:
        database_url = os.environ.get("DATABASE_URL")
        if not database_url:
            raise RuntimeError(
                "DATABASE_URL is not set. Copy .env.example to .env and fill it in."
            )
        if not database_url.startswith(("postgresql://", "postgres://")):
            raise RuntimeError(
                "DATABASE_URL should start with postgresql://. It looks like you "
                "pasted the project URL or API key instead. In Supabase, click "
                "Connect -> Session pooler and copy that URI into .env."
            )
        g.db = psycopg.connect(database_url, row_factory=dict_row)
    return g.db


def close_db(e=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_app(app):
    app.teardown_appcontext(close_db)

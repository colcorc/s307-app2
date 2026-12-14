"""
crud.py: list / get / add / edit / delete helpers for any table in tables.py.

Still plain SQL with psycopg 3. Table and column names come only from
tables.py (never from the user), and every user value goes through a %s
placeholder, exactly like the starter's app.py.
"""
from datetime import date
from decimal import Decimal, InvalidOperation

from psycopg import sql

from tables import TABLES


class FormError(ValueError):
    """Raised when a submitted form value is missing or invalid."""


def get_table(name):
    """Return the config for a table, or None if it isn't in tables.py."""
    return TABLES.get(name)


def column_names(cfg):
    return [c["name"] for c in cfg["columns"]]


# ---------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------

def list_rows(conn, table):
    cfg = TABLES[table]
    query = sql.SQL("SELECT * FROM {} ORDER BY {};").format(
        sql.Identifier(table), sql.SQL(cfg["order_by"])
    )
    with conn.cursor() as cur:
        cur.execute(query)
        return cur.fetchall()


def get_row(conn, table, row_id):
    cfg = TABLES[table]
    query = sql.SQL("SELECT * FROM {} WHERE {} = %s;").format(
        sql.Identifier(table), sql.Identifier(cfg["pk"])
    )
    with conn.cursor() as cur:
        cur.execute(query, (row_id,))
        return cur.fetchone()


def lookup(conn, table):
    """Return [(id, label), ...] for a table, used to fill fk dropdowns."""
    cfg = TABLES[table]
    query = sql.SQL("SELECT {pk} AS id, {disp} AS label FROM {tbl} ORDER BY {order};").format(
        pk=sql.Identifier(cfg["pk"]),
        disp=sql.SQL(cfg["display"]),
        tbl=sql.Identifier(table),
        order=sql.SQL(cfg["order_by"]),
    )
    with conn.cursor() as cur:
        cur.execute(query)
        return [(r["id"], r["label"]) for r in cur.fetchall()]


def fk_lookups(conn, table):
    """For every fk column in a table, fetch its dropdown options."""
    return {
        c["name"]: lookup(conn, c["ref"])
        for c in TABLES[table]["columns"]
        if c["type"] == "fk"
    }


# ---------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------

def parse_form(table, form):
    """Turn request.form into {column: python value}. Raises FormError."""
    values = {}
    for col in TABLES[table]["columns"]:
        name, kind, label = col["name"], col["type"], col.get("label", col["name"])
        if kind == "bool":
            values[name] = form.get(name) == "on"
            continue

        raw = (form.get(name) or "").strip()
        if raw == "":
            if col.get("required"):
                raise FormError(f"{label} is required.")
            values[name] = None
            continue

        try:
            if kind in ("int", "fk"):
                value = int(raw)
            elif kind == "decimal":
                value = Decimal(raw)
            elif kind == "date":
                value = date.fromisoformat(raw)
            else:
                value = raw
        except (ValueError, InvalidOperation):
            raise FormError(f"{label} must be a valid {kind}.")

        if kind == "email" and "@" not in value:
            raise FormError(f"{label} must be an email address.")
        if kind == "choice" and value not in col["options"]:
            raise FormError(f"{label} must be one of: {', '.join(col['options'])}.")
        if "min" in col and value < col["min"]:
            raise FormError(f"{label} can't be less than {col['min']}.")
        values[name] = value
    return values


def insert_row(conn, table, values):
    cols = list(values)
    query = sql.SQL("INSERT INTO {} ({}) VALUES ({});").format(
        sql.Identifier(table),
        sql.SQL(", ").join(map(sql.Identifier, cols)),
        sql.SQL(", ").join(sql.Placeholder() * len(cols)),
    )
    with conn.cursor() as cur:
        cur.execute(query, [values[c] for c in cols])
    conn.commit()


def update_row(conn, table, row_id, values):
    cfg = TABLES[table]
    cols = list(values)
    query = sql.SQL("UPDATE {} SET {} WHERE {} = %s;").format(
        sql.Identifier(table),
        sql.SQL(", ").join(
            sql.SQL("{} = %s").format(sql.Identifier(c)) for c in cols
        ),
        sql.Identifier(cfg["pk"]),
    )
    with conn.cursor() as cur:
        cur.execute(query, [values[c] for c in cols] + [row_id])
    conn.commit()


def delete_row(conn, table, row_id):
    cfg = TABLES[table]
    query = sql.SQL("DELETE FROM {} WHERE {} = %s;").format(
        sql.Identifier(table), sql.Identifier(cfg["pk"])
    )
    with conn.cursor() as cur:
        cur.execute(query, (row_id,))
    conn.commit()

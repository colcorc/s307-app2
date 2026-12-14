import os
from decimal import Decimal, InvalidOperation

from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from dotenv import load_dotenv

import db

load_dotenv()

# static files live in public/static so the same project runs on your
# laptop, on Render, and on Vercel (which serves anything in public/
# directly). Templates still link to them with url_for('static', ...).
app = Flask(__name__, static_folder="public/static", static_url_path="/static")
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-me")
db.init_app(app)


# ---------------------------------------------------------------------
# This is a starting point, not a finished app. The example below shows
# the shape every page in your project should follow:
#   1. get a connection with db.get_db()
#   2. run a parameterized query
#   3. pass the result to a template
#
# Replace "items" with your own entities once your schema.sql reflects
# your own ERD.
# ---------------------------------------------------------------------

@app.route("/")
def index():
    conn = db.get_db()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT item_id, name, category, price, quantity, created_at "
            "FROM items ORDER BY category, name;"
        )
        items = cur.fetchall()
    return render_template("index.html", items=items)


@app.route("/add", methods=["GET", "POST"])
def add_item():
    """Example data-entry page: the front end half of the assignment."""
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        category = request.form.get("category", "").strip() or "General"
        try:
            price = Decimal(request.form.get("price") or "0")
            quantity = int(request.form.get("quantity") or "0")
        except (InvalidOperation, ValueError):
            flash("Price and quantity must be numbers.")
            return redirect(url_for("add_item"))

        if not name:
            flash("Name is required.")
            return redirect(url_for("add_item"))
        if price < 0 or quantity < 0:
            flash("Price and quantity can't be negative.")
            return redirect(url_for("add_item"))

        conn = db.get_db()
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO items (name, category, price, quantity) "
                "VALUES (%s, %s, %s, %s);",
                (name, category, price, quantity),
            )
        conn.commit()
        flash("Saved.")
        return redirect(url_for("index"))

    return render_template("add.html")


@app.route("/reports")
def reports():
    """Example analytical reports: the backend-reporting half of the assignment."""
    conn = db.get_db()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS total_items, "
            "COALESCE(SUM(price * quantity), 0) AS inventory_value "
            "FROM items;"
        )
        summary = cur.fetchone()

        cur.execute(
            "SELECT category, "
            "       COUNT(*)              AS item_count, "
            "       SUM(quantity)         AS units_in_stock, "
            "       ROUND(AVG(price), 2)  AS avg_price, "
            "       SUM(price * quantity) AS inventory_value "
            "FROM items "
            "GROUP BY category "
            "ORDER BY inventory_value DESC;"
        )
        by_category = cur.fetchall()

        cur.execute(
            "SELECT name, category FROM items WHERE quantity = 0 ORDER BY name;"
        )
        out_of_stock = cur.fetchall()

    return render_template(
        "reports.html",
        summary=summary,
        by_category=by_category,
        out_of_stock=out_of_stock,
    )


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

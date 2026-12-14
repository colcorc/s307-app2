# S307 Project Starter

A bare-bones Flask + Postgres app. Everything here runs, but the table
and pages are placeholders so you can confirm your setup works before
you build your own project.

**To get it running, follow the S307 Setup Guide (PDF) start to finish.**
It walks you from installing Python to adding your first row in the
browser and seeing it in Supabase.

## Quick start

Open this folder in VS Code, open a terminal (Terminal -> New Terminal),
and run these one at a time:

**1. Create the virtual environment** (once)

    Windows:  python -m venv .venv
    Mac:      python3 -m venv .venv

**2. Activate it** (every time you open a new terminal)

    Windows:  .venv\Scripts\activate
    Mac:      source .venv/bin/activate

You should see `(.venv)` at the start of your terminal prompt.

**3. Install the packages** (once)

    pip install -r requirements.txt

**4. Connect your database** (once): copy `.env.example` to a new file
named `.env` and fill in your Supabase connection string. Then paste
the contents of `schema.sql` into Supabase's SQL Editor and click Run.
Then do the same with `seed.sql` to load 20 sample rows.

**5. Start the app**

    python app.py

Open http://127.0.0.1:5000 in your browser. Press Ctrl+C in the
terminal to stop it.

## What's in here

| File | What it does | What you do with it |
|---|---|---|
| `app.py` | The web app: three pages (Home, Add, Reports) | Keep the pattern, replace the pages with your own |
| `db.py` | Opens and closes the database connection for each page | Leave it as is |
| `schema.sql` | Creates one practice table, `items` | Replace with your team's tables from your ERD |
| `seed.sql` | Loads 20 sample rows into `items` | Run after `schema.sql`; write your own once you have your own tables |
| `templates/` | The HTML for each page | Rebuild for your own pages |
| `public/static/style.css` | Basic styling (lives in `public/` so it also works on Vercel) | Change freely |
| `requirements.txt` | The packages the app needs (`gunicorn` is only used on Render) | Install with `pip install -r requirements.txt` |
| `.python-version` | Tells Render and Vercel which Python to use. It does not affect your laptop: your `.venv` uses whatever Python you installed | Leave it as is |
| `.env.example` | Template for your database connection string | Copy to `.env` and fill in |
| `.gitignore` | Keeps `.env` and `.venv` out of GitHub | Leave it as is |

## Putting it online

See the S307 Hosting Guide: Render (what your instructor demos; stays up after the
semester for $7/month, or free with a sleep delay) or Vercel (free).

### Why `.python-version` if I already have a `.venv`?

They're for different computers. Your `.venv` only exists on your laptop
and never goes to GitHub (it's in `.gitignore`). Render and Vercel build
their own environment from scratch: they pick a Python version, then run
`pip install -r requirements.txt`. Without this file each host picks its
own default (they differ), so `.python-version` pins both to 3.13, the
version this starter was tested on.

## The pattern

Every page follows the same three steps:

1. Get a connection: `db.get_db()`
2. Run a SQL query with `%s` placeholders for user input
3. Send the result to a template

The `/add` page is your data-entry front end. The `/reports` page is
where analytical queries go. Your project is this same pattern repeated
with your own tables and pages.

## Every time you come back

Open the folder in VS Code, open a terminal, activate the environment
(step 2 above), then run `python app.py`.

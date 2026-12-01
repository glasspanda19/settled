#!/usr/bin/env python3
"""Flask app: one page and a three-row sample from the movies table."""

from __future__ import annotations

import os
from pathlib import Path

import psycopg2
from flask import Flask, jsonify, render_template

ROOT = Path(__file__).resolve().parent

# Three columns, three rows, from one table.
SAMPLE_SQL = """
SELECT movie_id, title, year
FROM movies
ORDER BY movie_id
LIMIT 3
"""

app = Flask(__name__)


def database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        return url
    env_path = ROOT / ".env"
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            if key.strip() == "DATABASE_URL":
                value = value.strip().strip("'\"")
                if value:
                    return value
    raise RuntimeError("DATABASE_URL is not configured")


def movie_sample() -> dict:
    conn = psycopg2.connect(database_url())
    try:
        with conn.cursor() as cur:
            cur.execute(SAMPLE_SQL)
            columns = [desc[0] for desc in cur.description]
            rows = [list(row) for row in cur.fetchall()]
        return {"table": "movies", "columns": columns, "rows": rows}
    finally:
        conn.close()


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/sample")
def sample():
    try:
        return jsonify(movie_sample())
    except Exception:
        return jsonify({"error": "Database unavailable"}), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))

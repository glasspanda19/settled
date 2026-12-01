#!/usr/bin/env python3
"""Flask app: one page, three-row sample, and v1 movie rating prediction."""

from __future__ import annotations

import os
from pathlib import Path

import psycopg2
from flask import Flask, jsonify, request, send_from_directory

from model.rating_model import smooth_mean
from model.recommender_rules import decide

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "frontend" / "dist"

SAMPLE_SQL = """
SELECT movie_id, title, year
FROM movies
ORDER BY movie_id
LIMIT 3
"""

STATS_SQL = """
WITH primary_genre AS (
    SELECT MIN(genre_id) AS genre_id
    FROM movie_genres
    WHERE movie_id = %s
)
SELECT
    (SELECT title FROM movies WHERE movie_id = %s) AS title,
    (SELECT year FROM movies WHERE movie_id = %s) AS year,
    (
        SELECT name FROM genres
        WHERE genre_id = (SELECT genre_id FROM primary_genre)
    ) AS genre,
    (SELECT COUNT(*) FROM ratings WHERE user_id = %s) AS user_cnt,
    (SELECT COALESCE(SUM(rating), 0) FROM ratings WHERE user_id = %s) AS user_sum,
    (SELECT COUNT(*) FROM ratings WHERE movie_id = %s) AS movie_cnt,
    (SELECT COALESCE(SUM(rating), 0) FROM ratings WHERE movie_id = %s) AS movie_sum,
    (
        SELECT COUNT(DISTINCT r.movie_id)
        FROM ratings r
        JOIN movie_genres mg ON r.movie_id = mg.movie_id
        WHERE r.user_id = %s
          AND mg.genre_id = (SELECT genre_id FROM primary_genre)
    ) AS genre_cnt,
    (
        SELECT COALESCE(SUM(r.rating), 0)
        FROM ratings r
        JOIN movie_genres mg ON r.movie_id = mg.movie_id
        WHERE r.user_id = %s
          AND mg.genre_id = (SELECT genre_id FROM primary_genre)
    ) AS genre_sum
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
    return send_from_directory(DIST, "index.html")


@app.get("/assets/<path:filename>")
def frontend_assets(filename):
    return send_from_directory(DIST / "assets", filename)


@app.get("/api/ids")
def ids():
    """Existing user and movie ids, sorted, for the number selectors."""
    try:
        conn = psycopg2.connect(database_url())
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT user_id FROM users ORDER BY user_id")
                user_ids = [row[0] for row in cur.fetchall()]
                cur.execute("SELECT movie_id FROM movies ORDER BY movie_id")
                movie_ids = [row[0] for row in cur.fetchall()]
        finally:
            conn.close()
    except Exception:
        return jsonify({"error": "Database unavailable"}), 500
    return jsonify({"user_ids": user_ids, "movie_ids": movie_ids})


@app.get("/api/sample")
def sample():
    try:
        return jsonify(movie_sample())
    except Exception:
        return jsonify({"error": "Database unavailable"}), 500


@app.post("/api/predict")
def predict():
    payload = request.get_json(silent=True) or {}
    try:
        user_id = int(payload["user_id"])
        movie_id = int(payload["movie_id"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "Enter valid integer user_id and movie_id"}), 400

    conn = psycopg2.connect(database_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                STATS_SQL,
                (movie_id, movie_id, movie_id, user_id, user_id, movie_id, movie_id, user_id, user_id),
            )
            row = cur.fetchone()
    finally:
        conn.close()

    if not row or row[0] is None:
        return jsonify({"error": f"Movie ID {movie_id} not found"}), 404

    title, year, genre, u_cnt, u_sum, m_cnt, m_sum, g_cnt, g_sum = row
    user_mean = smooth_mean(float(u_sum), int(u_cnt))
    movie_mean = smooth_mean(float(m_sum), int(m_cnt))
    user_genre_mean = smooth_mean(float(g_sum), int(g_cnt))

    score, action = decide(user_mean, movie_mean, user_genre_mean)
    return jsonify({
        "user_id": user_id,
        "movie_id": movie_id,
        "title": title,
        "year": year,
        "genre": genre,
        "user_mean": user_mean,
        "movie_mean": movie_mean,
        "user_genre_mean": user_genre_mean,
        "predicted_stars": score,
        "decision": action,
    })


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
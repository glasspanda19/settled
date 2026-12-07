#!/usr/bin/env python3
"""Flask app: one page, three-row sample, and v2 movie rating prediction."""

from __future__ import annotations

import math
import os
from pathlib import Path

import psycopg2
from flask import Flask, jsonify, request, send_from_directory

from model.rating_model import mean_of_smooths, smooth_mean
from model.recommender_rules import decide

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "frontend" / "dist"

SAMPLE_SQL = """
SELECT movie_id, title, year
FROM movies
ORDER BY movie_id
LIMIT 3
"""

FEATURES_SQL = """
WITH user_stats AS (
    SELECT COUNT(*) AS user_cnt, COALESCE(SUM(rating), 0) AS user_sum
    FROM ratings
    WHERE user_id = %s
),
movie_stats AS (
    SELECT movie_id, COUNT(*) AS movie_cnt, COALESCE(SUM(rating), 0) AS movie_sum
    FROM ratings
    GROUP BY movie_id
),
user_genre_stats AS (
    SELECT mg.genre_id,
           COUNT(*) AS genre_cnt,
           COALESCE(SUM(r.rating), 0) AS genre_sum
    FROM ratings r
    JOIN movie_genres mg ON mg.movie_id = r.movie_id
    WHERE r.user_id = %s
    GROUP BY mg.genre_id
),
genre_aff AS (
    SELECT mg.movie_id,
           array_agg(COALESCE(ugs.genre_cnt, 0)) AS genre_cnts,
           array_agg(COALESCE(ugs.genre_sum, 0)) AS genre_sums
    FROM movie_genres mg
    LEFT JOIN user_genre_stats ugs ON ugs.genre_id = mg.genre_id
    GROUP BY mg.movie_id
),
user_director_stats AS (
    SELECT m.director,
           COUNT(*) AS director_cnt,
           COALESCE(SUM(r.rating), 0) AS director_sum
    FROM ratings r
    JOIN movies m ON m.movie_id = r.movie_id
    WHERE r.user_id = %s AND m.director IS NOT NULL
    GROUP BY m.director
),
user_decade_stats AS (
    SELECT m.year / 10 AS decade,
           COUNT(*) AS decade_cnt,
           COALESCE(SUM(r.rating), 0) AS decade_sum
    FROM ratings r
    JOIN movies m ON m.movie_id = r.movie_id
    WHERE r.user_id = %s
    GROUP BY m.year / 10
),
user_actor_stats AS (
    SELECT btrim(actor_name) AS actor,
           COUNT(*) AS actor_cnt,
           COALESCE(SUM(r.rating), 0) AS actor_sum
    FROM ratings r
    JOIN movies m ON m.movie_id = r.movie_id
    CROSS JOIN LATERAL unnest(string_to_array(m.actors, '|')) AS actor_name
    WHERE r.user_id = %s AND btrim(actor_name) <> ''
    GROUP BY btrim(actor_name)
),
movie_actor_aff AS (
    SELECT m.movie_id,
           array_agg(COALESCE(ua.actor_cnt, 0)) AS actor_cnts,
           array_agg(COALESCE(ua.actor_sum, 0)) AS actor_sums
    FROM movies m
    CROSS JOIN LATERAL (
        SELECT DISTINCT btrim(actor_name) AS actor
        FROM unnest(string_to_array(m.actors, '|')) AS actor_name
        WHERE btrim(actor_name) <> ''
    ) names
    LEFT JOIN user_actor_stats ua ON ua.actor = names.actor
    GROUP BY m.movie_id
),
user_tag_stats AS (
    SELECT btrim(tag_name) AS tag,
           COUNT(*) AS tag_cnt,
           COALESCE(SUM(r.rating), 0) AS tag_sum
    FROM ratings r
    JOIN movies m ON m.movie_id = r.movie_id
    CROSS JOIN LATERAL unnest(string_to_array(m.tags, '|')) AS tag_name
    WHERE r.user_id = %s AND btrim(tag_name) <> ''
    GROUP BY btrim(tag_name)
),
movie_tag_aff AS (
    SELECT m.movie_id,
           array_agg(COALESCE(ut.tag_cnt, 0)) AS tag_cnts,
           array_agg(COALESCE(ut.tag_sum, 0)) AS tag_sums
    FROM movies m
    CROSS JOIN LATERAL (
        SELECT DISTINCT btrim(tag_name) AS tag
        FROM unnest(string_to_array(m.tags, '|')) AS tag_name
        WHERE btrim(tag_name) <> ''
    ) names
    LEFT JOIN user_tag_stats ut ON ut.tag = names.tag
    GROUP BY m.movie_id
),
primary_genre AS (
    SELECT movie_id, MIN(genre_id) AS genre_id
    FROM movie_genres
    GROUP BY movie_id
),
rated AS (
    SELECT movie_id
    FROM ratings
    WHERE user_id = %s
)
SELECT
    m.movie_id,
    m.title,
    m.year,
    g.name AS genre,
    us.user_cnt,
    us.user_sum,
    COALESCE(ms.movie_cnt, 0) AS movie_cnt,
    COALESCE(ms.movie_sum, 0) AS movie_sum,
    ga.genre_cnts,
    ga.genre_sums,
    CASE WHEN m.director IS NULL THEN 0 ELSE COALESCE(ud.director_cnt, 0) END AS director_cnt,
    CASE WHEN m.director IS NULL THEN 0 ELSE COALESCE(ud.director_sum, 0) END AS director_sum,
    maa.actor_cnts,
    maa.actor_sums,
    COALESCE(udec.decade_cnt, 0) AS decade_cnt,
    COALESCE(udec.decade_sum, 0) AS decade_sum,
    mta.tag_cnts,
    mta.tag_sums,
    (rt.movie_id IS NOT NULL) AS already_rated
FROM movies m
CROSS JOIN user_stats us
LEFT JOIN movie_stats ms ON ms.movie_id = m.movie_id
LEFT JOIN genre_aff ga ON ga.movie_id = m.movie_id
LEFT JOIN user_director_stats ud ON ud.director = m.director
LEFT JOIN movie_actor_aff maa ON maa.movie_id = m.movie_id
LEFT JOIN user_decade_stats udec ON udec.decade = m.year / 10
LEFT JOIN movie_tag_aff mta ON mta.movie_id = m.movie_id
LEFT JOIN primary_genre pg ON pg.movie_id = m.movie_id
LEFT JOIN genres g ON g.genre_id = pg.genre_id
LEFT JOIN rated rt ON rt.movie_id = m.movie_id
"""

PREDICT_SQL = FEATURES_SQL + "\nWHERE m.movie_id = %s"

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


def prediction_inputs(row) -> dict[str, float]:
    (
        _movie_id,
        _title,
        _year,
        _genre,
        user_cnt,
        user_sum,
        movie_cnt,
        movie_sum,
        genre_cnts,
        genre_sums,
        director_cnt,
        director_sum,
        actor_cnts,
        actor_sums,
        decade_cnt,
        decade_sum,
        tag_cnts,
        tag_sums,
        _already_rated,
    ) = row
    return {
        "user_mean": smooth_mean(float(user_sum), int(user_cnt)),
        "movie_mean": smooth_mean(float(movie_sum), int(movie_cnt)),
        "user_all_genres": mean_of_smooths(genre_cnts, genre_sums),
        "user_director": smooth_mean(float(director_sum), int(director_cnt)),
        "user_actors": mean_of_smooths(actor_cnts, actor_sums),
        "user_decade": smooth_mean(float(decade_sum), int(decade_cnt)),
        "user_tags": mean_of_smooths(tag_cnts, tag_sums),
        "log_movie_count": math.log1p(int(movie_cnt)),
    }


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
            cur.execute(PREDICT_SQL, (user_id,) * 7 + (movie_id,))
            row = cur.fetchone()
    finally:
        conn.close()

    if not row or row[0] is None:
        return jsonify({"error": f"Movie ID {movie_id} not found"}), 404

    _movie_id, title, year, genre, *_rest = row
    inputs = prediction_inputs(row)
    score, action = decide(**inputs)
    return jsonify({
        "user_id": user_id,
        "movie_id": movie_id,
        "title": title,
        "year": year,
        "genre": genre,
        **inputs,
        "predicted_stars": score,
        "decision": action,
    })


@app.get("/api/suggestions")
def suggestions():
    raw_user_id = request.args.get("user_id", "")
    try:
        user_id = int(raw_user_id)
        if str(user_id) != raw_user_id.strip():
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"error": "Enter a valid integer user_id"}), 400

    try:
        conn = psycopg2.connect(database_url())
        try:
            with conn.cursor() as cur:
                cur.execute(FEATURES_SQL, (user_id,) * 7)
                rows = cur.fetchall()
        finally:
            conn.close()
    except Exception:
        return jsonify({"error": "Database unavailable"}), 500

    ranked = []
    for row in rows:
        movie_id, title, year, genre = row[0], row[1], row[2], row[3]
        already_rated = row[-1]
        stars, _action = decide(**prediction_inputs(row))
        score = float(f"{(stars / 5) * 100:.1f}")
        ranked.append({
            "movie_id": movie_id,
            "title": title,
            "year": year,
            "genre": genre,
            "score": score,
            "already_rated": bool(already_rated),
            "_stars": stars,
        })

    ranked.sort(key=lambda item: (-item["score"], item["movie_id"]))
    suggestions_out = []
    for item in ranked[:5]:
        item.pop("_stars")
        suggestions_out.append(item)

    return jsonify({"user_id": user_id, "suggestions": suggestions_out})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
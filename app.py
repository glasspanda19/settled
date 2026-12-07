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
    m.country,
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
        _country,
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


ERA_RANGES = {
    "1990s": (1990, 2000),
    "1980s": (1980, 1989),
    "1970s": (1970, 1979),
    "classic": (1870, 1969),
}
ENGLISH_COUNTRIES = {"USA", "UK", "Canada", "Australia", "Ireland", "New Zealand"}
LIGHT_GENRES = {"Comedy", "Animation", "Children's", "Romance", "Musical"}
DARK_GENRES = {"Horror", "Thriller", "Film-Noir", "Crime", "War"}
EASY_GENRES = {"Action", "Comedy", "Adventure", "Children's"}
MIND_GENRES = {"Mystery", "Sci-Fi", "Film-Noir", "Thriller"}
CRITIC_SHIFT = {"easy": 0.4, "balanced": 0.0, "tough": -0.5}

MOVIE_GENRES_SQL = """
SELECT mg.movie_id, array_agg(g.name)
FROM movie_genres mg
JOIN genres g ON g.genre_id = mg.genre_id
GROUP BY mg.movie_id
"""


def parse_user_id(raw: str) -> int:
    user_id = int(raw)
    if str(user_id) != raw.strip():
        raise ValueError
    return user_id


def group_score(stars: list[float]) -> tuple[float, float, float, bool]:
    """Average member predictions, then penalize a movie anyone would rate under 3."""
    average = sum(stars) / len(stars)
    lowest = min(stars)
    penalized = lowest < 3.0
    adjusted = max(1.0, average - (3.0 - lowest)) if penalized else average
    return average, lowest, adjusted, penalized


def text_list(value, limit: int) -> list[str]:
    if not isinstance(value, list):
        return []
    chosen = []
    for item in value:
        if not isinstance(item, str):
            continue
        name = item.strip()
        if name and name not in chosen:
            chosen.append(name)
        if len(chosen) >= limit:
            break
    return chosen


def year_allowed(year: int, eras: list[str]) -> bool:
    if not eras:
        return True
    for era in eras:
        bounds = ERA_RANGES.get(era)
        if bounds and bounds[0] <= int(year) <= bounds[1]:
            return True
    return False


def session_shift(genres: set[str], movie_count: int, survey: dict, loved_genres: set[str], liked_genres: set[str]) -> tuple[float, list[str]]:
    notes = []
    shift = CRITIC_SHIFT.get(survey["critic"], 0.0)
    if shift > 0:
        notes.append("easy-to-please adjustment")
    elif shift < 0:
        notes.append("tough-critic adjustment")

    if survey["top_genres"] & genres:
        shift += 0.3
        notes.append("matches a genre picked for tonight")

    tone = survey["tone"]
    if tone == "light" and genres & LIGHT_GENRES:
        shift += 0.25
        notes.append("light mood")
    elif tone == "light" and genres & DARK_GENRES:
        shift -= 0.25
    elif tone == "dark" and genres & DARK_GENRES:
        shift += 0.25
        notes.append("dark mood")
    elif tone == "dark" and genres & LIGHT_GENRES:
        shift -= 0.25

    pace = survey["pace"]
    if pace == "easy" and genres & EASY_GENRES:
        shift += 0.2
        notes.append("easy watch")
    elif pace == "easy" and genres & MIND_GENRES:
        shift -= 0.2
    elif pace == "mind" and genres & MIND_GENRES:
        shift += 0.2
        notes.append("mind-bending")
    elif pace == "mind" and genres & EASY_GENRES:
        shift -= 0.2

    if survey["scale"] == "blockbuster" and movie_count >= 200:
        shift += 0.2
        notes.append("widely rated")
    elif survey["scale"] == "blockbuster" and movie_count < 50:
        shift -= 0.2
    elif survey["scale"] == "indie" and movie_count < 50:
        shift += 0.2
        notes.append("less widely rated")
    elif survey["scale"] == "indie" and movie_count >= 200:
        shift -= 0.2

    if genres & loved_genres:
        shift += 0.35
        notes.append("similar to a movie you loved")
    elif genres & liked_genres:
        shift += 0.15
        notes.append("similar to a movie you liked")
    return shift, notes


def read_survey(payload: dict) -> dict:
    critic = payload.get("critic", "balanced")
    if critic not in CRITIC_SHIFT:
        critic = "balanced"
    tone = payload.get("tone", "either")
    pace = payload.get("pace", "either")
    scale = payload.get("scale", "either")
    return {
        "veto_genres": set(text_list(payload.get("veto_genres"), 3)),
        "top_genres": set(text_list(payload.get("top_genres"), 3)),
        "eras": [era for era in text_list(payload.get("eras"), 4) if era in ERA_RANGES],
        "english_only": bool(payload.get("english_only")),
        "critic": critic,
        "tone": tone if tone in {"light", "dark", "either"} else "either",
        "pace": pace if pace in {"easy", "mind", "either"} else "either",
        "scale": scale if scale in {"blockbuster", "indie", "either"} else "either",
        "seen_ids": set(),
        "loved_ids": set(),
        "liked_ids": set(),
    }


def anchor_sets(payload: dict, survey: dict) -> None:
    anchors = payload.get("anchors")
    if not isinstance(anchors, list):
        return
    for item in anchors:
        if not isinstance(item, dict):
            continue
        try:
            movie_id = int(item.get("movie_id"))
        except (TypeError, ValueError):
            continue
        rating = item.get("rating")
        if rating in {"loved", "liked", "meh"}:
            survey["seen_ids"].add(movie_id)
        if rating == "loved":
            survey["loved_ids"].add(movie_id)
        elif rating == "liked":
            survey["liked_ids"].add(movie_id)


@app.get("/api/genres")
def genres():
    try:
        conn = psycopg2.connect(database_url())
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT name FROM genres ORDER BY name")
                names = [row[0] for row in cur.fetchall()]
        finally:
            conn.close()
    except Exception:
        return jsonify({"error": "Database unavailable"}), 500
    return jsonify({"genres": names})


@app.post("/api/suggestions")
def suggestions():
    payload = request.get_json(silent=True) or {}
    try:
        user_ids = [parse_user_id(str(payload.get("user_id", "")))]
    except (TypeError, ValueError):
        return jsonify({"error": "Enter a valid integer user_id"}), 400

    host = read_survey(payload)
    anchor_sets(payload, host)
    surveys = [host]
    group = payload.get("group", [])
    if group is None:
        group = []
    if not isinstance(group, list):
        return jsonify({"error": "Enter a valid integer user_id"}), 400
    try:
        for member in group:
            if not isinstance(member, dict):
                raise ValueError
            member_id = parse_user_id(str(member.get("user_id", "")).strip())
            if member_id in user_ids:
                continue
            user_ids.append(member_id)
            personal = read_survey({
                "veto_genres": member.get("veto_genres"),
                "top_genres": member.get("top_genres"),
                "critic": member.get("critic", "balanced"),
                "eras": host["eras"],
                "english_only": host["english_only"],
                "tone": host["tone"],
                "pace": host["pace"],
                "scale": host["scale"],
            })
            anchor_sets(member, personal)
            surveys.append(personal)
    except (TypeError, ValueError):
        return jsonify({"error": "Enter a valid integer user_id"}), 400

    try:
        conn = psycopg2.connect(database_url())
        try:
            member_rows = []
            with conn.cursor() as cur:
                cur.execute(MOVIE_GENRES_SQL)
                genres_by_movie = {row[0]: set(row[1] or []) for row in cur.fetchall()}
                for user_id in user_ids:
                    cur.execute(FEATURES_SQL, (user_id,) * 7)
                    member_rows.append(cur.fetchall())
        finally:
            conn.close()
    except Exception:
        return jsonify({"error": "Database unavailable"}), 500

    def genre_names(movie_ids: set[int]) -> set[str]:
        names = set()
        for movie_id in movie_ids:
            names.update(genres_by_movie.get(movie_id, set()))
        return names

    profiles = []
    all_vetoes = set()
    all_seen = set()
    for survey in surveys:
        profiles.append({
            "survey": survey,
            "loved_genres": genre_names(survey["loved_ids"]),
            "liked_genres": genre_names(survey["liked_ids"]),
        })
        all_vetoes.update(survey["veto_genres"])
        all_seen.update(survey["seen_ids"])

    by_movie: dict[int, dict] = {}
    for rows, profile in zip(member_rows, profiles):
        survey = profile["survey"]
        for row in rows:
            movie_id, title, year, genre = row[0], row[1], row[2], row[3]
            movie_genres = set(genres_by_movie.get(movie_id, set()))
            if genre:
                movie_genres.add(genre)
            country = row[-2]
            if all_vetoes & movie_genres:
                continue
            if not year_allowed(year, host["eras"]):
                continue
            if host["english_only"] and country not in ENGLISH_COUNTRIES:
                continue
            if movie_id in all_seen:
                continue
            stars, _action = decide(**prediction_inputs(row))
            shift, notes = session_shift(
                movie_genres,
                int(row[6]),
                survey,
                profile["loved_genres"],
                profile["liked_genres"],
            )
            stars = max(1.0, min(5.0, stars + shift))
            entry = by_movie.setdefault(movie_id, {
                "movie_id": movie_id,
                "title": title,
                "year": year,
                "genre": genre,
                "stars": [],
                "notes": [],
                "already_rated": False,
            })
            entry["stars"].append(stars)
            for note in notes:
                if note not in entry["notes"]:
                    entry["notes"].append(note)
            entry["already_rated"] = entry["already_rated"] or bool(row[-1])

    ranked = []
    for entry in by_movie.values():
        if entry["already_rated"] or len(entry["stars"]) != len(user_ids):
            continue
        average, lowest, adjusted, penalized = group_score(entry["stars"])
        genre = entry["genre"] or "no listed genre"
        explanation = f"{genre}. Group average {average:.2f} stars, lowest {lowest:.2f}."
        if entry["notes"]:
            explanation += " " + "; ".join(entry["notes"]).capitalize() + "."
        if penalized:
            explanation += " Penalized because someone would rate it under 3."
        ranked.append({
            "movie_id": entry["movie_id"],
            "title": entry["title"],
            "year": entry["year"],
            "genre": entry["genre"],
            "score": float(f"{(adjusted / 5) * 100:.1f}"),
            "already_rated": False,
            "group_average": float(f"{average:.2f}"),
            "lowest": float(f"{lowest:.2f}"),
            "explanation": explanation,
        })

    ranked.sort(key=lambda item: (-item["score"], item["movie_id"]))
    return jsonify({
        "user_id": user_ids[0],
        "user_ids": user_ids,
        "suggestions": ranked[:10],
    })


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
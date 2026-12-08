#!/usr/bin/env python3
"""Flask app: one page, three-row sample, and v2 movie rating prediction."""

from __future__ import annotations

import math
import os
import time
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
           array_agg(g.name ORDER BY g.name) AS genre_names,
           array_agg(COALESCE(ugs.genre_cnt, 0) ORDER BY g.name) AS genre_cnts,
           array_agg(COALESCE(ugs.genre_sum, 0) ORDER BY g.name) AS genre_sums
    FROM movie_genres mg
    JOIN genres g ON g.genre_id = mg.genre_id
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
           array_agg(names.actor ORDER BY names.actor) AS actor_names,
           array_agg(COALESCE(ua.actor_cnt, 0) ORDER BY names.actor) AS actor_cnts,
           array_agg(COALESCE(ua.actor_sum, 0) ORDER BY names.actor) AS actor_sums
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
           array_agg(names.tag ORDER BY names.tag) AS tag_names,
           array_agg(COALESCE(ut.tag_cnt, 0) ORDER BY names.tag) AS tag_cnts,
           array_agg(COALESCE(ut.tag_sum, 0) ORDER BY names.tag) AS tag_sums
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
    ga.genre_names,
    ga.genre_cnts,
    ga.genre_sums,
    m.director,
    CASE WHEN m.director IS NULL THEN 0 ELSE COALESCE(ud.director_cnt, 0) END AS director_cnt,
    CASE WHEN m.director IS NULL THEN 0 ELSE COALESCE(ud.director_sum, 0) END AS director_sum,
    maa.actor_names,
    maa.actor_cnts,
    maa.actor_sums,
    COALESCE(udec.decade_cnt, 0) AS decade_cnt,
    COALESCE(udec.decade_sum, 0) AS decade_sum,
    mta.tag_names,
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


def prediction_inputs(row, mu: float, seeds: dict) -> tuple[dict[str, float], list[str]]:
    (
        _movie_id,
        _title,
        year,
        _genre,
        user_cnt,
        user_sum,
        movie_cnt,
        movie_sum,
        genre_names,
        genre_cnts,
        genre_sums,
        director,
        director_cnt,
        director_sum,
        actor_names,
        actor_cnts,
        actor_sums,
        decade_cnt,
        decade_sum,
        tag_names,
        tag_cnts,
        tag_sums,
        _country,
        _already_rated,
    ) = row
    reasons = []
    genre_names = genre_names or []
    if any(name in seeds["genres"] for name in genre_names):
        reasons.append("a genre you picked")
    director_extra = seeds["directors"].get(director or "", (0, 0.0))
    if director_extra[1] >= 4.5:
        reasons.append("a director you rated 5★")
    actor_names = actor_names or []
    if any(seeds["actors"].get(name, (0, 0.0))[1] >= 4.5 for name in actor_names):
        reasons.append("a lead actor you rated 5★")

    inputs = {
        "user_mean": smooth_mean(float(user_sum), int(user_cnt), mu),
        "movie_mean": smooth_mean(float(movie_sum), int(movie_cnt)),
        "user_all_genres": seeded_mean(genre_names, genre_cnts, genre_sums, seeds["genres"], mu),
        "user_director": smooth_mean(
            float(director_sum) + director_extra[1],
            int(director_cnt) + director_extra[0],
            mu,
        ),
        "user_actors": seeded_mean(actor_names, actor_cnts, actor_sums, seeds["actors"], mu),
        "user_decade": smooth_mean(
            float(decade_sum) + seeds["decades"].get(int(year) // 10, (0, 0.0))[1],
            int(decade_cnt) + seeds["decades"].get(int(year) // 10, (0, 0.0))[0],
            mu,
        ),
        "user_tags": seeded_mean(tag_names or [], tag_cnts, tag_sums, seeds["tags"], mu),
        "log_movie_count": math.log1p(int(movie_cnt)),
    }
    return inputs, reasons


ERA_RANGES = {
    "2020s": (2020, 2029),
    "2010s": (2010, 2019),
    "2000s": (2000, 2009),
    "1990s": (1990, 1999),
    "older": (1870, 1989),
}
ERA_DECADES = {
    "2020s": [202],
    "2010s": [201],
    "2000s": [200],
    "1990s": [199],
    "older": list(range(191, 199)),
}
CRITIC_MU = {"easy": 4.1, "balanced": 3.58, "tough": 2.9}
ANCHOR_STARS = {"loved": 5.0, "liked": 4.0, "meh": 2.0}
ENGLISH_COUNTRIES = {"USA", "UK", "Canada", "Australia", "Ireland", "New Zealand"}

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


def optional_user_id(raw) -> int | None:
    """A blank id is a new viewer with no rating history."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    return parse_user_id(text)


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


def empty_seeds() -> dict:
    return {"genres": {}, "directors": {}, "actors": {}, "tags": {}, "decades": {}}


def add_seed(bucket: dict, key: str, stars: float) -> None:
    if not key:
        return
    count, total = bucket.get(key, (0, 0.0))
    bucket[key] = (count + 1, total + float(stars))


def top_piped(text: str, limit: int = 5) -> list[str]:
    names = []
    for part in (text or "").split("|"):
        name = part.strip()
        if name and name not in names:
            names.append(name)
        if len(names) >= limit:
            break
    return names


def seeded_mean(names, counts, sums, bucket: dict, mu: float) -> float:
    if not names:
        return smooth_mean(0.0, 0, mu)
    smoothed = []
    for name, count, rating_sum in zip(names, counts or [], sums or []):
        extra_count, extra_sum = bucket.get(name, (0, 0.0))
        smoothed.append(smooth_mean(float(rating_sum) + extra_sum, int(count) + extra_count, mu))
    return sum(smoothed) / len(smoothed)


def read_survey(payload: dict) -> dict:
    critic = payload.get("critic", "balanced")
    if critic not in CRITIC_MU:
        critic = "balanced"
    return {
        "mu": CRITIC_MU[critic],
        "veto_genres": set(text_list(payload.get("veto_genres"), 3)),
        "top_genres": set(text_list(payload.get("top_genres"), 3)),
        "eras": [era for era in text_list(payload.get("eras"), 5) if era in ERA_RANGES],
        "english_only": bool(payload.get("english_only")),
        "anchors": payload.get("anchors") if isinstance(payload.get("anchors"), list) else [],
        "history": payload.get("history") if isinstance(payload.get("history"), list) else [],
        "people": payload.get("people") if isinstance(payload.get("people"), list) else [],
        "seen_ids": set(),
        "seeds": empty_seeds(),
    }


def article_key(title: str) -> str:
    cleaned = " ".join(title.lower().split())
    if cleaned.startswith("the "):
        return f"{cleaned[4:]}, the"
    if cleaned.endswith(", the"):
        return f"the {cleaned[:-5]}"
    return cleaned


def catalog_index(rows) -> dict[tuple[str, int], dict]:
    index = {}
    for movie_id, title, year, director, actors, tags in rows:
        meta = {
            "movie_id": movie_id,
            "title": title,
            "year": year,
            "director": director,
            "actors": top_piped(actors),
            "tags": top_piped(tags),
        }
        for key in {title.lower(), article_key(title)}:
            index[(key, int(year))] = meta
    return index


def apply_taste(survey: dict, genres_by_movie: dict[int, set], catalog: dict) -> None:
    seeds = survey["seeds"]
    for genre in survey["top_genres"]:
        add_seed(seeds["genres"], genre, 4.5)
    for era in survey["eras"]:
        for decade in ERA_DECADES[era]:
            add_seed(seeds["decades"], decade, 4.3)

    rated_movies = []
    for item in survey["anchors"]:
        if not isinstance(item, dict):
            continue
        try:
            movie_id = int(item.get("movie_id"))
        except (TypeError, ValueError):
            continue
        stars = ANCHOR_STARS.get(item.get("rating"))
        if stars is None:
            continue
        survey["seen_ids"].add(movie_id)
        rated_movies.append((movie_id, stars))

    for item in survey["history"]:
        if not isinstance(item, dict):
            continue
        try:
            stars = max(1.0, min(5.0, float(item.get("rating"))))
            year = int(item.get("year"))
        except (TypeError, ValueError):
            continue
        title = str(item.get("title", "")).strip()
        meta = catalog.get((title.lower(), year)) or catalog.get((article_key(title), year))
        if not meta:
            continue
        survey["seen_ids"].add(meta["movie_id"])
        rated_movies.append((meta["movie_id"], stars))

    meta_by_id = {}
    for meta in catalog.values():
        meta_by_id[meta["movie_id"]] = meta
    for movie_id, stars in rated_movies:
        meta = meta_by_id.get(movie_id)
        if not meta:
            continue
        add_seed(seeds["directors"], meta["director"], stars)
        for actor in meta["actors"]:
            add_seed(seeds["actors"], actor, stars)
        for tag in meta["tags"]:
            add_seed(seeds["tags"], tag, stars)
        for genre in genres_by_movie.get(movie_id, set()):
            add_seed(seeds["genres"], genre, stars)
        if meta["year"]:
            add_seed(seeds["decades"], int(meta["year"]) // 10, stars)

    for person in survey["people"]:
        if not isinstance(person, dict):
            continue
        name = str(person.get("name", "")).strip()
        kind = person.get("kind")
        if kind == "director":
            add_seed(seeds["directors"], name, 5.0)
        elif kind == "actor":
            add_seed(seeds["actors"], name, 5.0)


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
        user_ids = [optional_user_id(payload.get("user_id"))]
    except (TypeError, ValueError):
        return jsonify({"error": "Enter a valid integer user_id"}), 400

    host = read_survey(payload)
    surveys = [host]
    names = ["You"]
    group = payload.get("group", [])
    if group is None:
        group = []
    if not isinstance(group, list):
        return jsonify({"error": "Group members must be a list"}), 400
    try:
        for member in group:
            if not isinstance(member, dict):
                raise ValueError
            member_id = optional_user_id(member.get("user_id"))
            if member_id is not None and member_id in user_ids:
                continue
            user_ids.append(member_id)
            names.append(f"Person {len(names) + 1}")
            surveys.append(read_survey({
                "veto_genres": member.get("veto_genres"),
                "top_genres": member.get("top_genres"),
                "critic": member.get("critic", "balanced"),
                "eras": host["eras"],
                "english_only": host["english_only"],
                "anchors": member.get("anchors"),
                "history": member.get("history"),
                "people": member.get("people"),
            }))
    except (TypeError, ValueError):
        return jsonify({"error": "Enter a valid integer user_id"}), 400

    try:
        conn = psycopg2.connect(database_url())
        try:
            member_rows = []
            with conn.cursor() as cur:
                cur.execute(MOVIE_GENRES_SQL)
                genres_by_movie = {row[0]: set(row[1] or []) for row in cur.fetchall()}
                cur.execute("SELECT movie_id, title, year, director, actors, tags FROM movies")
                catalog = catalog_index(cur.fetchall())
                cached_rows = {}
                for user_id in user_ids:
                    lookup_id = -1 if user_id is None else user_id
                    if lookup_id not in cached_rows:
                        cur.execute(FEATURES_SQL, (lookup_id,) * 7)
                        cached_rows[lookup_id] = cur.fetchall()
                    member_rows.append(cached_rows[lookup_id])
        finally:
            conn.close()
    except Exception:
        return jsonify({"error": "Database unavailable"}), 500

    for survey in surveys:
        apply_taste(survey, genres_by_movie, catalog)

    shared_genres = set.intersection(*(survey["top_genres"] for survey in surveys)) if surveys else set()
    all_vetoes = set().union(*(survey["veto_genres"] for survey in surveys))
    all_seen = set().union(*(survey["seen_ids"] for survey in surveys))

    by_movie: dict[int, dict] = {}
    for user_id, name, rows, survey in zip(user_ids, names, member_rows, surveys):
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
            inputs, reasons = prediction_inputs(row, survey["mu"], survey["seeds"])
            stars, _action = decide(**inputs)
            entry = by_movie.setdefault(movie_id, {
                "movie_id": movie_id,
                "title": title,
                "year": year,
                "genre": genre,
                "genres": movie_genres,
                "stars": [],
                "members": [],
                "reasons": reasons,
                "already_rated": False,
            })
            entry["stars"].append(stars)
            entry["members"].append({"name": name, "stars": float(f"{stars:.1f}")})
            for reason in reasons:
                if reason not in entry["reasons"]:
                    entry["reasons"].append(reason)
            entry["already_rated"] = entry["already_rated"] or bool(row[-1])

    ranked = []
    for entry in by_movie.values():
        if entry["already_rated"] or len(entry["stars"]) != len(user_ids):
            continue
        average, lowest, adjusted, penalized = group_score(entry["stars"])
        phrases = []
        overlap = sorted(shared_genres & entry["genres"])
        if overlap:
            phrases.append(f"Matches everyone's {' & '.join(overlap[:2])} vibe")
        for reason in entry["reasons"]:
            if len(phrases) >= 2:
                break
            phrases.append(reason[:1].upper() + reason[1:])
        explanation = f"{adjusted:.1f}★ group fit"
        if phrases:
            explanation += " • " + " • ".join(phrases[:2])
        if penalized:
            explanation += " • Penalized because someone would rate it under 3"
        ranked.append({
            "movie_id": entry["movie_id"],
            "title": entry["title"],
            "year": entry["year"],
            "genre": entry["genre"],
            "score": float(f"{(adjusted / 5) * 100:.1f}"),
            "group_stars": float(f"{adjusted:.1f}"),
            "group_average": float(f"{average:.2f}"),
            "lowest": float(f"{lowest:.2f}"),
            "members": entry["members"],
            "explanation": explanation,
        })

    ranked.sort(key=lambda item: (-item["score"], item["movie_id"]))
    return jsonify({"suggestions": ranked[:10]})


@app.get("/api/people")
def people():
    query = request.args.get("q", "").strip()
    if len(query) < 2:
        return jsonify({"people": []})
    pattern = query + "%"
    try:
        conn = psycopg2.connect(database_url())
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT name, kind FROM (
                        SELECT director AS name, 'director' AS kind, COUNT(*) AS n
                        FROM movies
                        WHERE director ILIKE %s
                        GROUP BY director
                        UNION ALL
                        SELECT btrim(actor_name), 'actor', COUNT(*)
                        FROM movies
                        CROSS JOIN LATERAL unnest(string_to_array(actors, '|')) AS actor_name
                        WHERE btrim(actor_name) ILIKE %s
                        GROUP BY btrim(actor_name)
                    ) matches
                    WHERE name IS NOT NULL AND name <> ''
                    ORDER BY n DESC, name
                    LIMIT 8
                    """,
                    (pattern, pattern),
                )
                found = [{"name": row[0], "kind": row[1]} for row in cur.fetchall()]
        finally:
            conn.close()
    except Exception:
        return jsonify({"error": "Database unavailable"}), 500
    return jsonify({"people": found})


def create_guest(cur) -> int:
    cur.execute(
        """
        INSERT INTO users (user_id, gender, age_id, occupation_id, zip_code)
        SELECT COALESCE(MAX(user_id), 0) + 1,
               'M',
               (SELECT age_id FROM age_groups ORDER BY age_id LIMIT 1),
               (SELECT occupation_id FROM occupations ORDER BY occupation_id LIMIT 1),
               '00000'
        FROM users
        RETURNING user_id
        """
    )
    return cur.fetchone()[0]


@app.post("/api/rate")
def rate():
    payload = request.get_json(silent=True) or {}
    try:
        user_id = optional_user_id(payload.get("user_id"))
        movie_id = int(payload.get("movie_id"))
        rating = int(payload.get("rating"))
        if not 1 <= rating <= 5:
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"error": "Enter a movie and a rating from 1 to 5"}), 400
    try:
        conn = psycopg2.connect(database_url())
        try:
            with conn.cursor() as cur:
                if user_id is None:
                    user_id = create_guest(cur)
                cur.execute(
                    """
                    INSERT INTO ratings (user_id, movie_id, rating, rated_at)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (user_id, movie_id) DO UPDATE
                    SET rating = EXCLUDED.rating, rated_at = EXCLUDED.rated_at
                    """,
                    (user_id, movie_id, rating, int(time.time())),
                )
            conn.commit()
        finally:
            conn.close()
    except Exception:
        return jsonify({"error": "Could not save that rating"}), 400
    return jsonify({"user_id": user_id, "movie_id": movie_id, "rating": rating})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
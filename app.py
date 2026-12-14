#!/usr/bin/env python3
"""Settled API and production frontend."""

from __future__ import annotations

import hashlib
import secrets
from contextlib import closing, contextmanager
import math
import os
import time
from pathlib import Path

import psycopg2
from flask import Flask, jsonify, request, send_from_directory, g

from model.rating_model import GLOBAL_PRIOR, smooth_mean, raw_rating
from rooms import register_rooms, Problem, validate_survey, viewer_name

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
-- Current survey and CSV entries already contribute through the in-memory seeds.
personal AS (
    SELECT movie_id,rating FROM ratings
    WHERE user_id=%s AND NOT (movie_id=ANY(%s::int[]))
),
user_genre_stats AS (
    SELECT mg.genre_id,
           COUNT(*) AS genre_cnt,
           COALESCE(SUM(r.rating), 0) AS genre_sum
    FROM personal r
    JOIN movie_genres mg ON mg.movie_id = r.movie_id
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
    FROM personal r
    JOIN movies m ON m.movie_id = r.movie_id
    WHERE m.director IS NOT NULL
    GROUP BY m.director
),
user_decade_stats AS (
    SELECT m.year / 10 AS decade,
           COUNT(*) AS decade_cnt,
           COALESCE(SUM(r.rating), 0) AS decade_sum
    FROM personal r
    JOIN movies m ON m.movie_id = r.movie_id
    GROUP BY m.year / 10
),
user_actor_stats AS (
    SELECT btrim(actor_name) AS actor,
           COUNT(*) AS actor_cnt,
           COALESCE(SUM(r.rating), 0) AS actor_sum
    FROM personal r
    JOIN movies m ON m.movie_id = r.movie_id
    CROSS JOIN LATERAL unnest(string_to_array(m.actors, '|')) AS actor_name
    WHERE btrim(actor_name) <> ''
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
    FROM personal r
    JOIN movies m ON m.movie_id = r.movie_id
    CROSS JOIN LATERAL unnest(string_to_array(m.tags, '|')) AS tag_name
    WHERE btrim(tag_name) <> ''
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
    COALESCE(ms.movie_cnt, 0) + m.external_count AS movie_cnt,
    COALESCE(ms.movie_sum, 0) + m.external_sum AS movie_sum,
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
                cur.execute(
                    "SELECT user_id FROM users WHERE user_id > 0 ORDER BY user_id"
                )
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


def prediction_inputs(row, mu: float, seeds: dict) -> dict[str, float]:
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
    genre_names = genre_names or []
    director_extra = seeds["directors"].get(director or "", (0, 0.0))
    actor_names = actor_names or []
    inputs = {
        "user_mean": smooth_mean(float(user_sum), int(user_cnt), mu),
        "movie_mean": smooth_mean(float(movie_sum), int(movie_cnt)),
        "user_all_genres": seeded_mean(
            genre_names, genre_cnts, genre_sums, seeds["genres"], mu
        ),
        "user_director": smooth_mean(
            float(director_sum) + director_extra[1],
            int(director_cnt) + director_extra[0],
            mu,
        ),
        "user_actors": seeded_mean(
            actor_names, actor_cnts, actor_sums, seeds["actors"], mu
        ),
        "user_decade": smooth_mean(
            float(decade_sum) + seeds["decades"].get(int(year) // 10, (0, 0.0))[1],
            int(decade_cnt) + seeds["decades"].get(int(year) // 10, (0, 0.0))[0],
            mu,
        ),
        "user_tags": seeded_mean(
            tag_names or [], tag_cnts, tag_sums, seeds["tags"], mu
        ),
        "log_movie_count": math.log1p(int(movie_cnt)),
    }
    return inputs


ERA_RANGES = {
    "2020s": (2020, 2029),
    "2010s": (2010, 2019),
    "2000s": (2000, 2009),
    "1990s": (1990, 1999),
    "older": (1870, 1989),
}
# Apply the survey adjustment once, after the frozen ridge equation.
CRITIC_OFFSET = {"easy": 0.20, "balanced": 0.0, "tough": -0.20}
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
    penalized = len(stars) > 1 and lowest < 3.0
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
        smoothed.append(
            smooth_mean(float(rating_sum) + extra_sum, int(count) + extra_count, mu)
        )
    return sum(smoothed) / len(smoothed)


def read_survey(payload: dict) -> dict:
    critic = payload.get("critic", "balanced")
    return {
        "offset": CRITIC_OFFSET.get(critic, 0.0),
        "veto_genres": set(text_list(payload.get("veto_genres"), 3)),
        "top_genres": set(text_list(payload.get("top_genres"), 3)),
        "eras": [era for era in text_list(payload.get("eras"), 5) if era in ERA_RANGES],
        "english_only": bool(payload.get("english_only")),
        "anchors": payload.get("anchors")
        if isinstance(payload.get("anchors"), list)
        else [],
        "history": payload.get("history")
        if isinstance(payload.get("history"), list)
        else [],
        "people": payload.get("people")
        if isinstance(payload.get("people"), list)
        else [],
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


def catalog_index(rows) -> tuple[dict, dict]:
    index = {}
    by_id = {}
    for movie_id, title, year, director, actors, tags, country in rows:
        meta = {
            "movie_id": movie_id,
            "title": title,
            "year": year,
            "director": director,
            "actors": top_piped(actors),
            "tags": top_piped(tags),
            "country": country,
        }
        by_id[movie_id] = meta
        for name in {title.lower(), article_key(title)}:
            key = (name, int(year))
            # Do not silently map an ambiguous title and year to the wrong film.
            index[key] = None if key in index else meta
    return index, by_id


def apply_taste(survey: dict, genres_by_movie: dict[int, set], catalog: tuple) -> None:
    seeds = survey["seeds"]
    for genre in survey["top_genres"]:
        add_seed(seeds["genres"], genre, 4.5)
    catalog, meta_by_id = catalog
    rated_movies, report = resolve_history(survey["history"], catalog, meta_by_id)
    survey["import_report"] = report
    # Current explicit answers take precedence over imported records.
    for item in survey["anchors"]:
        try:
            movie_id = int(item["movie_id"])
            stars = ANCHOR_STARS.get(item.get("rating"))
        except (KeyError, TypeError, ValueError):
            continue
        if stars and movie_id in meta_by_id:
            rated_movies[movie_id] = stars
    survey["seen_ids"].update(rated_movies)
    for movie_id, stars in rated_movies.items():
        meta = meta_by_id[movie_id]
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


app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024


@app.before_request
def browser():
    if request.path.startswith("/api/"):
        key = request.cookies.get("settled_viewer")
        if not key:
            key = secrets.token_urlsafe(32)
            if request.method == "POST" or request.path == "/api/genres":
                g.new_key = key
        g.viewer = hashlib.sha256(key.encode()).hexdigest()


@app.after_request
def response_settings(response):
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    if g.get("new_key"):
        response.set_cookie(
            "settled_viewer",
            g.new_key,
            max_age=90 * 86400,
            httponly=True,
            samesite="Lax",
            secure=request.is_secure or os.getenv("SECURE_COOKIES") == "1",
        )
    return response


@app.errorhandler(Problem)
def problem(error):
    return jsonify(error=str(error)), error.status


@app.errorhandler(psycopg2.Error)
def db_error(error):
    app.logger.error("PostgreSQL error %s", error.pgcode)
    return jsonify(error="Database unavailable. Try again shortly."), 503


@app.errorhandler(413)
def too_large(error):
    return jsonify(error="This file is too large. Try a smaller export."), 413


@contextmanager
def transaction():
    with closing(psycopg2.connect(database_url())) as con, con, con.cursor() as cur:
        yield cur


def payload():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise Problem("Expected a JSON object.")
    return data


@app.get("/api/genres")
def genres():
    with transaction() as cur:
        cur.execute("SELECT name FROM genres ORDER BY name")
        names = [r[0] for r in cur]
        cur.execute("SELECT DISTINCT year FROM movies ORDER BY year")
        years = [r[0] for r in cur]
        cur.execute(
            "SELECT EXISTS(SELECT FROM users WHERE browser_hash=%s)", (g.viewer,)
        )
        returning = cur.fetchone()[0]
        cur.execute(
            """SELECT movie_id,title FROM movies
                       ORDER BY array_position(%s::int[],movie_id),movie_id LIMIT 8""",
            ([1, 260, 318, 296, 2571, 593, 1197, 480],),
        )
        anchors = [dict(movie_id=mid, title=title) for mid, title in cur]
    eras = []
    for key, (low, high) in ERA_RANGES.items():
        available = [y for y in years if low <= y <= high]
        if available:
            left, right = available[0], available[-1]
            eras.append(
                dict(id=key, label=str(left) if left == right else f"{left}–{right}")
            )
    return jsonify(genres=names, eras=eras, returning=returning, anchors=anchors)


def catalog_for(cur):
    cur.execute(
        "SELECT movie_id, title, year, director, actors, tags, country FROM movies"
    )
    return catalog_index(cur.fetchall())


def resolve_history(history, catalog, by_id):
    unique = {}
    matched = 0
    for item in history:
        if not isinstance(item, dict):
            continue
        try:
            stars = float(item["rating"])
            if not 0.5 <= stars <= 5:
                continue
            if "movie_id" in item:
                meta = by_id.get(int(item["movie_id"]))
            else:
                title = item["title"].strip()
                year = int(item["year"])
                meta = catalog.get((title.lower(), year)) or catalog.get(
                    (article_key(title), year)
                )
        except (TypeError, ValueError, KeyError, AttributeError):
            continue
        if meta:
            matched += 1
            unique[meta["movie_id"]] = stars
    return unique, dict(
        matched=len(unique),
        unmatched=len(history) - matched,
        duplicates=matched - len(unique),
    )


@app.post("/api/import")
def preview_history():
    history = payload().get("history")
    if not isinstance(history, list) or len(history) > 20000:
        raise Problem("Choose at most 20,000 rows.")
    with transaction() as cur:
        catalog, by_id = catalog_for(cur)
        movies, report = resolve_history(history, catalog, by_id)
    return jsonify(
        history=[dict(movie_id=k, rating=v) for k, v in movies.items()], report=report
    )


def guest_id(cur, viewer):
    cur.execute("SELECT user_id FROM users WHERE browser_hash=%s", (viewer,))
    record = cur.fetchone()
    return record[0] if record else None


def eligible_genres(genres, surveys):
    # OR within one person's selections, AND across people. No implicit fallback.
    return all(
        not genres & s["veto_genres"]
        and (not s["top_genres"] or genres & s["top_genres"])
        for s in surveys
    )


def recommend(cur, people, settings):
    surveys = [read_survey(p["survey"]) for p in people]
    catalog = catalog_for(cur)
    _, by_id = catalog
    cur.execute(MOVIE_GENRES_SQL)
    genre_map = {row[0]: set(row[1]) for row in cur}
    for survey in surveys:
        apply_taste(survey, genre_map, catalog)
    seen = set().union(*(s["seen_ids"] for s in surveys))
    allowed = {
        mid
        for mid, film in by_id.items()
        if mid not in seen
        and eligible_genres(genre_map.get(mid, set()), surveys)
        and year_allowed(film["year"], settings.get("eras", []))
        and (not settings.get("english_only") or film["country"] in ENGLISH_COUNTRIES)
    }
    # Compute the data for an anonymous viewer only once per request.
    rows = {}
    for person, survey in zip(people, surveys):
        if not allowed:
            break
        uid = person.get("uid") or -1
        if uid not in rows:
            cur.execute(
                FEATURES_SQL + " WHERE m.movie_id=ANY(%s) AND rt.movie_id IS NULL",
                (
                    uid,
                    uid,
                    list(survey["seen_ids"]) if uid != -1 else [],
                    uid,
                    list(allowed),
                ),
            )
            rows[uid] = {row[0]: row for row in cur}
        allowed.intersection_update(rows[uid])
    ranked = []
    favorite_matches = set()
    for mid in allowed:
        names = sorted(genre_map.get(mid, set()))
        reasons = []
        raw = []
        for person, s in zip(people, surveys):
            row = rows[person.get("uid") or -1][mid]
            inputs = prediction_inputs(row, GLOBAL_PRIOR, s["seeds"])
            raw.append(raw_rating(**inputs) + s["offset"])
            picked = sorted(s["top_genres"].intersection(names))
            if picked:
                reasons.append(person["name"] + " · " + ", ".join(picked))
            for p in s["people"]:
                if (p["kind"] == "director" and p["name"] == row[11]) or (
                    p["kind"] == "actor" and p["name"] in (row[14] or [])
                ):
                    favorite_matches.add(mid)
                    reasons.insert(0, f"{person['name']} picked {p['name']}")
        stars = [min(5.0, max(1.0, x)) for x in raw]
        avg, lowest, fit, penalty = group_score(stars)
        if penalty:
            reasons.insert(0, "Group adjustment for a prediction below 3")
        members = [
            dict(name=p["name"], stars=round(x, 1)) for p, x in zip(people, stars)
        ]
        ranked.append(
            (
                fit,
                sum(raw) / len(raw),
                dict(
                    movie_id=mid,
                    title=row[1],
                    year=row[2],
                    genre=row[3],
                    genres=names,
                    score=round(fit * 20, 1),
                    group_stars=round(fit, 1),
                    group_average=round(avg, 2),
                    lowest=round(lowest, 2),
                    members=members,
                    explanation=" • ".join([f"{fit:.1f}★ group fit", *reasons[:3]]),
                ),
            )
        )
    ranked.sort(key=lambda r: (-r[0], -r[1], r[2]["movie_id"]))
    shortlist = [r[2] for r in ranked[:10]]
    # Reserve the last slot for the best qualifying favorite if otherwise absent.
    if favorite_matches and not any(
        m["movie_id"] in favorite_matches for m in shortlist
    ):
        shortlist[-1] = next(
            r[2] for r in ranked if r[2]["movie_id"] in favorite_matches
        )
    return {"suggestions": shortlist, "eligible": len(ranked)}


@app.post("/api/suggestions")
def suggestions():
    data = payload()
    group = data.get("group", [])
    if not isinstance(group, list) or len(group) > 11:
        raise Problem("Use up to 12 viewers.")
    people = []
    with transaction() as cur:
        for index, entry in enumerate([data, *group]):
            survey = validate_survey(entry)
            name = viewer_name(
                entry.get("name") or ("You" if not index else f"Person {index + 1}")
            )
            try:
                uid = optional_user_id(entry.get("user_id"))
            except (TypeError, ValueError):
                raise Problem("Invalid user ID.")
            # Only public sample IDs can be supplied explicitly.
            if uid is not None and not 0 < uid <= 2147483647:
                raise Problem("Invalid user ID.")
            if uid is None and index == 0:
                uid = guest_id(cur, g.viewer)
            if uid is not None and any(p["uid"] == uid for p in people):
                continue
            if any(p["name"].casefold() == name.casefold() for p in people):
                raise Problem("Choose a different name for each person.")
            people.append(dict(name=name, survey=survey, uid=uid))
        return jsonify(recommend(cur, people, people[0]["survey"]))


register_rooms(app, transaction, payload, recommend, guest_id)


@app.get("/api/people")
def people():
    query = request.args.get("q", "").strip()
    if len(query) < 2:
        return jsonify({"people": []})
    pattern = "%" + query + "%"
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


@app.post("/api/rate")
def rate():
    data = payload()
    mid, stars = data.get("movie_id"), data.get("rating")
    if (
        type(mid) != int
        or not 0 < mid <= 2147483647
        or type(stars) != int
        or not 1 <= stars <= 5
    ):
        raise Problem("Select a film and an integer rating from 1 to 5.")
    with transaction() as cur:
        cur.execute("SELECT 1 FROM movies WHERE movie_id=%s", (mid,))
        if not cur.fetchone():
            raise Problem("Film not in catalog.")
        # A browser gets one profile. Client-supplied IDs never select a write target.
        cur.execute(
            """INSERT INTO users(user_id,browser_hash)
            VALUES(nextval('browser_ids'),%s)
            ON CONFLICT (browser_hash) WHERE browser_hash IS NOT NULL
            DO UPDATE SET browser_hash=EXCLUDED.browser_hash RETURNING user_id""",
            (g.viewer,),
        )
        uid = cur.fetchone()[0]
        cur.execute(
            """INSERT INTO ratings(user_id,movie_id,rating,rated_at)
              VALUES(%s,%s,%s,%s) ON CONFLICT(user_id,movie_id)
              DO UPDATE SET rating=EXCLUDED.rating,rated_at=EXCLUDED.rated_at""",
            (uid, mid, stars, int(time.time())),
        )
    return jsonify(movie_id=mid, rating=stars)


@app.post("/api/forget")
def forget():
    payload()
    with transaction() as cur:
        cur.execute(
            "UPDATE users SET browser_hash=NULL WHERE browser_hash=%s", (g.viewer,)
        )
    return jsonify(ok=True)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))

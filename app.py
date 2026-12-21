"""Settled API and production frontend."""

from __future__ import annotations

import hashlib
import heapq
import math
import os
import re
import secrets
import time
import unicodedata
from contextlib import closing, contextmanager
from pathlib import Path

import psycopg2
from flask import Flask, g, jsonify, request, send_from_directory

from model.rating_model import GLOBAL_PRIOR, raw_rating, smooth_mean
from rooms import ROOM_CAPACITY, Problem, register_rooms, validate_survey, viewer_name

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "frontend" / "dist"

SAMPLE_SQL = """
SELECT movie_id, title, year
FROM movies
ORDER BY movie_id
LIMIT 3
"""

# Movie statistics are independent of the viewer. Aggregate once per shortlist.
MOVIE_STATS_SQL = """
SELECT m.movie_id,
       COALESCE(s.n, 0) + m.external_count,
       COALESCE(s.total, 0) + m.external_sum
FROM movies m
LEFT JOIN (SELECT movie_id, COUNT(*) AS n, SUM(rating) AS total
           FROM ratings GROUP BY movie_id) s ON m.movie_id = s.movie_id
WHERE m.movie_id = ANY(%s)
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
    raise Problem("The movie database is not configured.", 503)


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
    with transaction() as cur:
        cur.execute("SELECT user_id FROM users WHERE user_id > 0 ORDER BY user_id")
        user_ids = [row[0] for row in cur.fetchall()]
        cur.execute("SELECT movie_id FROM movies ORDER BY movie_id")
        movie_ids = [row[0] for row in cur.fetchall()]
    return jsonify({"user_ids": user_ids, "movie_ids": movie_ids})


@app.get("/api/sample")
def sample():
    return jsonify(movie_sample())


def mean_affinity(names, affinities):
    if not names:
        return GLOBAL_PRIOR
    return sum(affinities.get(n, GLOBAL_PRIOR) for n in names) / len(names)


def predicted_stars(film, names, stats, survey):
    affinities = survey["affinities"]
    movie_mean, log_count = stats
    return (
        raw_rating(
            user_mean=survey["user_mean"],
            movie_mean=movie_mean,
            user_all_genres=mean_affinity(names, affinities["genres"]),
            user_director=affinities["directors"].get(film["director"], GLOBAL_PRIOR),
            user_actors=mean_affinity(film["actors"], affinities["actors"]),
            user_decade=affinities["decades"].get(film["year"] // 10, GLOBAL_PRIOR),
            user_tags=mean_affinity(film["tags"], affinities["tags"]),
            log_movie_count=log_count,
        )
        + survey["offset"]
    )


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
SELECT mg.movie_id, array_agg(g.name ORDER BY g.genre_id)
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


def credit_names(text):
    return tuple(
        dict.fromkeys(name.strip() for name in (text or "").split("|") if name.strip())
    )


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


def title_key(title):
    """Handle English articles and accents without fuzzy matching across years."""
    normalized = unicodedata.normalize("NFKD", title.casefold().replace("’", "'"))
    words = "".join(c for c in normalized if not unicodedata.combining(c))
    return re.sub(r"^(.+), (the|a|an)$", r"\2 \1", " ".join(words.split()))


def title_keys(title):
    # MovieLens appends alternate and original-language names in parentheses.
    # A collision on any alias is ambiguous and never picks an arbitrary film.
    keys = {title_key(title)}
    base = title
    while match := re.fullmatch(r"(.+?)\s+\(([^()]+)\)", base):
        base, alias = match.groups()
        keys.add(title_key(base))
        keys.add(title_key(re.sub(r"^a\.k\.a\.\s+", "", alias, flags=re.IGNORECASE)))
    return keys


def catalog_index(rows, index_titles=True) -> tuple[dict, dict]:
    index = {}
    by_id = {}
    for movie_id, title, year, director, actors, tags, country, *extra in rows:
        meta = {
            "movie_id": movie_id,
            "title": title,
            "year": year,
            "director": director,
            "actors": credit_names(actors),
            "tags": credit_names(tags),
            "country": country,
        }
        by_id[movie_id] = meta
        if not index_titles:
            continue
        # MovieLens stores digits, sometimes without leading zeroes. IMDb
        # exports use a tt prefix. Keep ambiguous identifiers unmatchable.
        raw_id = str(extra[0] or "").strip().removeprefix("tt") if extra else ""
        if re.fullmatch(r"[0-9]{1,10}", raw_id) and int(raw_id):
            imdb = "tt" + raw_id.zfill(7)
            meta["imdb_id"] = imdb
            index[imdb] = None if imdb in index else meta
        for name in title_keys(title):
            key = (name, int(year))
            # Do not silently map an ambiguous title and year to the wrong film.
            index[key] = None if key in index else meta
    return index, by_id


def apply_taste(
    survey: dict, genres_by_movie: dict[int, set], catalog: tuple, saved=None
) -> None:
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
    # Explicit answers take precedence, followed by imports and saved ratings.
    # The user mean remains the mean of the saved ratings in the frozen model.
    saved = saved or {}
    survey["user_mean"] = smooth_mean(sum(saved.values()), len(saved))
    explicit = set(rated_movies)
    for movie_id, stars in saved.items():
        if movie_id in meta_by_id:
            rated_movies.setdefault(movie_id, stars)
    survey["seen_ids"].update(rated_movies)
    for movie_id, stars in rated_movies.items():
        meta = meta_by_id[movie_id]
        add_seed(seeds["directors"], meta["director"], stars)
        limit = 5 if movie_id in explicit else None
        for actor in meta["actors"][:limit]:
            add_seed(seeds["actors"], actor, stars)
        for tag in meta["tags"][:limit]:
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

    survey["affinities"] = {
        category: {
            key: smooth_mean(total, count) for key, (count, total) in bucket.items()
        }
        for category, bucket in seeds.items()
    }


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
        cur.execute("""SELECT name FROM genres g WHERE EXISTS
                (SELECT 1 FROM movie_genres mg WHERE mg.genre_id=g.genre_id)
                ORDER BY name""")
        names = [r[0] for r in cur]
        cur.execute(
            """SELECT year, bool_or(country=ANY(%s))
                       FROM movies GROUP BY year ORDER BY year""",
            (sorted(ENGLISH_COUNTRIES),),
        )
        years = dict(cur.fetchall())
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
    english_eras = []
    for key, (low, high) in ERA_RANGES.items():
        available = [y for y in years if low <= y <= high]
        if available:
            if any(years[y] for y in available):
                english_eras.append(key)
            left, right = available[0], available[-1]
            eras.append(
                dict(id=key, label=str(left) if left == right else f"{left}–{right}")
            )
    return jsonify(
        genres=names,
        eras=eras,
        english_eras=english_eras,
        returning=returning,
        anchors=anchors,
    )


def catalog_for(cur, index_titles=True):
    cur.execute(
        "SELECT movie_id, title, year, director, actors, tags, country, imdb_id FROM movies"
    )
    return catalog_index(cur, index_titles)


def resolve_history(history, catalog, by_id):
    unique = {}
    matched = 0
    for item in history:
        if not isinstance(item, dict):
            continue
        try:
            stars = item["rating"]
            if (
                type(stars) not in (float, int)
                or not 0.5 <= stars <= 5
                or (stars * 2) % 1
            ):
                continue
            if "movie_id" in item:
                meta = (
                    by_id.get(item["movie_id"])
                    if type(item["movie_id"]) is int
                    else None
                )
            else:
                title = item["title"].strip()
                year = item["year"]
                if not title or type(year) is not int:
                    continue
                imdb = item.get("imdb_id")
                if imdb is not None and not re.fullmatch(r"tt[0-9]{7,10}", imdb):
                    continue
                if imdb in catalog:
                    meta = catalog[imdb]
                    if meta and meta["year"] != year:
                        continue
                else:
                    meta = catalog.get((title_key(title), year))
                    if imdb and meta and meta.get("imdb_id"):
                        continue  # A known, conflicting ID rules out a title match.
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
    needs_titles = any(
        "title" in item for survey in surveys for item in survey["history"]
    )
    catalog = catalog_for(cur, needs_titles)
    _, by_id = catalog
    cur.execute(MOVIE_GENRES_SQL)
    primary = {}
    genre_map = {}
    for mid, genres in cur:
        primary[mid] = genres[0]
        genre_map[mid] = set(genres)

    # A single indexed lookup covers the whole group. Never materialize a second
    # copy of all movie features for each returning viewer.
    histories = {p["uid"]: {} for p in people if p.get("uid") is not None}
    if histories:
        cur.execute(
            "SELECT user_id,movie_id,rating FROM ratings WHERE user_id=ANY(%s)",
            (list(histories),),
        )
        for uid, mid, stars in cur:
            histories[uid][mid] = stars
    for person, survey in zip(people, surveys, strict=True):
        apply_taste(survey, genre_map, catalog, histories.get(person.get("uid")))

    seen = set().union(*(s["seen_ids"] for s in surveys))

    def matches(mid):
        film = by_id[mid]
        return (
            eligible_genres(genre_map.get(mid, set()), surveys)
            and year_allowed(film["year"], settings.get("eras", []))
            and (
                not settings.get("english_only") or film["country"] in ENGLISH_COUNTRIES
            )
        )

    allowed = {mid for mid in by_id if mid not in seen and matches(mid)}
    if not allowed:
        vetoes = set().union(*(s["veto_genres"] for s in surveys))
        if any(s["top_genres"] and s["top_genres"] <= vetoes for s in surveys):
            reason = (
                "All of one viewer’s picks were vetoed. Change a Want or Veto choice."
            )
        elif any(matches(mid) for mid in seen if mid in by_id):
            reason = (
                "All matching films were already rated. Try another genre or period."
            )
        elif settings.get("english_only"):
            reason = "Try a wider period, fewer genre rules or turning off the country filter."
        else:
            reason = "Widen the period or change a genre choice."
        return {"suggestions": [], "eligible": 0, "empty_reason": reason}
    cur.execute(MOVIE_STATS_SQL, (list(allowed),))
    # Only retain the best ten candidates and the best eligible favorite.
    ranked = []
    best_favorite = None
    for mid, count, total in cur:
        stats = smooth_mean(float(total), count), math.log1p(count)
        film = by_id[mid]
        names = sorted(genre_map.get(mid, set()))
        favorite = False

        reasons = []
        raw = []
        for person, s in zip(people, surveys, strict=True):
            raw.append(predicted_stars(film, names, stats, s))
            picked = sorted(s["top_genres"].intersection(names))
            if picked:
                reasons.append(person["name"] + " · " + ", ".join(picked))
            for p in s["people"]:
                if (p["kind"] == "director" and p["name"] == film["director"]) or (
                    p["kind"] == "actor" and p["name"] in film["actors"]
                ):
                    favorite = True
                    reasons.insert(0, f"{person['name']} picked {p['name']}")
        stars = [min(5.0, max(1.0, x)) for x in raw]
        avg, lowest, fit, penalty = group_score(stars)
        if penalty:
            reasons.insert(0, "Group adjustment for a prediction below 3")
        members = [
            dict(name=p["name"], stars=round(x, 1))
            for p, x in zip(people, stars, strict=True)
        ]
        item = (
            fit,
            sum(raw) / len(raw),
            -mid,
            favorite,
            dict(
                movie_id=mid,
                title=film["title"],
                year=film["year"],
                genre=primary.get(mid),
                genres=names,
                score=round(fit * 20, 1),
                group_stars=round(fit, 1),
                group_average=round(avg, 2),
                lowest=round(lowest, 2),
                members=members,
                explanation=" • ".join([f"{fit:.1f}★ group fit", *reasons[:3]]),
            ),
        )
        if len(ranked) < 10:
            heapq.heappush(ranked, item)
        else:
            heapq.heappushpop(ranked, item)
        if favorite and (best_favorite is None or item > best_favorite):
            best_favorite = item
    ranked.sort(reverse=True)
    if best_favorite and not any(item[3] for item in ranked):
        ranked[-1] = best_favorite
    return {"suggestions": [item[4] for item in ranked], "eligible": len(allowed)}


@app.post("/api/suggestions")
def suggestions():
    data = payload()
    group = data.get("group", [])
    if not isinstance(group, list) or len(group) >= ROOM_CAPACITY:
        raise Problem(f"Use up to {ROOM_CAPACITY} viewers.")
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
                raise Problem("Invalid user ID.") from None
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
    # Treat names containing SQL pattern characters as literal text.
    pattern = "%" + re.sub(r"([\\%_])", r"\\\1", query) + "%"
    with transaction() as cur:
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
    return jsonify({"people": found})


@app.get("/api/rate/<int:movie_id>")
def saved_rating(movie_id):
    if not 0 < movie_id <= 2147483647:
        raise Problem("Invalid movie ID.")
    with transaction() as cur:
        cur.execute(
            """SELECT rating FROM ratings JOIN users USING(user_id)
               WHERE browser_hash=%s AND movie_id=%s""",
            (g.viewer, movie_id),
        )
        row = cur.fetchone()
    return jsonify(rating=int(row[0]) if row else None)


@app.post("/api/rate")
def rate():
    data = payload()
    mid, stars = data.get("movie_id"), data.get("rating")
    if (
        type(mid) is not int
        or not 0 < mid <= 2147483647
        or type(stars) is not int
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

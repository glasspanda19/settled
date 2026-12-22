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
from itertools import islice
from pathlib import Path

import psycopg2
from flask import Flask, g, jsonify, request, send_from_directory

from model.rating_model import (
    ACTOR_EMPHASIS,
    COEF_ACTORS,
    COEF_ALL_GENRES,
    COEF_DECADE,
    COEF_DIRECTOR,
    COEF_MOVIE,
    COEF_TAGS,
    COEF_USER,
    DIRECTOR_EMPHASIS,
    GLOBAL_PRIOR,
    emphasize,
    smooth_mean,
)
from rooms import ROOM_CAPACITY, Problem, register_rooms, validate_survey, viewer_name

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "frontend" / "dist"

SAMPLE_SQL = """
SELECT movie_id, title, year
FROM movies
ORDER BY movie_id
LIMIT 3
"""

SHORTLIST_PAGE = 10
SHORTLIST_MAX = 100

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


def mean_known_affinity(names, affinities):
    known = [affinities[name] for name in names if name in affinities]
    if not known:
        return None
    return sum(known) / len(known)


def named_people(survey):
    people = []
    for person in survey.get("people") or []:
        if not isinstance(person, dict):
            continue
        name = str(person.get("name", "")).strip()
        kind = person.get("kind")
        if name and kind in ("director", "actor"):
            people.append({"name": name, "kind": kind})
    return people


def survey_has_taste(survey) -> bool:
    return bool(
        survey["top_genres"]
        or named_people(survey)
        or survey.get("tags")
        or survey["seen_ids"]
        or survey.get("saved_count")
    )


def credit_affinity(names, affinities, favorites, scale):
    """A named favorite keeps its own score instead of being averaged away."""
    hits = [affinities[name] for name in names if name in favorites and name in affinities]
    base = max(hits) if hits else mean_affinity(names, affinities)
    return emphasize(base, scale)


def predicted_stars(film, names, stats, survey):
    movie_mean, _log_count = stats
    if not survey_has_taste(survey):
        return movie_mean

    affinities = survey["affinities"]
    people = named_people(survey)
    directors = {p["name"] for p in people if p["kind"] == "director"}
    actors = {p["name"] for p in people if p["kind"] == "actor"}
    rated = bool(survey["seen_ids"] or survey.get("saved_count"))
    director = film["director"]

    # Mix only the signals this viewer actually supplied. movie_mean stays as
    # the tie-break so two equally matching films still sort by rating.
    weighted = [(COEF_MOVIE, movie_mean)]
    if survey.get("saved_count"):
        weighted.append((abs(COEF_USER), survey["user_mean"]))
    if survey["top_genres"] or (rated and affinities["genres"]):
        genre = mean_known_affinity(names, affinities["genres"])
        if genre is None:
            genre = mean_affinity(names, affinities["genres"])
        weighted.append((COEF_ALL_GENRES, genre))
    if directors or (rated and affinities["directors"]):
        weighted.append(
            (
                COEF_DIRECTOR,
                credit_affinity(
                    [director] if director else [],
                    affinities["directors"],
                    directors,
                    DIRECTOR_EMPHASIS,
                ),
            )
        )
    if actors or (rated and affinities["actors"]):
        weighted.append(
            (
                COEF_ACTORS,
                credit_affinity(
                    film["actors"], affinities["actors"], actors, ACTOR_EMPHASIS
                ),
            )
        )
    if rated:
        decade = affinities["decades"].get(film["year"] // 10)
        if decade is not None:
            weighted.append((COEF_DECADE, decade))
        tags = mean_known_affinity(film["tags"], affinities["tags"])
        if tags is not None:
            weighted.append((COEF_TAGS, tags))
    total = sum(weight for weight, _ in weighted)
    return sum(weight * value for weight, value in weighted) / total


ERA_RANGES = {
    "silent": (1870, 1926),
    "golden": (1927, 1959),
    "new_hollywood": (1960, 1979),
    "80s": (1980, 1989),
    "90s": (1990, 1999),
    "2000s": (2000, 2009),
    "2010s": (2010, 2019),
    "modern": (2020, 2100),
    "2020s": (2020, 2029),
    "older": (1870, 1989),
}
ERAS = [
    dict(
        id="silent",
        label="Silent Era",
        start=1870,
        end=1926,
        years="Before 1927",
        description="Silent films, early cinema",
    ),
    dict(
        id="golden",
        label="Golden Age",
        start=1927,
        end=1959,
        years="1927–1959",
        description="Classic Hollywood, musicals, film noir",
    ),
    dict(
        id="new_hollywood",
        label="New Hollywood",
        start=1960,
        end=1979,
        years="1960–1979",
        description="More experimental filmmaking, influential directors",
    ),
    dict(
        id="80s",
        label="80s",
        start=1980,
        end=1989,
        years="1980–1989",
        description="Blockbusters, action, adventure, practical effects",
    ),
    dict(
        id="90s",
        label="90s",
        start=1990,
        end=1999,
        years="1990–1999",
        description="Independent cinema, thrillers, iconic franchises",
    ),
    dict(
        id="2000s",
        label="2000s",
        start=2000,
        end=2009,
        years="2000–2009",
        description="Fantasy franchises, superhero beginnings, digital filmmaking",
    ),
    dict(
        id="2010s",
        label="2010s",
        start=2010,
        end=2019,
        years="2010–2019",
        description="Streaming growth, cinematic universes, modern storytelling",
    ),
    dict(
        id="modern",
        label="Modern",
        start=2020,
        end=2100,
        years="2020–present",
        description="Contemporary filmmaking and current releases",
    ),
]
ANCHOR_STARS = {"loved": 5.0, "liked": 4.0, "meh": 2.0}
FAVORITE_WEIGHT = 5

MOVIE_GENRES_SQL = """
SELECT movie_id, string_to_array(genre, '|')
FROM movies
WHERE genre IS NOT NULL AND genre <> ''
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


def year_bounds(settings: dict) -> tuple[int | None, int | None]:
    year_min = settings.get("year_min")
    year_max = settings.get("year_max")
    if type(year_min) is int or type(year_max) is int:
        return (
            year_min if type(year_min) is int else None,
            year_max if type(year_max) is int else None,
        )
    ranges = [
        ERA_RANGES[era]
        for era in settings.get("eras") or []
        if era in ERA_RANGES
    ]
    if not ranges:
        return None, None
    return min(low for low, _ in ranges), max(high for _, high in ranges)


def year_allowed(year: int, settings: dict) -> bool:
    year_min, year_max = year_bounds(settings)
    value = int(year)
    if year_min is not None and value < year_min:
        return False
    if year_max is not None and value > year_max:
        return False
    return True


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
    return {
        "veto_genres": set(text_list(payload.get("veto_genres"), 3)),
        "top_genres": set(text_list(payload.get("top_genres"), 3)),
        "eras": [era for era in text_list(payload.get("eras"), 8) if era in ERA_RANGES],
        "year_min": payload.get("year_min")
        if type(payload.get("year_min")) is int
        else None,
        "year_max": payload.get("year_max")
        if type(payload.get("year_max")) is int
        else None,
        "anchors": payload.get("anchors")
        if isinstance(payload.get("anchors"), list)
        else [],
        "liked": payload.get("liked")
        if isinstance(payload.get("liked"), list)
        else [],
        "history": payload.get("history")
        if isinstance(payload.get("history"), list)
        else [],
        "people": payload.get("people")
        if isinstance(payload.get("people"), list)
        else [],
        "tags": text_list(payload.get("tags"), 20),
        "seen_ids": set(),
        "saved_count": 0,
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
    for item in survey["liked"]:
        try:
            movie_id = int(item["movie_id"] if isinstance(item, dict) else item)
        except (KeyError, TypeError, ValueError):
            continue
        if movie_id in meta_by_id:
            rated_movies[movie_id] = 4.0
    # Explicit answers take precedence, followed by imports and saved ratings.
    # The user mean remains the mean of the saved ratings in the frozen model.
    saved = saved or {}
    survey["saved_count"] = len(saved)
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
            for _ in range(FAVORITE_WEIGHT):
                add_seed(seeds["directors"], name, 5.0)
        elif kind == "actor":
            for _ in range(FAVORITE_WEIGHT):
                add_seed(seeds["actors"], name, 5.0)

    for tag in survey.get("tags") or []:
        for _ in range(FAVORITE_WEIGHT):
            add_seed(seeds["tags"], tag, 5.0)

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
        cur.execute("""SELECT DISTINCT btrim(name)
                       FROM movies, unnest(string_to_array(genre, '|')) AS name
                       WHERE btrim(name) <> ''
                       ORDER BY 1""")
        names = [r[0] for r in cur]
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
    return jsonify(
        genres=names,
        eras=ERAS,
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
    return wanted_genres(genres, surveys) and not vetoed_genres(genres, surveys)


def wanted_genres(genres, surveys):
    return all(not s["top_genres"] or genres & s["top_genres"] for s in surveys)


def vetoed_genres(genres, surveys):
    return any(genres & s["veto_genres"] for s in surveys)


def film_matches_people(film, people):
    if not people:
        return True
    for person in people:
        if person["kind"] == "director" and person["name"] == film["director"]:
            return True
        if person["kind"] == "actor" and person["name"] in film["actors"]:
            return True
    return False


def eligible_people(film, surveys):
    # OR within one person's picks, AND across people. A blank list adds no constraint.
    return all(film_matches_people(film, named_people(survey)) for survey in surveys)


def empty_reason(by_id, genre_map, surveys, settings, seen):
    vetoes = set().union(*(s["veto_genres"] for s in surveys))
    if any(s["top_genres"] and s["top_genres"] <= vetoes for s in surveys):
        return "All of one viewer’s picks were vetoed. Change a Want or Veto choice."

    def genre_ok(mid):
        return eligible_genres(genre_map.get(mid, set()), surveys)

    def people_ok(mid):
        return eligible_people(by_id[mid], surveys)

    def era_ok(mid):
        return year_allowed(by_id[mid]["year"], settings)

    any_people = any(named_people(survey) for survey in surveys)
    people_any = [mid for mid in by_id if people_ok(mid)]
    people_era_unseen = [
        mid for mid in people_any if mid not in seen and era_ok(mid)
    ]
    matching = [
        mid
        for mid in by_id
        if genre_ok(mid) and people_ok(mid) and era_ok(mid)
    ]
    if any_people and not people_any:
        return "No films match the chosen actors or directors. Change a people pick."
    if any_people and not people_era_unseen:
        if any(mid in seen and era_ok(mid) for mid in people_any):
            return "All matching films were already rated. Try another genre or period."
        return (
            "No films by the chosen actors or directors fit this period. "
            "Widen the period or change a people pick."
        )
    if any_people and people_era_unseen and not any(genre_ok(mid) for mid in people_era_unseen):
        return (
            "No films match both the chosen people and genres. "
            "Change a Want or a people pick."
        )
    if matching and all(mid in seen for mid in matching):
        return "All matching films were already rated. Try another genre or period."
    if any(
        mid not in seen and genre_ok(mid) and people_ok(mid) for mid in by_id
    ):
        return "This period is too narrow. Widen the era slider."
    return "Widen the period or change a genre choice."


def display_tier(mid, by_id, genre_map, surveys, settings, seen):
    """Lower tiers stay closer to the survey. Later tiers fill a short list."""
    film = by_id[mid]
    genres = genre_map.get(mid, set())
    unseen = mid not in seen
    allowed = not vetoed_genres(genres, surveys)
    era_ok = year_allowed(film["year"], settings)
    people_ok = eligible_people(film, surveys)
    want_ok = wanted_genres(genres, surveys)
    if unseen and allowed and era_ok and people_ok and want_ok:
        return 0
    if unseen and allowed and people_ok and want_ok:
        return 1
    if unseen and allowed and want_ok:
        return 2
    if unseen and allowed:
        return 3
    if unseen:
        return 4
    return 5


def rank_movies(cur, ids, people, surveys, by_id, genre_map, primary, limit, relaxed):
    if not ids or limit <= 0:
        return []
    cur.execute(MOVIE_STATS_SQL, (list(ids),))
    ranked = []
    for mid, count, total in cur:
        stats = smooth_mean(float(total), count), math.log1p(count)
        film = by_id[mid]
        names = sorted(genre_map.get(mid, set()))

        reasons = []
        raw = []
        for person, s in zip(people, surveys, strict=True):
            raw.append(predicted_stars(film, names, stats, s))
            picked = sorted(s["top_genres"].intersection(names))
            if picked:
                reasons.append(person["name"] + " · " + ", ".join(picked))
            for p in named_people(s):
                if (p["kind"] == "director" and p["name"] == film["director"]) or (
                    p["kind"] == "actor" and p["name"] in film["actors"]
                ):
                    reasons.insert(0, f"{person['name']} picked {p['name']}")
        stars = [min(5.0, max(1.0, x)) for x in raw]
        avg, lowest, fit, penalty = group_score(stars)
        if penalty:
            reasons.insert(0, "Group adjustment for a prediction below 3")
        if relaxed:
            reasons.insert(0, "Outside the original filters")
        members = [
            dict(name=p["name"], stars=round(x, 1))
            for p, x in zip(people, stars, strict=True)
        ]
        item = (
            fit,
            sum(raw) / len(raw),
            count,
            -mid,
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
                relaxed=relaxed,
                explanation=" • ".join([f"{fit:.1f}★ group fit", *reasons[:3]]),
            ),
        )
        if len(ranked) < limit:
            heapq.heappush(ranked, item)
        else:
            heapq.heappushpop(ranked, item)
    ranked.sort(reverse=True)
    return [item[4] for item in ranked]


def director_options(pool, by_id, people, settings):
    """Count strict matches restored by clearing just one viewer's auto directors."""
    picks = {
        p["id"]: p["survey"]["people"] for p in people if p["survey"].get("people")
    }
    # A viewer's people picks are alternatives. Removing only some of them
    # cannot open up the list if an actor or manual pick would still remain.
    counts = {
        key: 0
        for key, names in picks.items()
        if all(p.get("autofilled") and p["kind"] == "director" for p in names)
    }
    if not counts:
        return {}
    # Tier 2 already satisfies seen, veto and genre rules. Check the original
    # period and count only films blocked by exactly one person's filter.
    for mid in pool:
        film = by_id[mid]
        if not year_allowed(film["year"], settings):
            continue
        blocked = (
            key for key, names in picks.items() if not film_matches_people(film, names)
        )
        first = next(blocked, None)
        if first in counts and next(blocked, None) is None:
            counts[first] += 1
    return counts


def recommend(cur, people, settings, limit=SHORTLIST_PAGE):
    if type(limit) is not int:
        limit = SHORTLIST_PAGE
    limit = max(1, min(limit, SHORTLIST_MAX))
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
    tiers = {tier: [] for tier in range(6)}
    for mid in by_id:
        tiers[display_tier(mid, by_id, genre_map, surveys, settings, seen)].append(mid)
    eligible = len(tiers[0])
    suggestions = []
    for tier in range(6):
        if len(suggestions) >= limit:
            break
        pool = tiers[tier]
        if not pool:
            continue
        suggestions.extend(
            rank_movies(
                cur,
                pool,
                people,
                surveys,
                by_id,
                genre_map,
                primary,
                limit - len(suggestions),
                relaxed=tier > 0,
            )
        )
    if not suggestions:
        return {
            "suggestions": [],
            "eligible": 0,
            "more": False,
            "empty_reason": empty_reason(by_id, genre_map, surveys, settings, seen),
        }
    # Describe only actual mismatches on the displayed films. No viewer
    # identities or individual survey answers are needed here.
    for movie in suggestions:
        if not movie["relaxed"]:
            continue
        mid = movie["movie_id"]
        genres = genre_map.get(mid, set())
        missed = []
        if vetoed_genres(genres, surveys):
            missed.append("vetoed genre")
        if mid in seen:
            missed.append("already seen")
        if not year_allowed(movie["year"], settings):
            missed.append("release period")
        if not wanted_genres(genres, surveys):
            missed.append("wanted genre")
        if not eligible_people(by_id[mid], surveys):
            missed.append("actor or director")
        movie["relaxed_filters"] = missed
    result = {
        "suggestions": suggestions,
        "eligible": eligible,
        "more": len(suggestions) < len(by_id) and limit < SHORTLIST_MAX,
    }
    if not eligible and "id" in people[0]:
        result["director_options"] = director_options(tiers[2], by_id, people, settings)
    return result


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
        limit = data.get("limit", SHORTLIST_PAGE)
        if type(limit) is not int or not 1 <= limit <= SHORTLIST_MAX:
            raise Problem(f"Ask for 1 to {SHORTLIST_MAX} films.")
        return jsonify(recommend(cur, people, people[0]["survey"], limit=limit))


register_rooms(app, transaction, payload, recommend, guest_id)


# Treat common separators as spaces without changing stored titles or
# interpreting literal SQL pattern characters as wildcards.
TITLE_SEPARATORS = "·•‐‑‒–—−:-"
TITLE_SPACES = str.maketrans(dict.fromkeys(TITLE_SEPARATORS, " "))
TITLE_PUNCTUATION = "’‘ʼ＇（）"
TITLE_ASCII = "''''()"
TITLE_TRANSLATION = str.maketrans(TITLE_PUNCTUATION, TITLE_ASCII)
LATIN_MARKS = "([A-Za-z])[\u0300-\u036f]+"


def movie_matches(cur, query, year=None):
    query = " ".join(query.translate(TITLE_SPACES).split())
    if not query:
        return []
    single = len(query) == 1
    if not single:
        query = re.sub(LATIN_MARKS, r"\1", unicodedata.normalize("NFD", query))
    # MovieLens stores "Matrix, The". Match the display order during typing,
    # and rank the full title ahead of popular sequels before applying LIMIT.
    literal = re.sub(r"([\\%_])", r"\\\1", query)
    alternate_prefixes = []
    exact = [literal]
    article = re.fullmatch(
        r"(the|an|a|les|le|la|los|las|el|il|der|die|das) (.+)", literal, re.IGNORECASE
    )
    if article:
        word, rest = article.groups()
        # Parentheses can be part of the title before the article, or an
        # alternate title after it. Also handle partially typed parentheses.
        exact.append(f"{rest}, {word}")
        alternate_prefixes = [f"{rest}%, {word}", f"{rest}%, {word} (%"]
        # Bound the number of patterns for pasted text with many parentheses.
        for match in islice(re.finditer(r" \(", rest), 5):
            i = match.start()
            stored = f"{rest[:i]}, {word}{rest[i:]}"
            exact.append(stored)
            alternate_prefixes.append(stored + "%")
    elif not single:
        exact.extend(f"{literal}, {word}" for word in ("The", "A", "An"))
    contains = exact if single else [f"%{literal}%", *alternate_prefixes]
    # Most titles contain ordinary spaces. Only normalize repeated whitespace
    # and runs containing a separator, tab or non-breaking space.
    spaces = f"[ ]*[\t\u00a0{TITLE_SEPARATORS}][ \t\u00a0{TITLE_SEPARATORS}]*|  +"
    cur.execute(
        """
        SELECT movie_id, title, year, genre, director, actors, tags,
               lookup ILIKE ANY (%s) AS exact_title
        FROM (
            SELECT movies.*, btrim(regexp_replace(
                CASE WHEN octet_length(title) = length(title) THEN title
                     WHEN %s THEN translate(title, %s, %s)
                     ELSE regexp_replace(normalize(translate(title, %s, %s), NFD),
                                         %s, %s, 'g') END,
                %s, ' ', 'g')) AS lookup
            FROM movies WHERE (%s IS NULL OR year = %s)
                         AND (NOT %s OR length(title) = 1)
        ) AS catalog
        WHERE lookup ILIKE ANY (%s)
        ORDER BY exact_title DESC, lookup ILIKE ANY (%s) DESC,
          COALESCE(external_count, 0) DESC,
          length(title), title, movie_id
        LIMIT 20
        """,
        (
            exact, single, TITLE_PUNCTUATION, TITLE_ASCII,
            TITLE_PUNCTUATION, TITLE_ASCII, LATIN_MARKS, r"\1",
            spaces, year, year, single, contains, [f"{literal}%", *alternate_prefixes],
        ),
    )
    return cur.fetchall()


@app.get("/api/movies")
def movies():
    query = " ".join(request.args.get("q", "").translate(TITLE_TRANSLATION).split())
    if not query:
        return jsonify({"movies": []})
    # Parentheses specify a year. A bare number can also belong to the
    # title, including titles with an alias such as Godzilla 2000.
    dated = re.fullmatch(r"(.+?)(?: *\( *(\d{4}) *\)| (\d{4}))", query)
    with transaction() as cur:
        if dated and dated[2]:
            rows = movie_matches(cur, dated[1], int(dated[2]))
        else:
            rows = movie_matches(cur, query)
            if dated and not any(
                row[-1] or title_key(query) in title_keys(row[1]) for row in rows
            ):
                rows = movie_matches(cur, dated[1], int(dated[3])) or rows
        found = []
        for movie_id, title, year, genre, director, actors, tags, exact_title in rows:
            # Keep the usual eight suggestions, plus exact namesakes such as
            # distinct releases of The Box that would otherwise be hidden.
            if len(found) >= 8 and not exact_title:
                break
            found.append(
                dict(
                    movie_id=movie_id,
                    title=title,
                    year=year,
                    genres=[
                        name.strip()
                        for name in (genre or "").split("|")
                        if name.strip()
                    ],
                    director=director or "",
                    actors=list(credit_names(actors)),
                    tags=list(credit_names(tags)),
                )
            )
    return jsonify({"movies": found})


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


@app.get("/api/tags")
def tags():
    query = request.args.get("q", "").strip()
    if len(query) < 2:
        return jsonify({"tags": []})
    pattern = "%" + re.sub(r"([\\%_])", r"\\\1", query) + "%"
    with transaction() as cur:
        cur.execute(
            """
            SELECT btrim(tag_name) AS name, COUNT(*) AS n
            FROM movies
            CROSS JOIN LATERAL unnest(string_to_array(tags, '|')) AS tag_name
            WHERE btrim(tag_name) ILIKE %s
            GROUP BY btrim(tag_name)
            HAVING btrim(tag_name) <> ''
            ORDER BY n DESC, name
            LIMIT 8
            """,
            (pattern,),
        )
        found = [row[0] for row in cur.fetchall()]
    return jsonify({"tags": found})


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

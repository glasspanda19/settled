#!/usr/bin/env python3
"""Replace the sample rows in Railway Postgres with movielens_enriched.csv.

Keeps occupations and age_groups. Adds the HetRec columns on movies
if they are missing, then reloads users, movies, and ratings.

The CSV repeats director, cast, and location text on every rating row. Those
values are stored once per movie here, because copying the wide file filled
the database disk. The load runs in one transaction, so a failure leaves the
old rows in place.
"""

from __future__ import annotations

import csv
import io
import re
import sys
from pathlib import Path

import psycopg2

ROOT = Path(__file__).resolve().parent
DEFAULT_CSV = (
    ROOT.parent / "settled_v1_model-main" / "model_v2" / "movielens_enriched.csv"
)
TITLE_YEAR = re.compile(r"\s*\(\d{4}\)\s*$")

MOVIE_COLUMN_TYPES = (
    ("imdb_id", "TEXT"),
    ("director", "TEXT"),
    ("actors", "TEXT"),
    ("country", "TEXT"),
    ("locations", "TEXT"),
    ("tags", "TEXT"),
    ("rt_all_critics_rating", "NUMERIC"),
    ("rt_all_critics_score", "INTEGER"),
    ("rt_audience_rating", "NUMERIC"),
    ("rt_audience_score", "INTEGER"),
)


def load_database_url() -> str:
    env_path = ROOT / ".env"
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.strip() == "DATABASE_URL":
            return value.strip().strip("'\"")
    raise SystemExit("DATABASE_URL not found in .env")


def blank_text(value: str):
    if value in ("", r"\N"):
        return None
    return value


def blank_number(value: str, as_int: bool = False):
    if value in ("", "0", "0.0", r"\N"):
        return None
    number = float(value)
    return int(number) if as_int else number


def copy_field(value) -> str:
    if value is None:
        return r"\N"
    text = str(value).replace("\\", "\\\\").replace("\t", " ")
    return text.replace("\n", " ").replace("\r", " ")


def copy_rows(cursor, table: str, columns: list[str], rows) -> None:
    buffer = io.StringIO()
    for row in rows:
        buffer.write("\t".join(copy_field(value) for value in row))
        buffer.write("\n")
    buffer.seek(0)
    column_list = ", ".join(columns)
    cursor.copy_expert(
        f"COPY {table} ({column_list}) FROM STDIN",
        buffer,
    )


def read_csv(path: Path):
    users = {}
    movies = {}
    genres = {}
    ratings = []
    with path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            user_id = int(row["UserID"])
            movie_id = int(row["MovieID"])
            users[user_id] = (
                user_id,
                row["Gender"],
                int(row["Age"]),
                int(row["Occupation"]),
                row["Zip-code"],
            )
            if movie_id not in movies:
                names = list(dict.fromkeys(
                    name for name in row["Genres"].split("|") if name
                ))
                genres[movie_id] = names
                movies[movie_id] = (
                    movie_id,
                    TITLE_YEAR.sub("", row["Title"]),
                    int(row["Release_Year"]),
                    "|".join(names),
                    blank_text(row["IMDbID"]),
                    blank_text(row["Director"]),
                    blank_text(row["Actors"]),
                    blank_text(row["Country"]),
                    blank_text(row["Locations"]),
                    blank_text(row["Tags"]),
                    blank_number(row["RTAllCriticsRating"]),
                    blank_number(row["RTAllCriticsScore"], as_int=True),
                    blank_number(row["RTAudienceRating"]),
                    blank_number(row["RTAudienceScore"], as_int=True),
                )
            ratings.append(
                (
                    user_id,
                    movie_id,
                    int(float(row["Rating"])),
                    int(row["Timestamp"]),
                )
            )
    return users, movies, genres, ratings


def main() -> None:
    csv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CSV
    if not csv_path.is_file():
        raise SystemExit(f"CSV not found: {csv_path}")

    print("reading csv...", flush=True)
    users, movies, genres, ratings = read_csv(csv_path)
    print(
        f"parsed users={len(users)} movies={len(movies)} ratings={len(ratings)}",
        flush=True,
    )

    conn = psycopg2.connect(load_database_url())
    try:
        conn.autocommit = False
        with conn.cursor() as cur:
            cur.execute("SET statement_timeout = 0")
            known = {
                "Action",
                "Adventure",
                "Animation",
                "Children's",
                "Comedy",
                "Crime",
                "Documentary",
                "Drama",
                "Fantasy",
                "Film-Noir",
                "Horror",
                "Musical",
                "Mystery",
                "Romance",
                "Sci-Fi",
                "Thriller",
                "War",
                "Western",
            }
            unknown = sorted(
                {name for names in genres.values() for name in names} - known
            )
            if unknown:
                raise SystemExit(f"unrecognized genres: {unknown}")

            for column, col_type in MOVIE_COLUMN_TYPES:
                cur.execute(
                    f"ALTER TABLE movies ADD COLUMN IF NOT EXISTS {column} {col_type}"
                )
            cur.execute("ALTER TABLE movies ADD COLUMN IF NOT EXISTS genre TEXT")

            cur.execute("TRUNCATE ratings, movies, users")
            copy_rows(
                cur,
                "users",
                ["user_id", "gender", "age_id", "occupation_id", "zip_code"],
                users.values(),
            )
            copy_rows(
                cur,
                "movies",
                [
                    "movie_id",
                    "title",
                    "year",
                    "genre",
                    "imdb_id",
                    "director",
                    "actors",
                    "country",
                    "locations",
                    "tags",
                    "rt_all_critics_rating",
                    "rt_all_critics_score",
                    "rt_audience_rating",
                    "rt_audience_score",
                ],
                movies.values(),
            )
            print("copying ratings...", flush=True)
            copy_rows(
                cur,
                "ratings",
                ["user_id", "movie_id", "rating", "rated_at"],
                ratings,
            )

            cur.execute(
                """
                SELECT COUNT(*) FROM movies
                WHERE genre IS NULL OR btrim(genre) = ''
                """
            )
            (movies_without_genres,) = cur.fetchone()
            if movies_without_genres:
                raise SystemExit(
                    f"{movies_without_genres} movies have no matching genre"
                )

            print(f"{'table':<16} {'rows':>8}")
            print("-" * 26)
            for table in ("users", "movies", "ratings"):
                cur.execute(f"SELECT COUNT(*) FROM {table}")
                (count,) = cur.fetchone()
                print(f"{table:<16} {count:>8}")

            cur.execute(
                """
                SELECT movie_id, title, year, director
                FROM movies
                WHERE movie_id IN (1, 1193, 3175)
                ORDER BY movie_id
                """
            )
            for row in cur.fetchall():
                print(f"check {row[0]}: {row[1]} ({row[2]}) dir={row[3]}")
        conn.commit()
        print("committed")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()

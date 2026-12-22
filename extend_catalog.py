"""Compile MovieLens 32M offline. Append only new movies to a local PostgreSQL database."""

import argparse
import csv
import io
import json
import re
from collections import defaultdict
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile

import psycopg2
from psycopg2.extras import execute_values

from apply_schema import load_database_url

HEADER = ["movie_id", "title", "year", "genres", "imdb", "tmdb", "n", "total"]
KNOWN_GENRES = {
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


def rows(z, name):
    with z.open("ml-32m/" + name + ".csv") as raw:
        yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))


def compile_catalog(archive, output, minimum):
    # Twice the rating is an integer, including half-stars.
    counts = defaultdict(int)
    sums = defaultdict(int)
    with ZipFile(archive) as z:
        links = {r["movieId"]: r for r in rows(z, "links")}
        chosen = {}
        for r in rows(z, "movies"):
            mid = r["movieId"]
            year = re.search(r"\((\d{4})\)\s*$", r["title"])
            if not year or int(year[1]) <= 2000 or not links[mid]["tmdbId"]:
                continue
            genres = r["genres"].split("|")
            genres = [
                "Children's" if g == "Children" else g
                for g in genres
                if g != "(no genres listed)" and g != "IMAX"
            ]
            if genres:
                chosen[mid] = [
                    mid,
                    r["title"][: year.start()].strip(),
                    year[1],
                    "|".join(genres),
                    links[mid]["imdbId"],
                    links[mid]["tmdbId"],
                ]
        with z.open("ml-32m/ratings.csv") as ratings:
            if next(ratings).strip() != b"userId,movieId,rating,timestamp":
                raise ValueError("Unexpected ratings header")
            keys = {k.encode() for k in chosen}
            for line in ratings:
                _, mid, rating, _ = line.split(b",")
                if mid in keys:
                    counts[mid] += 1
                    sums[mid] += int(float(rating) * 2)
    with output.open("w", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(HEADER)
        for mid, record in chosen.items():
            key = mid.encode()
            if counts[key] >= minimum:
                writer.writerow(record + [counts[key], sums[key] / 2])
    print("Compiled", sum(n >= minimum for n in counts.values()), "rows")


def enrich(folder, tmdb):
    """Read local TMDB detail responses with credits. No token is required by the app."""
    path = folder / f"{tmdb}.json" if folder else None
    if not path or not path.is_file():
        return (None,) * 4
    data = json.loads(path.read_text())
    if int(data["id"]) != tmdb:
        raise ValueError(f"Incorrect metadata in {path.name}")
    credit = data.get("credits", {})
    director = next(
        (p["name"] for p in credit.get("crew", []) if p.get("job") == "Director"), None
    )
    actors = "|".join(p["name"] for p in credit.get("cast", [])[:5]) or None
    country = next((p["name"] for p in data.get("production_countries", [])), None)
    country = {"United States of America": "USA", "United Kingdom": "UK"}.get(
        country, country
    )
    return director, actors, country, data.get("original_language")


def credits(row, folder, tmdb):
    director, actors, country, language = enrich(folder, tmdb)
    return (
        director or row.get("director") or None,
        actors or row.get("actors") or None,
        country or row.get("country") or None,
        language,
    )


def load(cur, path, folder):
    cur.execute("""SELECT movie_id,imdb_id,tmdb_id,external_count,
                       director,actors,country,original_language FROM movies""")
    existing = cur.fetchall()
    ids = {i for i, *_ in existing}
    imdb = {str(i).removeprefix("tt").lstrip("0") for _, i, *_ in existing if i}
    tmdbs = {t for _, _, t, *_ in existing if t}
    added = {(i, t): old for i, _, t, n, *old in existing if n > 0}
    movies, details = [], []
    with path.open(encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            mid, t = int(row["movie_id"]), int(row["tmdb"])
            im = row["imdb"].lstrip("0")

            if (mid, t) in added:
                # Avoid creating a new PostgreSQL row version on identical imports.
                old = added[mid, t]
                new = credits(row, folder, t)
                if any(
                    value is not None and value != prior
                    for value, prior in zip(new, old, strict=True)
                ):
                    details.append((*new, mid))
                continue
            if mid in ids or (im and im in imdb) or t in tmdbs:
                continue
            recognized = [
                name for name in row["genres"].split("|") if name in KNOWN_GENRES
            ]
            if not recognized:
                continue
            ids.add(mid)
            imdb.add(im)
            tmdbs.add(t)
            movies.append(
                (
                    mid,
                    row["title"],
                    int(row["year"]),
                    "|".join(recognized),
                    row["imdb"],
                    t,
                    int(row["n"]),
                    row["total"],
                    *credits(row, folder, t),
                )
            )
    execute_values(
        cur,
        """INSERT INTO movies(movie_id,title,year,genre,imdb_id,tmdb_id,external_count,
        external_sum,director,actors,country,original_language) VALUES %s""",
        movies,
    )
    if details:
        cur.executemany(
            """UPDATE movies SET director=COALESCE(%s,director),actors=COALESCE(%s,actors),
            country=COALESCE(%s,country),original_language=COALESCE(%s,original_language)
            WHERE movie_id=%s AND external_count>0""",
            details,
        )
    cur.execute(
        "SELECT count(*),max(year),pg_database_size(current_database()) FROM movies"
    )
    print(
        "New titles:",
        len(movies),
        "Metadata updates:",
        len(details),
        "Total, latest year, DB bytes:",
        cur.fetchone(),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("csv", type=Path, help="Compact CSV file to write or read")
    cli.add_argument("--compile", type=Path, metavar="ML_32M_ZIP")
    cli.add_argument("--min-ratings", type=int, default=100)
    cli.add_argument(
        "--metadata", type=Path, help="Local directory with TMDB ID.json files"
    )
    cli.add_argument("--load-local", action="store_true")
    args = cli.parse_args()
    if args.min_ratings < 1:
        cli.error("Use a positive threshold")
    if args.compile:
        if args.csv.resolve() == args.compile.resolve():
            cli.error("Use a separate CSV output path")
        compile_catalog(args.compile, args.csv, args.min_ratings)
    if args.load_local:
        dsn = load_database_url()
        dest = psycopg2.extensions.parse_dsn(dsn)
        if (
            dest.get("host") not in ("localhost", "127.0.0.1", "::1")
            or dest.get("hostaddr")
            or dest.get("service")
        ):
            cli.error("Use a local database for this preview")
        with closing(psycopg2.connect(dsn)) as db, db, db.cursor() as cur:
            load(cur, args.csv, args.metadata)
    elif not args.compile:
        cli.error("Select --compile or --load-local")

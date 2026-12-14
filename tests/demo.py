"""Start a local review copy. All changes disappear when the server exits."""

import argparse
import io
from pathlib import Path
from zipfile import ZipFile

from psycopg2.extras import execute_values

from app import app
from catalog_credits import hetrec_movies, imdb_key
from extend_catalog import load, rows as csv_rows
from tests.local_pg import temporary_database


def _load_classics(cur, archives):
    """Load a fresh schema and join movie credits via the MovieLens IMDb crosswalk."""
    source = archives / "hetrec2011-movielens-2k-v2.zip"
    meta = (
        {imdb_key(v["imdb"]): v for v in hetrec_movies(source).values() if v["imdb"]}
        if source.exists()
        else {}
    )
    links = {}
    if (archives / "ml-32m.zip").exists():
        with ZipFile(archives / "ml-32m.zip") as modern:
            links = {
                r["movieId"]: r["imdbId"]
                for r in csv_rows(modern, "links")
                if r["imdbId"]
            }
    elif meta:
        print("Skipping credits, add ml-32m.zip for its IMDb crosswalk.")
    cur.execute("SELECT name,genre_id FROM genres")
    genres = dict(cur.fetchall())
    films, relations = [], []
    with ZipFile(archives / "ml-1m.zip") as z:

        def rows(filename):
            for line in (
                z.read("ml-1m/" + filename + ".dat").decode("latin1").splitlines()
            ):
                yield line.split("::")

        for mid, title, types in rows("movies"):
            extra = meta.get(imdb_key(links[mid]), {}) if mid in links else {}
            title = title.strip()
            films.append(
                (
                    mid,
                    title[:-6].strip(),
                    int(title[-5:-1]),
                    links.get(mid),
                    extra.get("director"),
                    extra.get("actors"),
                    extra.get("country"),
                )
            )
            relations.extend((mid, genres[t]) for t in types.split("|"))
        execute_values(
            cur,
            """INSERT INTO movies(movie_id,title,year,imdb_id,director,actors,country)
            VALUES %s""",
            films,
        )
        execute_values(cur, "INSERT INTO movie_genres VALUES %s", relations)
        execute_values(
            cur,
            """INSERT INTO users(user_id,gender,age_id,occupation_id,zip_code)
                 VALUES %s""",
            list(rows("users")),
        )
        cur.copy_expert(
            "COPY ratings FROM STDIN",
            io.BytesIO(z.read("ml-1m/ratings.dat").replace(b"::", b"\t")),
        )
    cur.execute("ANALYZE")


def stats(cur):
    cur.execute("""SELECT pg_database_size(current_database()), (SELECT count(*) FROM ratings),
        count(*),max(year), count(*) FILTER(WHERE external_count>0 AND actors IS NOT NULL),
        count(*) FILTER(WHERE external_count>0 AND director IS NOT NULL),
        count(*) FILTER(WHERE external_count>0 AND country IS NOT NULL) FROM movies""")
    print(
        "DB bytes, ratings, titles, max year, new cast / directors / countries",
        cur.fetchone(),
        flush=True,
    )


def prepare(conn, archives=None, catalog=None, metadata=None):
    with conn, conn.cursor() as cur:
        if archives:
            _load_classics(cur, archives)
        stats(cur)
        if catalog:
            load(cur, catalog, metadata)
            cur.execute("ANALYZE")
            stats(cur)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--archives",
        type=Path,
        help="Directory containing ml-1m.zip and optional HetRec zip",
    )
    parser.add_argument("--catalog", type=Path, help="Compiled CSV for newer films")
    parser.add_argument(
        "--metadata", type=Path, help="Optional TMDB response directory"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5050)
    args = parser.parse_args()
    with temporary_database(sample=args.archives is None) as conn:
        prepare(conn, args.archives, args.catalog, args.metadata)
        app.run(host=args.host, port=args.port, debug=False, use_reloader=False)

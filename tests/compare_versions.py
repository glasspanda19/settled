"""Replay deterministic surveys against two independent source trees on localhost."""

import argparse
import hashlib
import json
import multiprocessing
import os
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SEED = 20261220
ERAS = ("any", "older", "1990s", "2000s", "2010s", "2020s")
GENRES = (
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
)
ANCHORS = (1, 260, 318, 296, 2571, 593, 1197, 480)
STYLES = ("easy", "balanced", "tough")


def scenarios():
    rng = random.Random(SEED)
    cases = []
    for size in range(1, 5):
        for era in ERAS:
            for index in range(25):
                viewers = []
                for _ in range(size):
                    picks = rng.sample(GENRES, rng.randint(1, 3))
                    excluded = rng.sample(
                        [g for g in GENRES if g not in picks], rng.randrange(2)
                    )
                    rated = rng.sample(ANCHORS, 2)
                    viewers.append(
                        {
                            "top_genres": picks,
                            "veto_genres": excluded,
                            "critic": rng.choice(STYLES),
                            "anchors": [
                                {
                                    "movie_id": mid,
                                    "rating": rng.choice(("loved", "liked", "meh")),
                                }
                                for mid in rated
                            ],
                        }
                    )
                cases.append(
                    {
                        **viewers[0],
                        "group": viewers[1:],
                        "eras": [] if era == "any" else [era],
                        "english_only": index % 5 == 0,
                    }
                )
    return cases


def controls():
    # Balanced, high-availability workload. Both versions should always return ten.
    for genre in (
        "Action",
        "Adventure",
        "Comedy",
        "Crime",
        "Drama",
        "Horror",
        "Romance",
        "Thriller",
    ):
        for size in range(1, 5):
            viewer = {"top_genres": [genre], "critic": "balanced"}
            yield {**viewer, "group": [viewer] * (size - 1)}


def init_worker(root, dsn):
    global client
    if urlsplit(dsn).hostname != "127.0.0.1":
        raise RuntimeError("Local test database required")
    os.environ["DATABASE_URL"] = dsn
    os.environ["PGOPTIONS"] = (
        "-c default_transaction_read_only=on -c max_parallel_workers_per_gather=0"
    )
    sys.path.insert(0, str(root))
    import app
    from model import rating_model

    for module in (app, rating_model):
        if not Path(module.__file__).resolve().is_relative_to(root):
            raise RuntimeError(f"Wrong source tree for {module.__name__}")
    client = app.app.test_client(use_cookies=False)


def request(job):
    index, survey = job
    start = time.perf_counter_ns()
    response = client.post("/api/suggestions", json=survey)
    elapsed = time.perf_counter_ns() - start
    if response.status_code != 200:
        raise RuntimeError(
            (index, response.status_code, response.get_data(as_text=True)[:200])
        )
    data = response.get_json()
    return {
        "id": index,
        "ns": elapsed,
        "eligible": data.get("eligible"),
        "ids": [x["movie_id"] for x in data["suggestions"]],
        "response_sha256": hashlib.sha256(canonical(data).encode()).hexdigest(),
    }


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def snapshot(conn, output, label):
    with conn, conn.cursor() as cur:
        cur.execute("""SELECT m.movie_id, m.year, m.country, array_agg(g.name ORDER BY g.name)
                       FROM movies m JOIN movie_genres mg USING(movie_id)
                       JOIN genres g USING(genre_id) GROUP BY m.movie_id ORDER BY m.movie_id""")
        rows = cur.fetchall()
        cur.execute("""SELECT count(*), min(year), max(year),
                       (SELECT count(*) FROM ratings), pg_database_size(current_database())
                       FROM movies""")
        stats = cur.fetchone()
        if stats[0] != len(rows) or stats[3] != 1000209:
            raise RuntimeError(stats)
        print(label, "films, range, ratings, bytes", stats, flush=True)
        (output / f"{label}.json").write_text(canonical(rows), encoding="utf-8")


def replay(args, arm, cases):
    root = args.baseline if arm == "A" else ROOT
    jobs = list(enumerate(cases))
    if args.reverse:
        jobs.reverse()
    with (
        workers(root, args.jobs) as pool,
        (args.output / f"{arm}.jsonl").open("w") as out,
    ):
        start = time.monotonic()
        for count, result in enumerate(pool.map(request, jobs), 1):
            print(canonical(result), file=out, flush=True)
            if count in (1, 10) or count % 50 == 0:
                print(
                    arm,
                    count,
                    "elapsed",
                    round(time.monotonic() - start, 2),
                    flush=True,
                )


def workers(root, jobs):
    return ProcessPoolExecutor(
        max_workers=jobs,
        mp_context=multiprocessing.get_context("spawn"),
        initializer=init_worker,
        initargs=(root, os.environ["DATABASE_URL"]),
    )


def measure(args, sources):
    jobs = list(enumerate(controls()))
    if args.reverse:
        jobs.reverse()
    from contextlib import ExitStack

    with ExitStack() as stack:
        pools = {
            arm: stack.enter_context(workers(source, 1))
            for arm, source in sources.items()
        }
        for pool in pools.values():
            for job in jobs[:3]:
                pool.submit(request, job).result()
        with (args.output / ("time-" + "".join(sources) + ".jsonl")).open("w") as out:
            for i, job in enumerate(jobs):
                order = list(pools)
                if (job[0] // 4 + job[0] % 4 + int(args.reverse)) % 2:
                    order.reverse()
                for arm in order:
                    row = pools[arm].submit(request, job).result()
                    if len(row["ids"]) != 10:
                        raise RuntimeError(row)
                    print(canonical(dict(arm=arm, **row)), file=out, flush=True)
                if (i + 1) % 8 == 0:
                    print("timed", list(pools), i + 1, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("data", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, default=5)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument(
        "--timing", action="store_true", help="Run serial controls only"
    )
    args = parser.parse_args()
    args.baseline = args.baseline.resolve()
    if not (args.baseline / "app.py").is_file() or args.baseline == ROOT:
        parser.error("Pass a separate main checkout")
    args.output.mkdir(parents=True, exist_ok=False)
    cases = scenarios()
    (args.output / "cases.json").write_text(canonical(cases), encoding="utf-8")
    os.environ["PYTHONHASHSEED"] = "0"
    sys.path.insert(0, str(ROOT))
    from tests.demo import prepare
    from tests.local_pg import temporary_database

    with temporary_database(sample=False) as conn:
        print("PostgreSQL", conn.server_version, "Python", sys.version, flush=True)
        prepare(conn, args.data)
        snapshot(conn, args.output, "base")
        if args.timing:
            measure(args, {"A": args.baseline, "B": ROOT})
        else:
            for arm in "BA" if args.reverse else "AB":
                replay(args, arm, cases)
        prepare(conn, catalog=args.data / "with-credits.csv")
        snapshot(conn, args.output, "extended")
        if args.timing:
            measure(args, {"C": ROOT})
        else:
            replay(args, "C", cases)


if __name__ == "__main__":
    main()

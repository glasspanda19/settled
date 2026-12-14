"""Attach optional local credits to a compiled catalog using IMDb IDs."""

import argparse
import csv
import gzip
from collections import defaultdict
from pathlib import Path
from zipfile import ZipFile


def hetrec_movies(archive):
    with ZipFile(archive) as z:

        def table(name):
            rows = z.read(name + ".dat").decode("cp1252").splitlines()
            return (line.split("\t") for line in rows[1:])

        directors = {mid: name for mid, _, name in table("movie_directors")}
        countries = dict(table("movie_countries"))
        cast = defaultdict(list)
        for mid, _, name, rank in table("movie_actors"):
            cast[mid].append((int(rank), name))
        return {
            mid: dict(
                imdb=imdb,
                director=directors.get(mid),
                country=countries.get(mid),
                actors="|".join(n for _, n in sorted(cast[mid])[:5]) or None,
            )
            for mid, _, imdb, *_ in table("movies")
        }


def imdb_key(imdb):
    return ("tt" + imdb.removeprefix("tt").zfill(7)).encode("ascii")


def imdb_people(folder, targets):
    """Stream two large TSVs. Retain only principals for the selected movies."""
    roles = defaultdict(list)
    with gzip.open(folder / "title.principals.tsv.gz", "rb") as source:
        if next(source).split()[:4] != [b"tconst", b"ordering", b"nconst", b"category"]:
            raise ValueError("Unexpected principals header")
        for line in source:
            key = line.partition(b"\t")[0]
            if key not in targets:
                continue
            _, order, pid, job, _ = line.split(b"\t", 4)
            if job in {b"actor", b"actress", b"director"}:
                roles[key].append((int(order), pid, job))
    wanted = {p for credits in roles.values() for _, p, _ in credits}
    names = {}
    with gzip.open(folder / "name.basics.tsv.gz", "rb") as source:
        if next(source).split()[:2] != [b"nconst", b"primaryName"]:
            raise ValueError("Unexpected names header")
        for line in source:
            pid, _, tail = line.partition(b"\t")
            if pid in wanted:
                name = tail.partition(b"\t")[0]
                if name != b"\\N":
                    names[pid] = name.decode("utf-8")
    result = {}
    for key, credits in roles.items():
        ordered = sorted(credits)
        director = next(
            (names[p] for _, p, j in ordered if p in names and j == b"director"), None
        )
        cast = list(
            dict.fromkeys(
                names[p] for _, p, j in ordered if p in names and j != b"director"
            )
        )
        result[key] = dict(director=director, actors="|".join(cast[:5]) or None)
    return result


def attach(source, output, hetrec=None, imdb_dir=None):
    with source.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        header = list(
            dict.fromkeys([*reader.fieldnames, "director", "actors", "country"])
        )
        rows = list(reader)
    legacy = (
        {imdb_key(m["imdb"]): m for m in hetrec_movies(hetrec).values() if m["imdb"]}
        if hetrec
        else {}
    )
    new = (
        imdb_people(imdb_dir, {imdb_key(r["imdb"]) for r in rows if r["imdb"]})
        if imdb_dir
        else {}
    )
    for row in rows:
        if row["imdb"]:
            key = imdb_key(row["imdb"])
            for field in ("director", "actors", "country"):
                row[field] = (
                    row.get(field)
                    or legacy.get(key, {}).get(field)
                    or new.get(key, {}).get(field)
                )
    with output.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, header)
        writer.writeheader()
        writer.writerows(rows)
    print(
        "Titles",
        len(rows),
        {
            col: sum(bool(r.get(col)) for r in rows)
            for col in ["director", "actors", "country"]
        },
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("input", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--imdb-dir", type=Path)
    cli.add_argument("--hetrec", type=Path)
    args = cli.parse_args()
    if (
        not (args.imdb_dir or args.hetrec)
        or args.input.resolve() == args.output.resolve()
    ):
        cli.error("Choose a credit source and a separate output file")
    attach(args.input, args.output, args.hetrec, args.imdb_dir)

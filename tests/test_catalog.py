"""Tiny synthetic inputs exercise the offline import without a network dependency."""

import csv
import gzip
import json
from zipfile import ZipFile

import pytest

from catalog_credits import attach
from extend_catalog import compile_catalog, enrich, load
from tests.local_pg import temporary_database


@pytest.fixture
def compiled(tmp_path):
    src = tmp_path / "sample.zip"
    out = tmp_path / "catalog.csv"
    with ZipFile(src, "w") as z:
        z.writestr(
            "ml-32m/movies.csv",
            "movieId,title,genres\n1,Old (2000),Comedy\n2,New (2001),Children|IMAX\n3,Rare (2020),Action\n"
            "4,No ID (2010),Crime\n5,No genre (2015),(no genres listed)\n6,Shared ID (2012),Comedy\n",
        )
        z.writestr(
            "ml-32m/links.csv",
            "movieId,imdbId,tmdbId\n1,111,11\n2,222,22\n3,333,33\n4,444,\n5,555,55\n6,666,22\n",
        )
        z.writestr(
            "ml-32m/ratings.csv",
            "userId,movieId,rating,timestamp\n1,1,3.0,0\n2,1,4.0,0\n1,2,3.5,0\n2,2,5.0,0\n"
            "1,3,1.0,0\n1,4,3.0,0\n2,4,4.5,0\n1,5,4.0,0\n2,5,4.0,0\n1,6,3.5,0\n2,6,4.0,0\n",
        )
    compile_catalog(src, out, 2)
    return out


def test_aggregate(compiled):
    with compiled.open() as f:
        rows = list(csv.DictReader(f))
    assert [r["movie_id"] for r in rows] == ["2", "6"]
    assert rows[0]["n"] == "2" and rows[0]["total"] == "8.5"
    assert rows[0]["genres"] == "Children's"


def test_credits(tmp_path, compiled):
    with gzip.open(tmp_path / "title.principals.tsv.gz", "wt") as f:
        f.write(
            "tconst\tordering\tnconst\tcategory\tjob\n"
            "tt0000222\t2\tnm2\tactor\t-\ntt0000222\t1\tnm1\tactress\t-\n"
            "tt0000222\t3\tnm3\tdirector\t-\ntt0000001\t1\tnm1\tactor\t-\n"
        )
    with gzip.open(tmp_path / "name.basics.tsv.gz", "wt") as f:
        f.write("nconst\tprimaryName\tyear\nnm1\tA\t1990\nnm2\tB\t1989\nnm3\tC\t1988\n")
    out = tmp_path / "attached.csv"
    attach(compiled, out, imdb_dir=tmp_path)
    with out.open() as f:
        first, second = csv.DictReader(f)
    assert first["director"] == "C" and first["actors"] == "A|B"
    assert not second["actors"]


def test_repeat_load_and_metadata(tmp_path, compiled):
    with temporary_database() as conn, conn, conn.cursor() as cur:
        load(cur, compiled, None)
        load(cur, compiled, None)
        (tmp_path / "22.json").write_text(
            json.dumps(
                dict(
                    id=22,
                    original_language="en",
                    credits=dict(
                        crew=[dict(job="Director", name="Sample")],
                        cast=[dict(name="Cast")],
                    ),
                    production_countries=[dict(name="United Kingdom")],
                )
            )
        )
        load(cur, compiled, tmp_path)
        cur.execute("SELECT ctid FROM movies WHERE movie_id=2")
        original = cur.fetchone()
        load(cur, compiled, tmp_path)
        cur.execute("SELECT ctid FROM movies WHERE movie_id=2")
        assert cur.fetchone() == original
        cur.execute("SELECT count(*), (SELECT count(*) FROM ratings) FROM movies")
        assert cur.fetchone() == (11, 10)
        cur.execute(
            "SELECT external_count,external_sum,country,original_language,actors,director FROM movies WHERE movie_id=2"
        )
        assert cur.fetchone() == (2, 8.5, "UK", "en", "Cast", "Sample")
        cur.execute("SELECT max(external_count) FROM movies WHERE movie_id<>2")
        assert cur.fetchone() == (0,)


def test_wrong_metadata_id(tmp_path):
    (tmp_path / "22.json").write_text('{"id":23}')
    with pytest.raises(ValueError):
        enrich(tmp_path, 22)

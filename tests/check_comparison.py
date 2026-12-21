"""Audit benchmark outputs without importing either application or its filter code."""

import argparse
import csv
import hashlib
import json
import sqlite3
import statistics
from collections import Counter
from pathlib import Path

COUNTRIES = {"Australia", "Canada", "Ireland", "New Zealand", "UK", "USA"}
YEARS = {
    "any": (1870, 2100),
    "older": (1870, 1989),
    "1990s": (1990, 1999),
    "2000s": (2000, 2009),
    "2010s": (2010, 2019),
    "2020s": (2020, 2029),
}


def check(ok, *context):
    if not ok:
        raise ValueError(context)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def paired(path, repeat, arm):
    def rows(folder):
        records = [
            json.loads(line)
            for line in (folder / f"{arm}.jsonl").read_text().splitlines()
        ]
        result = {record["id"]: record for record in records}
        check(len(records) == 600 and set(result) == set(range(600)), arm, folder)
        for record in records:
            record.pop("ns")
        return result

    a, b = rows(path), rows(repeat)
    check(a == b, "replay mismatch", arm, [i for i in a if a[i] != b[i]][:10])
    print(arm, "600 response pairs identical")
    return a


def make_sql(catalog):
    db = sqlite3.connect(":memory:")
    bits = {
        name: 1 << i
        for i, name in enumerate(sorted({g for _, _, _, gs in catalog for g in gs}))
    }

    def mask(names):
        return sum(bits[name] for name in set(names))

    db.execute(
        "CREATE TABLE films (id INTEGER PRIMARY KEY, yr INT, ok INT, genres INT)"
    )
    db.executemany(
        "INSERT INTO films VALUES (?,?,?,?)",
        ((i, y, int(c in COUNTRIES), mask(gs)) for i, y, c, gs in catalog),
    )

    def eligible(lo, hi, english, banned, seen, wants):
        # Use an independent SQL bit mask for the full candidate pool.
        sql = (
            """SELECT id FROM films WHERE yr BETWEEN ? AND ?
            AND ok >= ? AND (genres & ?) = 0 AND id NOT IN ("""
            + ",".join("?" for _ in seen)
            + ")"
        )
        sql += " AND (genres & ?) != 0" * len(wants)
        args = (lo, hi, int(english), mask(banned), *seen, *(mask(w) for w in wants))
        return {r[0] for r in db.execute(sql, args)}

    return eligible


def audit(cases, catalog, results, arm):
    films = {i: (y, c, set(gs)) for i, y, c, gs in catalog}
    check(len(films) == len(catalog), "duplicate movie")
    eligible = make_sql(catalog)
    for i, q in enumerate(cases):
        row = results[i]
        picks = row["ids"]
        people = [q, *q["group"]]
        wants = [set(p["top_genres"]) for p in people]
        veto = set().union(*(p["veto_genres"] for p in people))
        seen = {
            a["movie_id"]
            for p in people
            for a in p["anchors"]
            if a["rating"] != "unseen"
        }
        era = q["eras"][0] if q["eras"] else "any"
        lo, hi = YEARS[era]
        english = q["english_only"]
        base = eligible(lo, hi, english, veto, seen, [])
        strict = eligible(lo, hi, english, veto, seen, wants)
        blocked_by_country = (
            english and not strict and bool(eligible(lo, hi, False, veto, seen, wants))
        )
        target = base if arm == "A" else strict
        check(
            len(picks) == len(set(picks)) == min(10, len(target)),
            arm,
            i,
            "shortlist length",
        )
        check(set(picks) <= target, arm, i, "ineligible result")
        if arm != "A":
            check(row["eligible"] == len(strict), arm, i, "pool size")
        hits = []
        individual = 0
        for mid in picks:
            year, country, genres = films[mid]
            check(
                lo <= year <= hi and not veto.intersection(genres) and mid not in seen,
                arm,
                i,
                mid,
            )
            check(not english or country in COUNTRIES, arm, i, mid)
            satisfied = sum(bool(genres.intersection(w)) for w in wants)
            individual += satisfied
            hits.append(int(satisfied == len(wants)))
        check(
            {m for m, h in zip(picks, hits) if h} == strict.intersection(picks),
            arm,
            i,
            "set vs SQL",
        )
        yield {
            "arm": arm,
            "case": i,
            "viewers": len(people),
            "era": era,
            "country_filter": int(english),
            "has_veto": int(bool(veto)),
            "contradiction": int(any(w <= veto for w in wants)),
            "country_alone_blocks": int(blocked_by_country),
            "pool_without_wants": len(base),
            "pool_with_wants": len(strict),
            "returned": len(picks),
            "all_viewers_match": sum(hits),
            "top1_match": hits[0] if hits else 0,
            "any_match": int(any(hits)),
            "viewer_hits": individual,
            "viewer_slots": len(picks) * len(people),
            "digest": row["response_sha256"],
        }


def summarize(rows, results, catalog_n, segment):
    def total(k):
        return sum(row[k] for row in rows)

    unique = {mid for r in rows for mid in results[r["case"]]["ids"]}
    return {
        "arm": rows[0]["arm"],
        "segment": segment,
        "cases": len(rows),
        "empty": sum(r["returned"] == 0 for r in rows),
        "full_ten": sum(r["returned"] == 10 for r in rows),
        "possible": sum(r["pool_with_wants"] > 0 for r in rows),
        "country_alone_blocks": total("country_alone_blocks"),
        "contradictions": total("contradiction"),
        "top1_pass": total("top1_match"),
        "any_pass": total("any_match"),
        "all_pass_cards": total("all_viewers_match"),
        "cards": total("returned"),
        "viewer_hits": total("viewer_hits"),
        "viewer_slots": total("viewer_slots"),
        "year_checks": sum(r["returned"] for r in rows if r["era"] != "any"),
        "veto_checks": sum(r["returned"] for r in rows if r["has_veto"]),
        "country_checks": sum(r["returned"] for r in rows if r["country_filter"]),
        "unique_titles": len(unique),
        "catalog": catalog_n,
    }


def csv_file(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def timing(paths):
    by_key = {}
    rows = []
    for run, folder in enumerate(paths, 1):
        for file in ("time-AB.jsonl", "time-C.jsonl"):
            for line in (folder / file).read_text().splitlines():
                item = json.loads(line)
                arm, i = item["arm"], item["id"]
                key = (arm, i)
                check(len(set(item["ids"])) == 10 and item["ns"] > 0, folder, key)
                check(
                    by_key.setdefault(key, item["response_sha256"])
                    == item["response_sha256"],
                    key,
                )
                rows.append(
                    {
                        "run": run,
                        "arm": arm,
                        "control": i,
                        "viewers": i % 4 + 1,
                        "ns": item["ns"],
                    }
                )
    check(
        Counter((r["run"], r["arm"], r["control"]) for r in rows)
        == Counter((r, a, i) for r in (1, 2) for a in "ABC" for i in range(32)),
        "timing pairs",
    )
    for arm in "ABC":
        for run in (1, 2, None):
            t = [
                r["ns"] / 1e6
                for r in rows
                if r["arm"] == arm and run in (None, r["run"])
            ]
            print(
                arm,
                run,
                "n, mean, median, p95 (ms)",
                len(t),
                *(
                    round(x, 2)
                    for x in (
                        statistics.mean(t),
                        statistics.median(t),
                        statistics.quantiles(t, n=100, method="inclusive")[94],
                    )
                ),
            )
    return rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("first", type=Path)
    p.add_argument("second", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--serial", type=Path, nargs=2)
    args = p.parse_args()
    for name in ("cases", "base", "extended"):
        first = (args.first / f"{name}.json").read_bytes()
        for folder in (args.second, *(args.serial or [])):
            check(first == (folder / f"{name}.json").read_bytes(), name, folder)
        print(name, hashlib.sha256(first).hexdigest())
    cases, base, extended = [
        read(args.first / f"{n}.json") for n in ("cases", "base", "extended")
    ]
    check(len(base) == 3883 and len(extended) == 9958, "catalog sizes")
    expanded = {x[0]: x for x in extended}
    check(all(expanded[x[0]] == x for x in base), "catalog mutation")
    check(
        len(cases) == len({json.dumps(q, sort_keys=True) for q in cases}) == 600,
        "distinct inputs",
    )
    distribution = Counter(
        (len(q["group"]) + 1, (q["eras"] or ["any"])[0], q["english_only"])
        for q in cases
    )
    for size in range(1, 5):
        for era in YEARS:
            check(
                distribution[size, era, True] == 5
                and distribution[size, era, False] == 20,
                size,
                era,
            )
    details, tables = [], []
    for arm in "ABC":
        data = paired(args.first, args.second, arm)
        catalog = extended if arm == "C" else base
        rows = list(audit(cases, catalog, data, arm))
        details.extend(rows)
        cuts = {
            "all": rows,
            "groups": [r for r in rows if r["viewers"] > 1],
            "base_periods": [r for r in rows if r["era"] not in ("2010s", "2020s")],
            "base_groups": [
                r
                for r in rows
                if r["era"] not in ("2010s", "2020s") and r["viewers"] > 1
            ],
            "base_has_match": [
                r for r in rows if details[r["case"]]["pool_with_wants"] > 0
            ],
            "expanded_selectable": [
                r for r in rows if not (r["era"] == "2020s" and r["country_filter"])
            ],
            "2010_plus_no_country": [
                r
                for r in rows
                if r["era"] in ("2010s", "2020s") and not r["country_filter"]
            ],
            "2010_plus": [r for r in rows if r["era"] in ("2010s", "2020s")],
        }
        for field, values in [
            ("era", YEARS),
            ("viewers", range(1, 5)),
            ("country_filter", (0, 1)),
        ]:
            for v in values:
                cuts[f"{field}={v}"] = [r for r in rows if r[field] == v]
        tables.extend(
            summarize(subset, data, len(catalog), label)
            for label, subset in cuts.items()
        )
    for a, b, c in zip(details[:600], details[600:1200], details[1200:], strict=True):
        for key in ("pool_without_wants", "pool_with_wants"):
            check(a[key] == b[key] <= c[key], key, a["case"])
        check(
            a["any_match"] <= b["any_match"] <= c["any_match"],
            "paired coverage",
            a["case"],
        )
    controls = timing(args.serial) if args.serial else []
    args.output.mkdir(parents=True, exist_ok=False)
    csv_file(args.output / "cases.csv", details)
    csv_file(args.output / "summary.csv", tables)
    if controls:
        csv_file(args.output / "timing.csv", controls)
    for r in tables:
        if r["segment"] == "all":
            print(r)


if __name__ == "__main__":
    main()

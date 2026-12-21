# Settled recommendation benchmark

Local evaluation • 20 December 2026 • 600 synthetic surveys • 1,500 simulated viewer entries

**On the same 3,883 films, the number of surveys with at least one qualifying film in the first ten rose from 115 to 267.** On 9,958 films, the proposed version found a qualifying title for 442 surveys. In 158 cases the full catalog could not meet every rule. The main review question is how to help those groups adjust their answers.

A qualifying film must match at least one wanted genre **per viewer**, survive every veto, fit the selected release period and country rule, and have no prior rating in anyone’s survey. A survey succeeds when at least one film in the returned list qualifies. Empty lists count as failures. Genre choices are preferences in the original version and requirements in the proposed version. This benchmark measures adherence to the proposed product rule. It cannot establish rating prediction accuracy or viewer satisfaction.

## Comparisons

| Arm | Code | Local catalog | Purpose |
| --- | --- | --- | --- |
| A | [main at ddf0669](https://github.com/glasspanda19/settled/tree/ddf0669ac60e84d204f36b532d22be30ee43a7eb) | 3,883 films, 1919–2000 | Baseline |
| B | [proposed at 10b4259](https://github.com/glasspanda19/settled/tree/10b4259fdbd5c2d5771921c0408e951ee3766bab) | Same 3,883 films | Change application logic with the data held fixed |
| C | Same proposed code | 9,958 films, 1919–2023 | Add 6,075 films with the code held fixed |

The 3,883-film fixture comes from MovieLens 1M with a subset of HetRec credits linked via MovieLens 32M. Both versions use the same migrated local schema. Each database contains 1,000,209 individual ratings. The extension stores counts and sums for new titles. Films released in 2001 or later need at least 100 ratings, a TMDB identifier and a recognized genre. Four of 6,079 compiled rows were skipped after identifier checks. The local database occupied about 120 MB with the extension. Hosted data, logs, backups and disk use were outside this test.

### 400 surveys with period choices available in the original catalog

The four choices were unrestricted, through 1989, the 1990s and the 2000s. The base catalog covers only 2000 in the last bin. A and B use identical inputs and titles. A to B measures the complete code change, including ranking and filtering. B to C isolates the catalog change.

| Outcome out of 400 | A | B | C |
| --- | ---: | ---: | ---: |
| At least one qualifying title in the list | 115 (28.75%) | 267 (66.75%) | 313 (78.25%) |
| First title qualifies | 51 | 267 | 313 |
| Nonempty list, no qualifying title | 285 | 0 | 0 |
| Empty list | 0 | 133 | 87 |
| A qualifying film exists anywhere in the catalog | 267 | 267 | 313 |

Of the 267 cases where a qualifying title existed on the base catalog, A found one in 115 lists (43.1%). B found one in every such case. The 133 additional empty lists in B had no feasible title. C resolved 46 of those cases. Across the 300 multi-viewer cases in this subset, the corresponding success counts were 34, 169 and 213.

### All 600 surveys including unsupported period requests

| Metric | A | B | C |
| --- | ---: | ---: | ---: |
| At least one qualifying film | 115/600 (19.2%) | 267/600 (44.5%) | 442/600 (73.7%) |
| First film qualifies, counting empty lists as failures | 51/600 | 267/600 | 442/600 |
| Empty list | 200/600 (33.3%) | 333/600 (55.5%) | 158/600 (26.3%) |
| Full ten-film list | 400 | 182 | 326 |
| Returned films matching all viewers | 379/4,000 | 2,092/2,092 | 3,641/3,641 |
| Viewer–film pairs matching that viewer’s wanted genres | 2,294/10,000 | 3,822/3,822 | 7,440/7,440 |
| Distinct titles returned / available | 151/3,883 | 612/3,883 | 1,265/9,958 |
| Violations of year, veto, rated-anchor or country rules | 0 | 0 | 0 |

Each returned film counts once per list in the film metric. Viewer–film pairs give larger groups more weight. Neither metric includes empty lists. The app already enforced year and veto rules on main. The drill-down below uses all cases in each row, including empty lists.

| Viewers | Surveys | A with a match | B with a match | C with a match | C empty |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 | 150 | 81 | 98 | 144 | 6 |
| 2 | 150 | 25 | 87 | 128 | 22 |
| 3 | 150 | 5 | 60 | 105 | 45 |
| 4 | 150 | 4 | 22 | 65 | 85 |

**Catalog effect.** C gained 175 successful surveys over B. Of these, 129 were for the 2010s or 2020s, 36 for the 2000s and 10 for unrestricted years. The base catalog has no post-2000 films. Requests for unavailable periods are deliberate API stress cases. The updated UI hides unavailable periods.

**Limitations.** The country filter is a proxy for language. Among 2,795 titles from the 2010s, just one has a country value in this fixture. All 438 titles from the 2020s lack one. The API test includes 20 combinations of the 2020s and the country filter which the updated UI disables. Excluding only these gives C 442/580 (76.2%). Across all 600, removing only the country rule would recover 27 cases in C. Another 29 contain a viewer whose entire wanted list was vetoed. The remaining 102 fail other combinations of conditions. No filters were relaxed when scoring results.

### Response time on a separate workload

| Local request time | A | B | C |
| --- | ---: | ---: | ---: |
| Mean | 341.81 ms | 173.79 ms | 233.44 ms |
| Median | 346.05 ms | 172.33 ms | 223.35 ms |
| 95th percentile | 399.81 ms | 197.58 ms | 281.22 ms |

Each arm has 64 serial measurements over two passes, with three warmups per arm per pass excluded. Each pass crosses eight common genres with four group sizes. All viewers request the same genre, use balanced rating style and leave other filters empty. Every timed request returned ten films. A and B alternate first position. C runs after the catalog load. The second pass reverses case order and A/B priority. The timer surrounds Flask’s local test-client POST to `/api/suggestions` including database work. It excludes network transit, page rendering and room polling. Percentiles use inclusive linear interpolation. Real traffic and hosted latency may differ.

## Reproduce locally

Use a full clone with the review branch checked out, the [development dependencies and catalog archives](../README.md#optional-larger-catalog), Python 3.12 and a non-root account. Keep the three source ZIPs outside the repo in `../data`. The scripts use a disposable PostgreSQL instance on loopback. The worker connections are read-only with parallel query workers disabled. Nothing connects to Railway. The original app and proposed app run in separate Python processes.

```bash
git worktree add --detach ../settled-baseline ddf0669ac60e84d204f36b532d22be30ee43a7eb
python -m pip install -r requirements-dev.txt
python extend_catalog.py ../data/modern.csv --compile ../data/ml-32m.zip
python catalog_credits.py ../data/modern.csv ../data/with-credits.csv --hetrec ../data/hetrec2011-movielens-2k-v2.zip
python tests/compare_versions.py ../settled-baseline ../data ../run1 --jobs 6
python tests/compare_versions.py ../settled-baseline ../data ../run2 --jobs 4 --reverse
python tests/compare_versions.py ../settled-baseline ../data ../run3 --jobs 5
python tests/compare_versions.py ../settled-baseline ../data ../serial1 --timing
python tests/compare_versions.py ../settled-baseline ../data ../serial2 --timing --reverse
python tests/check_comparison.py ../run1 ../run2 ../results --serial ../serial1 ../serial2
python tests/check_comparison.py ../run3 ../run2 ../repeat --serial ../serial1 ../serial2
diff -qr ../results ../repeat
```

Use fresh output directories. The [runner](../tests/compare_versions.py) fixes seed 20261220. It generates 25 surveys per group-size and period combination, with five country-filter requests in each cell. Each viewer chooses one to three of the 18 genres uniformly by count, zero or one non-overlapping veto, one of three rating styles, and rates two of the eight shared anchor films. Separate viewers can conflict. Requests are anonymous and carry no persistent profile, favorite person or CSV history. The synthetic mix deliberately stresses difficult groups. It does not estimate the frequency of these situations among actual users.

The [checker](../tests/check_comparison.py) compares full canonical JSON response hashes across replays and computes candidate sets independently in SQLite, using genre bit masks and catalog metadata. It verifies membership, unique titles, expected list length, and every available eligible count. It cross-checks returned titles using Python sets. Output files are `cases.csv` (1,800 case-by-arm rows with digests), `summary.csv` (subgroups) and `timing.csv` (192 measured requests). The test environment used Python 3.12.16, Flask 3.1.3, psycopg2 2.9.13 and PostgreSQL 16.2.

### Verification

Three complete replays produced 5,400 successful survey responses. For each of the 1,800 survey and version pairs, all three response hashes matched. The case and summary files also matched byte for byte. Across 600 inputs per arm, the independent query confirmed the expected number of returned films, including every empty result. The serial measurements used separate requests.

An additional local check read the source archives independently. It checked the release year, genre set and production country of all 9,958 films and recomputed 6,075 rating counts and sums from 32,000,204 raw MovieLens 32M lines. The new titles account for 12,090,261 ratings. All counts and sums agreed. One blank country value was stored as SQL NULL. Both representations convey missing data.

### Reference checksums

The following SHA-256 digests cover the source files and deterministic outputs. Timings vary across runs.

```text
a6898adb50b9ca05aa231689da44c217cb524e7ebd39d264c56e2832f2c54e20  ml-1m.zip
e4a68655d7386b8f95f2f2424b2ff975dfdd15ffd59e0d864a14dca43e99d6ee  ml-32m.zip
6f03917faa2a2914a4f100a130f4fd40412785b0629950ef72e605406c91f52e  hetrec2011-movielens-2k-v2.zip
0f27b2629f5b3400772a3a4b2615618f5970940cf49cc5e1304fd1e07eb6b9e7  cases.json
784cdd6bd74ffa292ef56cfd3456624b9bc7822943f783b7d6c8ce107de7b5eb  cases.csv
59be170282c5e4664ef016a43e69a6552182f3a8497815cdaeb837cb26364d73  summary.csv
```

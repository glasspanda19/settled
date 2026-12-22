# Settled

Host a movie night and share a room link or QR code. The host sets the release period. Each viewer can choose films, genres, vetoes, actors, directors and tags. Settled ranks exact matches first and fills remaining slots with labeled near matches. Votes determine which title leads. See [the ranking guide](docs/model.md) for scoring and filter rules.

## Review locally in a temporary database

Use Python 3.12 and Node 22.12+ on a regular user account. Run these commands from the repository root.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
npm --prefix frontend ci
npm --prefix frontend run build
python -m tests.demo
```

Visit [localhost:5050](http://127.0.0.1:5050/). This first run has ten sample films. The demo starts an isolated local PostgreSQL cluster and ignores any database URL in the environment. Ctrl+C stops the demo and discards its data. For an existing local PostgreSQL installation, set `PGBIN` to the folder containing `initdb` and `pg_ctl` to use it instead of the pgserver binaries.

1. Enter a name, select **Create room**, and copy the link. Join in a different browser profile or a private window. Tabs in the same profile share a participant.
2. Have both people choose Comedy. Submit both surveys. Choose **Find movies** on the host.
3. Upvote the second film on both screens. Check the total and lock it on the host. Refresh the guest view. Save a rating, unlock, or reopen the survey.
4. Select **Reopen survey** to clear the votes. Replace Comedy with a Horror Want for one viewer and a Horror Veto for the other. Resubmit and choose **Find movies**. Expect zero exact matches and ten near matches. Check the filter notes on each film. A vetoed film can appear if there are too few alternatives.

With a larger catalog, **Load more results** adds up to ten new films at a time, up to 100. Existing films and votes stay on the ballot, even after someone saves a rating and the host unlocks voting. Reopening the survey starts a new round.

Try a title with its release year, such as `The Lion King (1994)`. One-character searches match exact titles only. Changing liked films preserves manual choices, including deliberately cleared Want genres and tags. Tags affect scoring when the viewer has liked films or ratings.

For two phones on a trusted Wi-Fi network, use `python -m tests.demo --host 0.0.0.0`. Open the computer's LAN address on port 5050 **before** creating the room so the QR code points to a reachable address. Keep this development server off the public internet.

## Optional larger catalog

Keep the original files outside the repository in a directory such as `../data`. Use the official downloads and check the source terms before sharing data.

- [MovieLens 1M](https://grouplens.org/datasets/movielens/1m/) as `ml-1m.zip`
- [MovieLens 32M](https://grouplens.org/datasets/movielens/32m/) as `ml-32m.zip`
- [HetRec 2011](https://grouplens.org/datasets/hetrec-2011/) as `hetrec2011-movielens-2k-v2.zip`

```bash
python extend_catalog.py ../data/modern.csv --compile ../data/ml-32m.zip
python catalog_credits.py ../data/modern.csv ../data/with-credits.csv --hetrec ../data/hetrec2011-movielens-2k-v2.zip
python -m tests.demo --archives ../data --catalog ../data/with-credits.csv
```

The compiler streams ratings once. It keeps only a count and a sum per additional film, including half-stars. Defaults include releases since 2001 with at least 100 ratings, a recognized genre and a TMDB ID. Increase `--min-ratings` to reduce size. Without any credits file, use `--catalog ../data/modern.csv`. The importer skips collisions on MovieLens, IMDb or TMDB identifiers. A repeated import with identical credits leaves existing rows untouched. Old titles and ratings remain intact. The demo uses the MovieLens links table to join HetRec by IMDb ID. Direct numeric joins across these sources can attach credits to the wrong film.

**Optional personal testing only.** The credits command also accepts `--imdb-dir PATH` containing the official [IMDb non-commercial datasets](https://developer.imdb.com/non-commercial-datasets/) `title.principals.tsv.gz` and `name.basics.tsv.gz`. Keep this output on your own machine. Exclude it from public deployments and shared databases. See [IMDb terms](https://help.imdb.com/article/imdb/general-information/can-i-use-imdb-data-in-my-software/G5JTRESSHJBBHTGX). Information courtesy of IMDb (https://www.imdb.com). Used with permission.

Alternatively, pass `--metadata PATH` to the demo or local loader for permitted local TMDB detail responses named by numeric ID with a .json extension and nested credits. Missing metadata remains unknown. No provider tokens or source datasets are included.

MovieLens citation: F. Maxwell Harper and Joseph A. Konstan (2015), [The MovieLens Datasets: History and Context](https://doi.org/10.1145/2827872). Consult the [MovieLens license and citation](https://files.grouplens.org/datasets/movielens/ml-32m-README.html) and the HetRec archive readme.

## Tests

```bash
npm --prefix frontend test
python -m playwright install chromium
python -m pytest -q tests
```

Run the frontend build before the browser test. To repeat the walkthrough in another browser engine, install it with Playwright and set `TEST_BROWSER=firefox` or `TEST_BROWSER=webkit` when running pytest. Set `CHROMIUM_PATH` for an installed Chromium executable. The browser test covers independent sessions, phone widths, title search, manual preferences, near matches, voting, ratings, unlocking and loading more results. The API and catalog tests use disposable PostgreSQL instances.

## Persistent local development

Use a dedicated **local** database. The app reads `DATABASE_URL` from the environment or a local .env file. Choose the setup command for your database.

- On an empty database, `python apply_schema.py` creates the sample schema and applies the upgrade.
- On an existing Settled database, back it up, then run `psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -1 -f upgrade.sql`. This adds room storage, browser IDs and movie aggregates. Browser profiles can leave demographics empty. Positive user IDs still require the original fields.
- To append movies locally, run `python extend_catalog.py ../data/with-credits.csv --load-local`. The original `load_enriched.py` replaces tables and is unsuitable for incremental catalog updates.

Run `python app.py` for the built app on port 5000. For live frontend edits, run `npm --prefix frontend run dev` separately. Set `PORT` and `API_PROXY_TARGET` together if changing the API port.

## Before deployment

The Dockerfile builds React and serves it with Flask and Gunicorn. The app needs the upgraded schema. No migration or catalog import runs on startup. Review data permissions, check database and volume usage including WAL and backups, and test migrations against a copy before any hosted change. Set `SECURE_COOKIES=1` behind an HTTPS proxy. See [recommendation rules and local checks](docs/prd-movie-suggestions.md).

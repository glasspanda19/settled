# Settled ranking model

You are working on Settled’s movie-night ranker. Use this file as the source of truth for how recommendations are built. Serving lives in `app.py`. Frozen training constants live in `model/rating_model.py`. Survey validation lives in `rooms.py`. Liked-film autofill lives in `frontend/src/Taste.jsx`.

Follow the pipeline in order. Strict filters run first. Scoring then fills the shortlist from later relaxation tiers when the strict set is short.

## Goal

Rank films the group can actually watch tonight.

- Empty taste ranks by movie rating.
- Filled taste uses only the fields that viewer supplied.
- Want genres, vetoes, people, era, and already-seen films are the original hard constraints.
- Strict matches rank first. If fewer than the requested count survive, later tiers fill the list and those titles are marked relaxed.
- Tags steer ranking. They do not hide other films.

## Inputs

Each viewer survey may contain:

| Field | Role |
| --- | --- |
| `liked` | Films the viewer searched and marked as liked. Treated as 4.0-star ratings. |
| `top_genres` | Want genres. Hard filter on the strict tier. Up to 3. |
| `veto_genres` | Veto genres. Hard filter for the whole group on the strict tier. Up to 3. |
| `people` | Named actors or directors. Hard filter on the strict tier. Up to 20. |
| `tags` | Named tags. Seed ranking only. Up to 20. |
| `history` | Legacy imported Letterboxd or IMDb ratings, if a survey still has them. The survey UI no longer collects imports. |
| `anchors` | Legacy familiar-film answers, if an old survey still has them. |
| Saved profile ratings | Returning viewer ratings stored for that browser. |
| Host `year_min` / `year_max` | Shared release-period filter. Full span means any era. |

Taste inputs are Want genres, named people, tags, liked films, imports, anchors, and saved ratings. Era and vetoes are filters on the strict tier.

A returning viewer with saved ratings is not blank, even if the form looks empty.

## Pipeline

1. Read every submitted survey.
2. Resolve imports, liked films, anchors, and saved ratings onto catalog movies.
3. Build taste seeds and smoothed affinities for each viewer.
4. Assign every catalog film to a display tier, from strict matches down to already-seen films.
5. Score films inside each tier.
6. Combine those scores into a group fit.
7. Keep strict matches first, then fill from later tiers until the requested count. The first page is 10. Rooms can load 10 more at a time, up to 100. Voting later reorders the current shortlist; it does not rebuild ranking unless the group loads more.

## Strict filters

A film is a strict match only when it passes all of these.

### Already seen

Exclude a film if any viewer has rated it through liked films, imports, anchors, or saved profile ratings.

### Era

Use the host’s `year_min` and `year_max`. Named eras:

| Era | Years |
| --- | --- |
| Silent Era | Before 1927 |
| Golden Age | 1927–1959 |
| New Hollywood | 1960–1979 |
| 80s | 1980–1989 |
| 90s | 1990–1999 |
| 2000s | 2000–2009 |
| 2010s | 2010–2019 |
| Modern | 2020–present |

A full slider span means any era.

### Genres

- OR within one viewer’s Want list: the film must match at least one wanted genre.
- AND across viewers: every viewer with Want genres must match.
- A blank Want list adds no genre constraint.
- Any viewer’s veto removes the film for the whole group.

### People

- OR within one viewer’s people list: the film must credit at least one of that viewer’s named actors or directors.
- AND across viewers: every viewer who named people must match at least one of their own picks.
- A blank people list adds no people constraint.

### Tags

Selected tags do not filter the shortlist. They only seed tag affinities.

Examples:

| Surveys | Strict matches |
| --- | --- |
| Maya: Nolan | Nolan films |
| Maya: Nolan, Alex: blank | Nolan films |
| Maya: Nolan, Alex: Comedy | Nolan comedies |
| Maya: Nolan, Alex: Spielberg | none, unless a film credits both |
| Maya: Nolan, Alex vetoes Drama | Nolan films that are not dramas |
| Maya: pixar | any film; pixar only affects ranking |

## Display tiers

`eligible` is the number of strict matches. If that count is below the requested shortlist size, fill from later tiers in this order:

| Tier | What is relaxed |
| --- | --- |
| 0 | Nothing. Unseen, not vetoed, in era, people match, Want genres match. |
| 1 | Era |
| 2 | Era and people |
| 3 | Era, people, and Want genres |
| 4 | Era, people, Want genres, and vetoes |
| 5 | Already-seen films as well |

Each later-tier film is marked `relaxed: true`. The display lists the actual unmet conditions in `relaxed_filters` without naming the viewers who set them. Strict matches stay ahead of relaxed films. Ranking inside a tier still uses group fit.

## Taste seeds

After surveys are read, build each viewer’s affinities from the signals they actually supplied.

Seed rules:

- Each Want genre is seeded at 4.5.
- Each liked film is treated as a 4.0 rating.
- Imported ratings keep their own stars. IMDb “Your Rating” is divided by two before import.
- Legacy anchors map loved → 5.0, liked → 4.0, meh → 2.0.
- Saved profile ratings fill in only when that movie was not already rated in the current survey.
- Each named favorite actor or director is seeded 5 times at 5.0.
- Each selected tag is seeded 5 times at 5.0.

From every rated movie, seed:

- director
- up to 5 actors and 5 tags for explicit current answers; all actors and tags for saved-only ratings
- every genre on the film
- the film’s decade

Smooth each seed with:

```
smooth_mean = (rating_sum + 5 * 3.554674) / (rating_count + 5)
```

`3.554674` is `GLOBAL_PRIOR` from the V2 training split.

## Movie rating

For each candidate, compute a smoothed movie mean from app ratings plus the catalog’s external count and sum:

```
movie_mean = smooth_mean(total_stars, rating_count)
```

This is the default ranking signal when a viewer supplied no taste.

## Per-viewer score

### Blank taste

If the viewer has no Want genres, no named people, no tags, no resolved ratings, and no saved ratings:

```
score = movie_mean
```

Skip every taste term.

### Filled taste

Build a weighted average from only the active signals. Always include movie rating as the tie-break, using `COEF_MOVIE = 0.745067`.

Include a term only when that viewer supplied the matching input:

| Signal | When it is active | Weight |
| --- | --- | --- |
| Movie rating | always, as tie-break | `0.745067` |
| Saved-rating user mean | viewer has saved profile ratings | `abs(-0.336828)` |
| Genre affinity | Want genres, or ratings that seeded genres | `0.755415` |
| Director affinity | named directors, or ratings that seeded directors | `0.382744` |
| Actor affinity | named actors, or ratings that seeded actors | `0.475224` |
| Decade affinity | ratings that seeded decades, and this film’s decade is known | `0.386325` |
| Tag affinity | ratings that seeded tags, and this film has a known tag | `0.602552` |

```
score = sum(weight * value) / sum(weight)
```

Leave unused taste fields out of the score. Do not fill them with `GLOBAL_PRIOR`.

Selected tags seed tag affinities. Serving currently mixes the tag term only when the viewer also has resolved or saved ratings. A tags-only survey is not blank, but it still ranks by the remaining active terms.

Director and actor values use extra emphasis:

```
emphasize(value) = 3.554674 + 2.0 * (value - 3.554674)
```

If the film credits a named favorite, use that favorite’s affinity instead of averaging the whole cast or crew.

Clip displayed stars to 1–5. Rank with the unclipped values as the later tie-break.

## Group ranking

After every viewer has a score for a film in the current tier:

1. Average the clipped per-viewer stars.
2. If the group has more than one viewer and anyone’s clipped score is below 3, subtract `(3 - lowest)` from the average, with a floor of 1.
3. Rank by group fit, then average unclipped score, then rating count, then smaller movie id.
4. Take as many films as still needed from that tier, then continue to the next tier.

A blank viewer contributes that film’s movie rating. A blank survey must not pull strict matches away from another viewer’s original filters. Relaxed fill happens only after every strict match is already on the list.

## Shortlist size

- Default page size is 10.
- `/api/suggestions` may request 1 to 100 films.
- A room starts at 10. **Load more results** requests a longer ranked list and appends the first 10 films that are new to the ballot, up to 100 or until the catalog is exhausted. Existing cards and votes stay intact even if ratings change. The exact-match count reflects the start of voting. Reopening the survey clears the ballot.
- `more` is true while the current list is shorter than the catalog and shorter than 100.

## Empty shortlist

If the catalog itself yields no film, return `eligible = 0` and one reason, in this order:

1. One viewer’s Want genres were all vetoed.
2. Named people match no film.
3. Named people match films, but none fit the period, or every match was already rated.
4. Named people and Want genres leave nothing.
5. Every remaining match was already rated.
6. Genre and people would match if the era were wider.
7. Otherwise ask the group to widen the period or change a genre choice.

A non-empty catalog normally fills the shortlist through relaxation, even when `eligible` is 0.

## Liked-film autofill

The survey starts with an optional “Films you liked” search. This is a UI helper. It writes ordinary survey fields that the ranker already understands. Movie search returns each film’s director, actors, and tags so the helper can fill those fields.

From the selected films, suggest:

- up to 3 Want genres, ranked by frequency, then first appearance
- unique directors, up to 20
- when two or more films are selected, actors that appear on at least two of those films
- when two or more films are selected, tags that appear on at least two of those films
- for the host only, the era span covering those films’ years

Keep automatic suggestions in sync with liked films. Preserve manually selected people and respect explicit edits to Want genres, tags and the host’s release period, including empty selections and **Any era**. These edit flags only control survey autofill.

Liked films are also stored on the survey, seeded as 4.0 ratings, and excluded from the strict shortlist.

## Frozen V2 constants

`model/rating_model.py` still stores the ridge equation fit on MovieLens 32M:

```
yhat = intercept
     + coef_user * user_mean
     + coef_movie * movie_mean
     + coef_all_genres * user_all_genres
     + coef_director * user_director
     + coef_actors * user_actors
     + coef_decade * user_decade
     + coef_tags * user_tags
     + coef_log_movie_count * log_movie_count
```

Serving currently uses those coefficients as mix weights. It does not run the full ridge equation, and it does not add the intercept. Do not retrain or rewrite those constants unless asked.

## Do

- Treat filled Want genres, people, and era as the original requirements.
- Rank strict matches first, then fill from later tiers.
- Mark every relaxed title.
- Ignore empty taste fields.
- Rank a fully blank survey by movie rating, then rating count, then movie id.
- Keep tags as ranking seeds.
- Keep liked-film autofill editable.
- Keep group ranking inside each display tier.

## Do not

- Do not put a relaxed film ahead of a remaining strict match.
- Do not treat tags as a hard filter.
- Do not fill unused taste fields with the global prior.
- Do not let a blank viewer override another viewer’s original hard filters on the strict tier.
- Do not change vote order after the shortlist exists unless the group loads more or asked otherwise.

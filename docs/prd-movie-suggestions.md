# Recommendations and shared movie nights

## Eligibility

The host chooses any combination of available periods. The UI displays the first and last release years in each populated period. A selected country filter admits USA, UK, Canada, Australia, Ireland and New Zealand. Country of production is a proxy for language. Unknown countries are excluded when this filter is on.

For each participant with wanted genres, at least one must match. All participants must pass this rule. Anyone's veto or prior rating excludes a movie. If nothing remains, show a message and allow edits. Never silently relax a filter.

## Ordering and scores

1. Use the frozen V2 ridge coefficients and training prior. Use available rating counts, sums and the survey seeds to compute smoothed affinities. Movie statistics for newer titles combine their external summary with app ratings.
2. Add the viewer's rating-style offset once, then clip the result to one through five stars. Easy and tough use +0.20 and −0.20. These are interface heuristics. The underlying model has not been retrained.
3. Average the individual predictions. For groups only, if the lowest prediction is below 3, subtract the gap to 3 with a floor of 1. Rank by unrounded fit, then average unclipped value, then smaller movie ID.
4. Keep up to ten. If an eligible actor or director favorite is missing from the entire list, replace the last entry with the highest-ranked eligible favorite across the group. The displayed prediction stays unchanged.
5. Order by net votes. Ties preserve the original shortlist order. Only the host can lock the current leader. Voting stays closed until the host unlocks or reopens.

IMDb imports divide Your Rating by two. Letterboxd ratings retain half stars. The year must match. When both sources have an IMDb identifier, use the Const column to match localized titles. Otherwise use the title and year. Skip ambiguous matches, conflicting identifiers and rows with the wrong number of columns. Keep the last duplicate and give explicit survey ratings priority.

The import preview shows match counts. The original CSV is never stored. A room accepts up to 2,000 matched ratings per participant. An oversized room import keeps the previous selection. One-device mode accepts up to 20,000 rows per import, subject to the 4 MB JSON request limit.

## State and privacy

- One device uses POST /api/suggestions. Only the first viewer has the browser's saved rating history. Use separate devices for independent persistent profiles.
- POST /api/rooms creates a room with up to 12 members. GET and POST /api/rooms/&lt;code&gt; read and change it. Room membership uses a random browser cookie. Anyone with the invitation can request to join during surveys. Avoid sharing the link publicly.
- The host sets shared filters. Everyone submits before generation. Editing clears readiness. Reopening clears the shortlist and ballots, keeps the answers for editing and asks everyone to confirm again.
- Guests opening a link while the room is full or voting has started see a waiting message. The join form appears automatically when the survey is open and space is available.
- If a guest leaves during the survey, other viewers keep their submission status. Leaving during voting reopens the survey so the group can recalculate its picks. After a lock, departures preserve the winning film, original predictions and vote totals. The host can reopen the survey for the remaining group. A departing guest's private survey and ballot leave the room with them.
- Polling checks for changes about every 2.2 seconds. Database row locks serialize writes. A round number rejects stale actions. The shared view shows names, readiness, individual predictions, relevant match reasons and totals. A member receives only their own raw answers and votes.
- Rooms expire after 24 hours. Closing deletes the row immediately. The next creation purges expired rows. A periodic purge can be added before large-scale use.
- Saving a rating creates or updates a browser profile with a 90-day cookie. The winner panel reads only that browser's rating from GET /api/rate/&lt;movie_id&gt;. A failed read offers a retry before editing. Forgetting disconnects the profile. Ratings remain in the aggregate. Losing the host cookie loses control of that room.

## Local review evidence

The disposable database used MovieLens 1M with a subset of HetRec fields, followed by the compact MovieLens 32M extension. One personal test also included optional IMDb credits. These are local measurements. The hosted database and its volume were untouched.

| Check | Result |
| --- | --- |
| Base data | 3,883 films, 1,000,209 ratings |
| Additional titles | 6,075 after skipping 4 identifier collisions |
| Expanded catalog | 9,958 films, 1,000,209 rating rows, every year from 2001 through 2023 represented |
| Additional credits with optional personal data | 6,005 directors, 5,821 casts and 2,115 countries, counted by film |
| Local database size | 118,247,907 to 120,664,547 bytes after analysis |
| Horror for one person, Comedy for another | 151 eligible titles, each returned title matched both |
| 2020s Comedy with Action and Horror vetoes | 98 eligible titles |
| Browser check | Two separate Chromium contexts, including widths from 320 to 768 pixels for the guest |

These tests establish filter behavior and room functionality. They do not estimate user satisfaction or out-of-sample accuracy. Test actual mobile browsers and review hosted storage, data permissions and metadata coverage before release.

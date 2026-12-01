# Movie suggestions

## Problem

The page can score one movie the person already has in mind. It cannot show other movies that same person is likely to enjoy, or how strong those suggestions are compared with each other. One recommend-or-skip line is not a list, and it is not a rating they can compare.

## User

A person who already uses the movie check and knows a numeric user ID. They want five movies for that user, with a score on each one, without looking up movie IDs first.

## Acceptance criteria

- The existing User ID and Movie ID fields and the Predict button are still on the page. Predict still shows the single-movie result and does not change the suggestion list.
- There is one User ID field, shared by both actions, and a separate Suggest button.
- After Suggest, the screen shows five movies for that user.
- The five movies are ordered from highest score to lowest. If two scores match, the movie with the smaller movie ID comes first.
- Each row shows the title, the year, the genre, and a score. If the movie has no genre, the genre reads `none`.
- The score is the existing predicted stars divided by 5, times 100, shown with one decimal place. A movie that Predict shows as `4.00` stars shows as `80.0` here.
- Predicted stars are already limited to the range 1 through 5, so these scores fall from 20.0 through 100.0.
- A movie this user has already rated includes the words `already rated` on its row. A movie they have not rated does not.
- Suggest replaces the previous list. It does not remove the single-movie prediction, and Predict does not remove the list.
- If the database has fewer than five movies, the list shows every movie it does have, still highest score first.
- A non-integer user ID shows an error in the suggestion area and does not show a list. The single-movie result stays as it was.
- If suggestions cannot be loaded, the suggestion area says so, and the single-movie result stays as it was.

## Data needed

For every movie in the database:

- `movie_id`, `title`, and `year`
- The movie’s primary genre, chosen the same way as the single-movie check
- The same inputs that check already uses to predict stars: the user’s rating count and sum, the movie’s rating count and sum, and the user’s rating count and sum inside that primary genre
- Whether this user already has a rating row for that movie

The star prediction is the one the single-movie check already uses. The suggestion score is that star value divided by 5, times 100. No new model.

The top five movies by that score are returned. Movies the user has already rated stay in the running.

## Endpoint contract

`GET /api/suggestions?user_id=2747`

The single-movie `POST /api/predict` contract does not change.

Request:

- Query parameter `user_id`, an integer.

Success response, `200`, JSON:

```json
{
  "user_id": 2747,
  "suggestions": [
    {
      "movie_id": 3175,
      "title": "Galaxy Quest",
      "year": 1999,
      "genre": "Adventure",
      "score": 80.0,
      "already_rated": false
    }
  ]
}
```

- `suggestions` has five objects, or fewer if the database has fewer than five movies.
- Order is score descending, then `movie_id` ascending.
- `genre` is a string, or `null` when the movie has no genre. The screen shows `none` for `null`.
- `score` is a number with one decimal place.
- `already_rated` is true when this user has a rating for that movie.

Errors, JSON:

- `400` when `user_id` is missing or not an integer: `{ "error": "Enter a valid integer user_id" }`
- `500` when the database cannot be used: `{ "error": "Database unavailable" }`

An integer user ID that has no rating history still returns `200` and five movies. Those rows use the same empty-history star prediction as the single-movie check, and `already_rated` is false.

## Screen

The current movie check stays at the top: heading, shared User ID field, Movie ID field, Predict button, and the prediction text under it.

A Suggest button sits with that form. Under the prediction text, a suggestion list appears after Suggest:

1. Title, year, genre, and score, highest score first.
2. `already rated` on a row only when this user has rated that movie.

The list is empty until the first successful Suggest. Errors from Suggest appear in that list area and do not replace the prediction text.

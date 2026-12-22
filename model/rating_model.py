# V2 ridge equation from model_v2.py, fit on MovieLens 32M.
# Lambda 316.228, interaction term off, prior from the 70% training split.
# yhat = clip(intercept + coefficients · features, 1, 5)

INTERCEPT = -7.133735
COEF_USER = -0.336828
COEF_MOVIE = 0.745067
COEF_ALL_GENRES = 0.755415
COEF_DIRECTOR = 0.382744
COEF_ACTORS = 0.475224
COEF_DECADE = 0.386325
COEF_TAGS = 0.602552
COEF_LOG_MOVIE_COUNT = 0.000630

PRIOR_COUNT = 5
GLOBAL_PRIOR = 3.554674
# Extra serving weight on how far actor and director taste sits from the prior.
# A blank survey stays on the fitted equation. Named favorites and rating history move more.
DIRECTOR_EMPHASIS = 2.0
ACTOR_EMPHASIS = 2.0


def emphasize(value: float, scale: float, prior: float = GLOBAL_PRIOR) -> float:
    return prior + scale * (value - prior)


def smooth_mean(
    rating_sum: float, rating_count: int, prior: float = GLOBAL_PRIOR
) -> float:
    return (rating_sum + PRIOR_COUNT * prior) / (rating_count + PRIOR_COUNT)


def mean_of_smooths(counts, sums, prior: float = GLOBAL_PRIOR) -> float:
    """Average of per-name smoothed means. No names falls back to the prior."""
    if not counts:
        return smooth_mean(0.0, 0, prior)
    total = 0.0
    for count, rating_sum in zip(counts, sums):
        total += smooth_mean(float(rating_sum), int(count), prior)
    return total / len(counts)


def raw_rating(
    user_mean: float,
    movie_mean: float,
    user_all_genres: float,
    user_director: float,
    user_actors: float,
    user_decade: float,
    user_tags: float,
    log_movie_count: float,
) -> float:
    return (
        INTERCEPT
        + COEF_USER * user_mean
        + COEF_MOVIE * movie_mean
        + COEF_ALL_GENRES * user_all_genres
        + COEF_DIRECTOR * user_director
        + COEF_ACTORS * user_actors
        + COEF_DECADE * user_decade
        + COEF_TAGS * user_tags
        + COEF_LOG_MOVIE_COUNT * log_movie_count
    )


def predict_rating(*args, **kwargs) -> float:
    return max(1.0, min(5.0, raw_rating(*args, **kwargs)))

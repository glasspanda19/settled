INTERCEPT = -2.65702852
COEF_USER = 0.37376052
COEF_MOVIE = 0.86572794
COEF_GENRE = 0.50338781

PRIOR_COUNT = 5
GLOBAL_PRIOR = 3.582821


def smooth_mean(rating_sum: float, rating_count: int, prior: float = GLOBAL_PRIOR) -> float:
    return (rating_sum + PRIOR_COUNT * prior) / (rating_count + PRIOR_COUNT)


def predict_rating(user_mean: float, movie_mean: float, user_genre_mean: float) -> float:
    raw = (
        INTERCEPT
        + COEF_USER * user_mean
        + COEF_MOVIE * movie_mean
        + COEF_GENRE * user_genre_mean
    )
    return max(1.0, min(5.0, raw))
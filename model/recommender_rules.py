from model.rating_model import predict_rating


def decide(
    user_mean,
    movie_mean,
    user_all_genres,
    user_director,
    user_actors,
    user_decade,
    user_tags,
    log_movie_count,
    threshold=4.0,
):
    score = predict_rating(
        user_mean,
        movie_mean,
        user_all_genres,
        user_director,
        user_actors,
        user_decade,
        user_tags,
        log_movie_count,
    )
    action = "RECOMMEND" if round(score, 2) >= threshold else "SKIP"
    return score, action

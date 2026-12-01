from model.rating_model import predict_rating


def decide(user_mean, movie_mean, genre_mean, threshold=4.0):
    score = predict_rating(user_mean, movie_mean, genre_mean)
    action = "RECOMMEND" if round(score, 2) >= threshold else "SKIP"
    return score, action

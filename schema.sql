-- MovieLens schema derived from settled_movielens_sample.csv
-- Source columns: UserID, Gender, Age, Occupation, Zip-code,
--                 MovieID, Title, Genres, Rating, Timestamp
--
-- The CSV is denormalized (one row per rating, with user and movie
-- fields repeated). This schema splits that into users, movies, and
-- ratings, plus lookup tables for coded demographic fields.

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------------
-- Lookup tables (empty in the CSV; values are MovieLens 1M codes)
-- ---------------------------------------------------------------------------

CREATE TABLE occupations (
    occupation_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE age_groups (
    age_id INTEGER PRIMARY KEY,
    description TEXT NOT NULL UNIQUE
);

-- ---------------------------------------------------------------------------
-- Core tables (populated from the CSV)
-- ---------------------------------------------------------------------------

CREATE TABLE users (
    user_id INTEGER PRIMARY KEY,
    gender TEXT NOT NULL CHECK (gender IN ('M', 'F')),
    age_id INTEGER NOT NULL REFERENCES age_groups (age_id),
    occupation_id INTEGER NOT NULL REFERENCES occupations (occupation_id),
    zip_code TEXT NOT NULL
);

-- Title is stored without the trailing "(YYYY)"; year is extracted.
-- Genre, director, actors, country, locations, and tags are pipe-separated
-- lists. Rotten Tomatoes scores are blank when the source value was
-- missing or zero.
CREATE TABLE movies (
    movie_id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    year INTEGER NOT NULL CHECK (year BETWEEN 1870 AND 2100),
    genre TEXT,
    imdb_id TEXT,
    director TEXT,
    actors TEXT,
    country TEXT,
    locations TEXT,
    tags TEXT,
    rt_all_critics_rating NUMERIC,
    rt_all_critics_score INTEGER,
    rt_audience_rating NUMERIC,
    rt_audience_score INTEGER
);

-- One rating per (user, movie) pair, matching MovieLens 1M.
CREATE TABLE ratings (
    user_id INTEGER NOT NULL REFERENCES users (user_id),
    movie_id INTEGER NOT NULL REFERENCES movies (movie_id),
    rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
    rated_at INTEGER NOT NULL, -- Unix timestamp from the CSV Timestamp column
    PRIMARY KEY (user_id, movie_id)
);

CREATE INDEX idx_users_occupation ON users (occupation_id);
CREATE INDEX idx_users_age ON users (age_id);
CREATE INDEX idx_movies_year ON movies (year);
CREATE INDEX idx_ratings_movie ON ratings (movie_id);
CREATE INDEX idx_ratings_rated_at ON ratings (rated_at);

-- ---------------------------------------------------------------------------
-- MovieLens 1M reference data
-- ---------------------------------------------------------------------------

INSERT INTO occupations (occupation_id, name) VALUES
    (0,  '"other" or not specified'),
    (1,  'academic/educator'),
    (2,  'artist'),
    (3,  'clerical/admin'),
    (4,  'college/grad student'),
    (5,  'customer service'),
    (6,  'doctor/health care'),
    (7,  'executive/managerial'),
    (8,  'farmer'),
    (9,  'homemaker'),
    (10, 'K-12 student'),
    (11, 'lawyer'),
    (12, 'programmer'),
    (13, 'retired'),
    (14, 'sales/marketing'),
    (15, 'scientist'),
    (16, 'self-employed'),
    (17, 'technician/engineer'),
    (18, 'tradesman/craftsman'),
    (19, 'unemployed'),
    (20, 'writer');

INSERT INTO age_groups (age_id, description) VALUES
    (1,  'Under 18'),
    (18, '18-24'),
    (25, '25-34'),
    (35, '35-44'),
    (45, '45-49'),
    (50, '50-55'),
    (56, '56+');

-- ---------------------------------------------------------------------------
-- Sample rows from settled_movielens_sample.csv
-- ---------------------------------------------------------------------------

INSERT INTO users (user_id, gender, age_id, occupation_id, zip_code) VALUES
    (2747, 'F', 18, 4,  '90025'),
    (3002, 'M', 45, 11, '90028'),
    (6005, 'F', 25, 5,  '28401'),
    (2842, 'M', 35, 17, '30145'),
    (3775, 'M', 35, 12, '14619'),
    (1718, 'M', 18, 4,  '43235'),
    (1575, 'F', 50, 7,  '94949'),
    (5907, 'M', 25, 2,  '11217'),
    (4498, 'M', 50, 7,  '76054'),
    (3001, 'M', 18, 4,  '94704');

INSERT INTO movies (movie_id, title, year, genre) VALUES
    (3175, 'Galaxy Quest', 1999, 'Adventure|Comedy|Sci-Fi'),
    (145,  'Bad Boys', 1995, 'Action'),
    (1985, 'Halloween 4: The Return of Michael Myers', 1988, 'Horror'),
    (893,  'Mother Night', 1996, 'Drama'),
    (3361, 'Bull Durham', 1988, 'Comedy'),
    (3535, 'American Psycho', 2000, 'Comedy|Horror|Thriller'),
    (2529, 'Planet of the Apes', 1968, 'Action|Sci-Fi'),
    (923,  'Citizen Kane', 1941, 'Drama'),
    (2822, 'Medicine Man', 1992, 'Adventure|Romance'),
    (1205, 'Transformers: The Movie, The', 1986, 'Action|Animation|Children''s|Sci-Fi|Thriller|War');

INSERT INTO ratings (user_id, movie_id, rating, rated_at) VALUES
    (2747, 3175, 5, 973211459),
    (3002, 145,  4, 976505788),
    (6005, 1985, 3, 956795161),
    (2842, 893,  4, 972548309),
    (3775, 3361, 4, 966040006),
    (1718, 3535, 2, 974705151),
    (1575, 2529, 3, 974738001),
    (5907, 923,  3, 957373664),
    (4498, 2822, 2, 964999006),
    (3001, 1205, 5, 970618280);

-- Backward-compatible migration, safe to rerun. No existing titles or ratings are replaced.
ALTER TABLE movies ADD COLUMN IF NOT EXISTS external_count integer NOT NULL DEFAULT 0,
                   ADD COLUMN IF NOT EXISTS external_sum numeric NOT NULL DEFAULT 0,
                   ADD COLUMN IF NOT EXISTS tmdb_id integer,
                   ADD COLUMN IF NOT EXISTS original_language text;
-- MovieLens IDs are positive. -1 remains the empty-history lookup.
CREATE SEQUENCE IF NOT EXISTS browser_ids AS integer INCREMENT BY -1 START WITH -2;
ALTER TABLE users ADD COLUMN IF NOT EXISTS browser_hash text;
-- Unknown demographics stay NULL for new browser profiles. Keep the original
-- required fields for positive MovieLens IDs.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='required_ml_fields'
                   AND conrelid='users'::regclass) THEN
        ALTER TABLE users ADD CONSTRAINT required_ml_fields CHECK (
            user_id < 0 OR (gender IS NOT NULL AND age_id IS NOT NULL AND
            occupation_id IS NOT NULL AND zip_code IS NOT NULL)
        );
    END IF;
END $$;
ALTER TABLE users ALTER COLUMN gender DROP NOT NULL,
                  ALTER COLUMN age_id DROP NOT NULL,
                  ALTER COLUMN occupation_id DROP NOT NULL,
                  ALTER COLUMN zip_code DROP NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS unique_browser ON users (browser_hash) WHERE browser_hash IS NOT NULL;
CREATE TABLE IF NOT EXISTS watch_rooms (
    code text PRIMARY KEY,
    state jsonb NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT now() + interval '1 day'
);
CREATE INDEX IF NOT EXISTS watch_rooms_expiry ON watch_rooms (expires_at);
-- Keep genres on the movie row. Copy any remaining lookup-table values first.
ALTER TABLE movies ADD COLUMN IF NOT EXISTS genre text;
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema='public' AND table_name='movie_genres'
    ) AND EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema='public' AND table_name='genres'
    ) THEN
        UPDATE movies m
        SET genre = sub.genre
        FROM (
            SELECT mg.movie_id,
                   string_agg(g.name, '|' ORDER BY g.genre_id) AS genre
            FROM movie_genres mg
            JOIN genres g ON g.genre_id = mg.genre_id
            GROUP BY mg.movie_id
        ) sub
        WHERE m.movie_id = sub.movie_id
          AND (m.genre IS NULL OR m.genre = '');
    END IF;
END $$;
DROP TABLE IF EXISTS movie_genres;
DROP TABLE IF EXISTS genres;

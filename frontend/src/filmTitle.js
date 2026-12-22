// MovieLens may put an alternate title after a trailing article.
export function filmTitle(text) {
  return (text || "").replace(
    /^(.+?), (The|A|An|Les|Le|La|Los|Las|El|Il|Der|Die|Das)(?= \(|$)/,
    "$2 $1",
  );
}

function baseLabel(film) {
  return filmTitle(film.title) + (film.year ? " · " + film.year : "");
}

// Only add detail when the displayed title and year cannot identify a film.
// Keep the flag when a viewer selects just one of the matching releases.
export function identifyReleases(films) {
  const labels = films.map((film) => baseLabel(film).toLowerCase());
  const counts = new Map();
  for (const label of labels) counts.set(label, (counts.get(label) || 0) + 1);
  return films.map((film, i) =>
    counts.get(labels[i]) > 1 ? { ...film, ambiguous_title: true } : film,
  );
}

export function filmLabel(film) {
  const label = baseLabel(film);
  if (!film.ambiguous_title) return label;
  const detail = film.director || film.genres?.join(" / ");
  return [label, detail, "#" + film.movie_id].filter(Boolean).join(" · ");
}

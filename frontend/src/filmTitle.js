// MovieLens may put an alternate title after the trailing English article.
export function filmTitle(text) {
  return (text || "").replace(/^(.+?), (The|A|An)(?= \(|$)/, "$2 $1");
}

export function filmLabel(film) {
  return filmTitle(film.title) + (film.year ? " · " + film.year : "");
}

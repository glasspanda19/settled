import Papa from "papaparse";

export function parseRatings(text) {
  const parsed = Papa.parse(text, { skipEmptyLines: "greedy", delimiter: "," });
  const [headers, ...rows] = parsed.data;
  if (!headers || !rows.length || parsed.errors.length)
    throw new Error("Use a CSV with headers and at least one complete row.");
  const fields = headers.map((x) => x.trim().toLowerCase());
  const column = (...names) =>
    names.map((x) => fields.indexOf(x)).find((x) => x !== -1);
  const title = column("title", "name"),
    year = column("year"),
    rating = column("your rating", "rating");
  if ([title, year, rating].includes(undefined))
    throw new Error("Include Title or Name, Year, and Rating or Your Rating.");
  const imdb = fields[rating] === "your rating";
  const identifier = imdb ? column("const") : undefined;
  const history = [];
  for (const row of rows) {
    if (row.length !== headers.length) continue;
    const id = identifier === undefined ? "" : row[identifier].trim();
    if (id && !/^tt[0-9]{7,10}$/.test(id)) continue;
    const name = row[title]?.trim(),
      y = Number(row[year]),
      r = Number(row[rating]);
    const valid = imdb
      ? Number.isInteger(r) && r >= 1 && r <= 10
      : Number.isInteger(r * 2) && r >= 0.5 && r <= 5;
    if (!name || !Number.isInteger(y) || y < 1870 || y > 2100 || !valid)
      continue;
    const entry = { title: name, year: y, rating: imdb ? r / 2 : r };
    if (id) entry.imdb_id = id;
    history.push(entry);
  }
  if (!history.length)
    throw new Error("No valid ratings. Check the years and rating scale.");
  return {
    history,
    invalid: rows.length - history.length,
    source: imdb ? "IMDb" : "Letterboxd",
  };
}

import { useEffect, useRef, useState } from "react";
import { bindIdSelector } from "./bindIdSelector.js";

const ERAS = [
  { id: "2020s", label: "2020s" },
  { id: "2010s", label: "2010s" },
  { id: "2000s", label: "2000s" },
  { id: "1990s", label: "1990s" },
  { id: "older", label: "1980s & older" },
];

const ANCHORS = [
  { movie_id: 1, title: "Toy Story" },
  { movie_id: 260, title: "Star Wars: Episode IV - A New Hope" },
  { movie_id: 318, title: "The Shawshank Redemption" },
  { movie_id: 296, title: "Pulp Fiction" },
  { movie_id: 2571, title: "The Matrix" },
  { movie_id: 593, title: "The Silence of the Lambs" },
  { movie_id: 1197, title: "The Princess Bride" },
  { movie_id: 480, title: "Jurassic Park" },
];

const RATINGS = [
  { id: "loved", label: "Loved it" },
  { id: "liked", label: "Liked it" },
  { id: "meh", label: "Meh" },
  { id: "unseen", label: "Haven't seen" },
];

function toggleLimited(current, value, limit) {
  if (current.includes(value)) return current.filter((item) => item !== value);
  if (current.length >= limit) return current;
  return [...current, value];
}

function GenreChecks({ genres, selected, onToggle, prefix }) {
  return (
    <div className="choices">
      {genres.map((genre) => (
        <label className="chip" key={`${prefix}-${genre}`}>
          <input type="checkbox" checked={selected.includes(genre)} onChange={() => onToggle(genre)} />
          {genre}
        </label>
      ))}
    </div>
  );
}

function CriticPicker({ value, onChange }) {
  const options = [
    ["easy", "Easy to please"],
    ["balanced", "Balanced"],
    ["tough", "Tough critic"],
  ];
  return (
    <div className="segment" role="group" aria-label="How generous are you with star ratings?">
      {options.map(([id, label]) => (
        <button key={id} type="button" aria-pressed={value === id} onClick={() => onChange(id)}>
          {label}
        </button>
      ))}
    </div>
  );
}

function AnchorChoices({ anchors, onRate }) {
  return (
    <ul className="anchors">
      {ANCHORS.map((movie) => (
        <li className="anchor" key={movie.movie_id}>
          <span className="anchor-title">{movie.title}</span>
          <div className="segment">
            {RATINGS.map((rating) => (
              <button
                key={rating.id}
                type="button"
                aria-pressed={anchors[movie.movie_id] === rating.id}
                onClick={() => onRate(movie.movie_id, rating.id)}
              >
                {rating.label}
              </button>
            ))}
          </div>
        </li>
      ))}
    </ul>
  );
}

function anchorPayload(anchors) {
  return ANCHORS.map((movie) => ({
    movie_id: movie.movie_id,
    rating: anchors[movie.movie_id] || "unseen",
  }));
}

function splitCsv(line) {
  const cells = [];
  let current = "";
  let quoted = false;
  for (const char of line) {
    if (char === '"') {
      quoted = !quoted;
      continue;
    }
    if (char === "," && !quoted) {
      cells.push(current.trim());
      current = "";
      continue;
    }
    current += char;
  }
  cells.push(current.trim());
  return cells;
}

function parseRatingsCsv(text) {
  const lines = text.split(/\r?\n/).filter((line) => line.trim());
  if (lines.length < 2) return [];
  const headers = splitCsv(lines[0]).map((header) => header.toLowerCase());
  const indexOf = (names) => names.map((name) => headers.indexOf(name)).find((index) => index >= 0);
  const titleIndex = indexOf(["name", "title"]);
  const yearIndex = indexOf(["year"]);
  const ratingIndex = indexOf(["rating", "your rating"]);
  if (titleIndex === undefined || yearIndex === undefined || ratingIndex === undefined) return [];
  return lines.slice(1).map((line) => {
    const cells = splitCsv(line);
    return { title: cells[titleIndex], year: Number(cells[yearIndex]), rating: Number(cells[ratingIndex]) };
  }).filter((row) => row.title && row.year && row.rating);
}

function PeopleSearch({ selected, onChange }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);

  useEffect(() => {
    const name = query.trim();
    if (name.length < 2) {
      setResults([]);
      return undefined;
    }
    const handle = setTimeout(() => {
      fetch(`/api/people?q=${encodeURIComponent(name)}`)
        .then((response) => response.json())
        .then((data) => setResults(data.people || []))
        .catch(() => setResults([]));
    }, 250);
    return () => clearTimeout(handle);
  }, [query]);

  return (
    <div className="people-search">
      <label className="field">
        Favorite actor or director
        <input
          value={query}
          placeholder="Search a name"
          onChange={(event) => setQuery(event.target.value)}
        />
      </label>
      {results.length > 0 ? (
        <ul className="menu">
          {results.map((person) => (
            <li key={`${person.kind}-${person.name}`}>
              <button
                type="button"
                onClick={() => {
                  if (!selected.some((item) => item.name === person.name && item.kind === person.kind)) {
                    onChange([...selected, person]);
                  }
                  setQuery("");
                  setResults([]);
                }}
              >
                {person.name} · {person.kind}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {selected.length > 0 ? (
        <ul className="seeded">
          {selected.map((person) => (
            <li key={`${person.kind}-${person.name}`}>
              <button
                type="button"
                onClick={() => onChange(selected.filter((item) => item !== person))}
              >
                {person.name} ×
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function CsvImport({ history, onLoad }) {
  return (
    <label className="file">
      Or upload a Letterboxd / IMDb ratings.csv
      <input
        type="file"
        accept=".csv,text/csv"
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (!file) return;
          const reader = new FileReader();
          reader.onload = () => onLoad(parseRatingsCsv(String(reader.result || "")));
          reader.readAsText(file);
        }}
      />
      {history.length > 0 ? <em>{history.length} ratings ready</em> : null}
    </label>
  );
}

export default function App() {
  const userRef = useRef(null);
  const memberKey = useRef(1);
  const [genres, setGenres] = useState([]);
  const [group, setGroup] = useState([]);
  const [vetoes, setVetoes] = useState([]);
  const [tops, setTops] = useState([]);
  const [eras, setEras] = useState([]);
  const [englishOnly, setEnglishOnly] = useState(false);
  const [critic, setCritic] = useState("balanced");
  const [anchors, setAnchors] = useState({});
  const [people, setPeople] = useState([]);
  const [history, setHistory] = useState([]);
  const [suggestions, setSuggestions] = useState([]);
  const [votes, setVotes] = useState({});
  const [pick, setPick] = useState(null);
  const [watchRating, setWatchRating] = useState("4");
  const [watchMessage, setWatchMessage] = useState("");
  const [suggestionMessage, setSuggestionMessage] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let unbindUser = () => {};
    let cancelled = false;

    fetch("/api/ids")
      .then((response) => response.json())
      .then((data) => {
        if (cancelled) return;
        unbindUser = bindIdSelector(userRef.current, data.user_ids || []);
      })
      .catch(() => {});

    fetch("/api/genres")
      .then((response) => response.json())
      .then((data) => {
        if (!cancelled) setGenres(data.genres || []);
      })
      .catch(() => {});

    return () => {
      cancelled = true;
      unbindUser();
    };
  }, []);

  async function onSuggest(event) {
    event.preventDefault();
    const userId = userRef.current.value.trim();
    if (!/^-?\d+$/.test(userId) || group.some((member) => !/^-?\d+$/.test(member.userId.trim()))) {
      setSuggestions([]);
      setSuggestionMessage("Enter a valid integer user_id");
      return;
    }
    setLoading(true);
    try {
      const response = await fetch("/api/suggestions", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          user_id: userId,
          veto_genres: vetoes,
          top_genres: tops,
          eras,
          english_only: englishOnly,
          critic,
          anchors: anchorPayload(anchors),
          people,
          history,
          group: group.map((member) => ({
            user_id: member.userId.trim(),
            veto_genres: member.vetoes,
            top_genres: member.tops,
            critic: member.critic,
            anchors: anchorPayload(member.anchors),
            people: member.people || [],
            history: member.history || [],
          })),
        }),
      });
      const data = await response.json();
      if (!response.ok || data.error) {
        setSuggestions([]);
        setSuggestionMessage(data.error || "Could not load the suggestions.");
        return;
      }
      setSuggestionMessage(data.suggestions?.length ? "" : "No movies match this survey.");
      setSuggestions(data.suggestions || []);
      setVotes({});
      setPick(null);
      setWatchMessage("");
    } catch {
      setSuggestions([]);
      setSuggestionMessage("Could not load the suggestions.");
    } finally {
      setLoading(false);
    }
  }

  const ranked = [...suggestions].sort(
    (left, right) => (votes[right.movie_id] || 0) - (votes[left.movie_id] || 0),
  );

  return (
    <main className="shell">
      <header className="mast">
        <p className="eyebrow">Group movie night</p>
        <h1>Settled</h1>
        <p className="lede">A short taste survey, then ten movies the room can actually agree on.</p>
      </header>
      <form id="survey-form" className="survey" onSubmit={onSuggest}>
        <fieldset>
          <legend>Who's watching</legend>
          <label className="field">
            Your user ID
            <input ref={userRef} type="number" id="user_id" defaultValue="2747" required />
          </label>
          <div className="row-actions">
            <button
              className="ghost"
              type="button"
              onClick={() => {
                const key = memberKey.current;
                memberKey.current += 1;
                setGroup((current) => [...current, {
                  key,
                  userId: "",
                  vetoes: [],
                  tops: [],
                  critic: "balanced",
                  anchors: {},
                  people: [],
                  history: [],
                }]);
              }}
            >
              Add group member
            </button>
          </div>
          {group.map((member, index) => (
            <div className="member" key={member.key}>
              <div className="member-head">
                <label className="field">
                  Person {index + 2} user ID
                  <input
                    type="number"
                    value={member.userId}
                    onChange={(event) => {
                      const userId = event.target.value;
                      setGroup((current) => current.map((item) => (
                        item.key === member.key ? { ...item, userId } : item
                      )));
                    }}
                    required
                  />
                </label>
                <button
                  className="ghost"
                  type="button"
                  onClick={() => setGroup((current) => current.filter((item) => item.key !== member.key))}
                >
                  Remove
                </button>
              </div>
              <p className="hint">Genres they refuse tonight, up to 3.</p>
              <GenreChecks
                genres={genres}
                selected={member.vetoes}
                prefix={`member-${member.key}-veto`}
                onToggle={(genre) => setGroup((current) => current.map((item) => (
                  item.key === member.key
                    ? { ...item, vetoes: toggleLimited(item.vetoes, genre, 3) }
                    : item
                )))}
              />
              <p className="hint">Genres they want tonight, up to 3.</p>
              <GenreChecks
                genres={genres}
                selected={member.tops}
                prefix={`member-${member.key}-top`}
                onToggle={(genre) => setGroup((current) => current.map((item) => (
                  item.key === member.key
                    ? { ...item, tops: toggleLimited(item.tops, genre, 3) }
                    : item
                )))}
              />
              <p className="hint">How generous are they with star ratings?</p>
              <CriticPicker
                value={member.critic}
                onChange={(next) => setGroup((current) => current.map((item) => (
                  item.key === member.key ? { ...item, critic: next } : item
                )))}
              />
              <PeopleSearch
                selected={member.people || []}
                onChange={(next) => setGroup((current) => current.map((item) => (
                  item.key === member.key ? { ...item, people: next } : item
                )))}
              />
              <CsvImport
                history={member.history || []}
                onLoad={(rows) => setGroup((current) => current.map((item) => (
                  item.key === member.key ? { ...item, history: rows } : item
                )))}
              />
              <AnchorChoices
                anchors={member.anchors}
                onRate={(movieId, rating) => setGroup((current) => current.map((item) => (
                  item.key === member.key
                    ? { ...item, anchors: { ...item.anchors, [movieId]: rating } }
                    : item
                )))}
              />
            </div>
          ))}
        </fieldset>

        <fieldset>
          <legend>Not tonight</legend>
          <p className="hint">Pick up to 3 genres to veto.</p>
          <GenreChecks
            genres={genres}
            selected={vetoes}
            prefix="veto"
            onToggle={(genre) => setVetoes((current) => toggleLimited(current, genre, 3))}
          />
          <p className="hint">Release era. Leave blank for any year in the catalog (1919–2000).</p>
          <div className="choices">
            {ERAS.map((era) => (
              <label className="chip" key={era.id}>
                <input
                  type="checkbox"
                  checked={eras.includes(era.id)}
                  onChange={() => setEras((current) => toggleLimited(current, era.id, 5))}
                />
                {era.label}
              </label>
            ))}
            <label className="chip">
              <input type="checkbox" checked={englishOnly} onChange={() => setEnglishOnly((value) => !value)} />
              English-speaking countries
            </label>
          </div>
        </fieldset>

        <fieldset>
          <legend>Tonight's taste</legend>
          <p className="hint">Pick up to 3 genres you want.</p>
          <GenreChecks
            genres={genres}
            selected={tops}
            prefix="top"
            onToggle={(genre) => setTops((current) => toggleLimited(current, genre, 3))}
          />
          <p className="hint">How generous are you with star ratings?</p>
          <CriticPicker value={critic} onChange={setCritic} />
          <PeopleSearch selected={people} onChange={setPeople} />
          <CsvImport history={history} onLoad={setHistory} />
        </fieldset>

        <fieldset>
          <legend>A few movies you know</legend>
          <p className="hint">Loved, liked, or meh. Haven't seen leaves the movie out of your profile.</p>
          <AnchorChoices
            anchors={anchors}
            onRate={(movieId, rating) => setAnchors((current) => ({ ...current, [movieId]: rating }))}
          />
        </fieldset>

        <div>
          <button className="primary" type="submit" disabled={loading}>
            {loading ? "Finding movies…" : "Suggest ten movies"}
          </button>
        </div>
      </form>
      <section id="suggestion-output" className="results">
        {suggestionMessage ? <p className="status">{suggestionMessage}</p> : null}
        {ranked.length > 0 ? (
          <>
            <h2>Tonight's shortlist</h2>
            <ol className="cards">
              {ranked.map((movie, index) => {
                const reasons = String(movie.explanation || "").split(" • ").slice(1);
                return (
                  <li className="card" key={movie.movie_id}>
                    <div className="card-top">
                      <span className="rank">{index + 1}</span>
                      <div>
                        <h3>{movie.title}</h3>
                        <p className="meta">
                          {movie.year}{movie.genre ? ` · ${movie.genre}` : ""}
                        </p>
                      </div>
                      <span className="score">{Number(movie.group_stars).toFixed(1)}★</span>
                    </div>
                    {reasons.length > 0 ? <p className="why">{reasons.join(" · ")}</p> : null}
                    {movie.members?.length ? (
                      <ul className="members">
                        {movie.members.map((member) => (
                          <li key={member.user_id}>
                            User {member.user_id} · {Number(member.stars).toFixed(1)}★
                          </li>
                        ))}
                      </ul>
                    ) : null}
                    <div className="vote-row">
                      <button
                        className="vote"
                        type="button"
                        aria-pressed={votes[movie.movie_id] === 1}
                        onClick={() => setVotes((current) => ({
                          ...current,
                          [movie.movie_id]: current[movie.movie_id] === 1 ? 0 : 1,
                        }))}
                      >
                        Upvote
                      </button>
                      <button
                        className="vote"
                        type="button"
                        aria-pressed={votes[movie.movie_id] === -1}
                        onClick={() => setVotes((current) => ({
                          ...current,
                          [movie.movie_id]: current[movie.movie_id] === -1 ? 0 : -1,
                        }))}
                      >
                        Downvote
                      </button>
                    </div>
                  </li>
                );
              })}
            </ol>
            <div className="lock-row">
              <button
                className="primary"
                type="button"
                onClick={() => {
                  setPick(ranked[0]);
                  setWatchMessage("");
                }}
              >
                Lock in tonight's pick
              </button>
            </div>
          </>
        ) : null}
        {pick ? (
          <form
            className="lock"
            onSubmit={async (event) => {
              event.preventDefault();
              try {
                const response = await fetch("/api/rate", {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({
                    user_id: userRef.current.value.trim(),
                    movie_id: pick.movie_id,
                    rating: Number(watchRating),
                  }),
                });
                const data = await response.json();
                setWatchMessage(response.ok ? `Saved ${data.rating}★ for ${pick.title}.` : (data.error || "Could not save that rating."));
              } catch {
                setWatchMessage("Could not save that rating.");
              }
            }}
          >
            <h3>Tonight's pick</h3>
            <p>{pick.title}. After you watch it, log a rating so the next night gets smarter.</p>
            <div className="watch">
              <label>
                Stars
                <select value={watchRating} onChange={(event) => setWatchRating(event.target.value)}>
                  {[1, 2, 3, 4, 5].map((star) => <option key={star} value={star}>{star}</option>)}
                </select>
              </label>
              <button className="primary" type="submit">Save rating</button>
            </div>
            {watchMessage ? <p className="saved">{watchMessage}</p> : null}
          </form>
        ) : null}
      </section>
    </main>
  );
}

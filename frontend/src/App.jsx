import { useEffect, useRef, useState } from "react";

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

function TasteFields({
  prefix,
  genres,
  vetoes,
  onVeto,
  tops,
  onTop,
  critic,
  onCritic,
  people,
  onPeople,
  history,
  onHistory,
  anchors,
  onRate,
}) {
  return (
    <>
      <p className="hint">Pick up to 3 genres to veto.</p>
      <GenreChecks genres={genres} selected={vetoes} prefix={`${prefix}-veto`} onToggle={onVeto} />
      <p className="hint">Pick up to 3 genres you want.</p>
      <GenreChecks genres={genres} selected={tops} prefix={`${prefix}-top`} onToggle={onTop} />
      <p className="hint">How generous are you with star ratings?</p>
      <CriticPicker value={critic} onChange={onCritic} />
      <PeopleSearch selected={people} onChange={onPeople} />
      <CsvImport history={history} onLoad={onHistory} />
      <p className="hint">Loved, liked, or meh. Haven't seen leaves the movie out of your profile.</p>
      <AnchorChoices anchors={anchors} onRate={onRate} />
    </>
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
  const [guestId, setGuestId] = useState(null);
  const [page, setPage] = useState("you");

  useEffect(() => {
    let cancelled = false;

    fetch("/api/genres")
      .then((response) => response.json())
      .then((data) => {
        if (!cancelled) setGenres(data.genres || []);
      })
      .catch(() => {});

    return () => {
      cancelled = true;
    };
  }, []);

  async function onSuggest(event) {
    event.preventDefault();
    setLoading(true);
    try {
      const response = await fetch("/api/suggestions", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          user_id: guestId,
          veto_genres: vetoes,
          top_genres: tops,
          eras,
          english_only: englishOnly,
          critic,
          anchors: anchorPayload(anchors),
          people,
          history,
          group: group.map((member) => ({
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
          <legend>For the room</legend>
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

        <div className="pager" role="tablist" aria-label="People in the room">
          <button
            className="pager-tab"
            type="button"
            role="tab"
            aria-selected={page === "you"}
            onClick={() => setPage("you")}
          >
            You
          </button>
          {group.map((member, index) => (
            <button
              className="pager-tab"
              type="button"
              role="tab"
              key={member.key}
              aria-selected={page === member.key}
              onClick={() => setPage(member.key)}
            >
              Person {index + 2}
            </button>
          ))}
          <button
            className="ghost"
            type="button"
            onClick={() => {
              const key = memberKey.current;
              memberKey.current += 1;
              setGroup((current) => [...current, {
                key,
                vetoes: [],
                tops: [],
                critic: "balanced",
                anchors: {},
                people: [],
                history: [],
              }]);
              setPage(key);
            }}
          >
            Add group member
          </button>
        </div>

        {page === "you" ? (
          <fieldset>
            <legend>You</legend>
            <TasteFields
              prefix="you"
              genres={genres}
              vetoes={vetoes}
              onVeto={(genre) => setVetoes((current) => toggleLimited(current, genre, 3))}
              tops={tops}
              onTop={(genre) => setTops((current) => toggleLimited(current, genre, 3))}
              critic={critic}
              onCritic={setCritic}
              people={people}
              onPeople={setPeople}
              history={history}
              onHistory={setHistory}
              anchors={anchors}
              onRate={(movieId, rating) => setAnchors((current) => ({ ...current, [movieId]: rating }))}
            />
          </fieldset>
        ) : group.filter((member) => member.key === page).map((member) => (
          <fieldset key={member.key}>
            <legend>Person {group.findIndex((item) => item.key === member.key) + 2}</legend>
            <div className="row-actions">
              <button
                className="ghost"
                type="button"
                onClick={() => {
                  setGroup((current) => current.filter((item) => item.key !== member.key));
                  setPage("you");
                }}
              >
                Remove
              </button>
            </div>
            <TasteFields
              prefix={`member-${member.key}`}
              genres={genres}
              vetoes={member.vetoes}
              onVeto={(genre) => setGroup((current) => current.map((item) => (
                item.key === member.key ? { ...item, vetoes: toggleLimited(item.vetoes, genre, 3) } : item
              )))}
              tops={member.tops}
              onTop={(genre) => setGroup((current) => current.map((item) => (
                item.key === member.key ? { ...item, tops: toggleLimited(item.tops, genre, 3) } : item
              )))}
              critic={member.critic}
              onCritic={(next) => setGroup((current) => current.map((item) => (
                item.key === member.key ? { ...item, critic: next } : item
              )))}
              people={member.people || []}
              onPeople={(next) => setGroup((current) => current.map((item) => (
                item.key === member.key ? { ...item, people: next } : item
              )))}
              history={member.history || []}
              onHistory={(rows) => setGroup((current) => current.map((item) => (
                item.key === member.key ? { ...item, history: rows } : item
              )))}
              anchors={member.anchors}
              onRate={(movieId, rating) => setGroup((current) => current.map((item) => (
                item.key === member.key
                  ? { ...item, anchors: { ...item.anchors, [movieId]: rating } }
                  : item
              )))}
            />
          </fieldset>
        ))}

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
                          <li key={member.name}>
                            {member.name} · {Number(member.stars).toFixed(1)}★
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
                    user_id: guestId,
                    movie_id: pick.movie_id,
                    rating: Number(watchRating),
                  }),
                });
                const data = await response.json();
                if (response.ok && data.user_id) setGuestId(data.user_id);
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

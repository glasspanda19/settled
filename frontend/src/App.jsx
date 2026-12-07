import { useEffect, useRef, useState } from "react";
import { bindIdSelector } from "./bindIdSelector.js";

const ERAS = [
  { id: "1990s", label: "1990–2000" },
  { id: "1980s", label: "1980s" },
  { id: "1970s", label: "1970s" },
  { id: "classic", label: "Classic / before 1970" },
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
  return genres.map((genre) => (
    <label className="choice" key={`${prefix}-${genre}`}>
      <input type="checkbox" checked={selected.includes(genre)} onChange={() => onToggle(genre)} />
      {genre}
    </label>
  ));
}

function AnchorChoices({ anchors, onRate }) {
  return (
    <ul className="anchors">
      {ANCHORS.map((movie) => (
        <li key={movie.movie_id}>
          {movie.title}{" "}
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

function formatSuggestion(movie) {
  const score = Number(movie.score).toFixed(1);
  const explanation = movie.explanation ? ` — ${movie.explanation}` : "";
  return `${movie.title} (${movie.year}), ${score}${explanation}`;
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
  const [tone, setTone] = useState("either");
  const [pace, setPace] = useState("either");
  const [scale, setScale] = useState("either");
  const [anchors, setAnchors] = useState({});
  const [suggestions, setSuggestions] = useState([]);
  const [suggestionMessage, setSuggestionMessage] = useState("");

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
          tone,
          pace,
          scale,
          anchors: anchorPayload(anchors),
          group: group.map((member) => ({
            user_id: member.userId.trim(),
            veto_genres: member.vetoes,
            top_genres: member.tops,
            critic: member.critic,
            anchors: anchorPayload(member.anchors),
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
    } catch {
      setSuggestions([]);
      setSuggestionMessage("Could not load the suggestions.");
    }
  }

  return (
    <>
      <h1>Settled</h1>
      <form id="survey-form" onSubmit={onSuggest}>
        <fieldset>
          <legend>Who's watching</legend>
          <label>
            User ID: <input ref={userRef} type="number" id="user_id" defaultValue="2747" required />
          </label>
          <p>
            <button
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
                }]);
              }}
            >
              Add group member
            </button>
          </p>
          {group.map((member, index) => (
            <div className="member" key={member.key}>
              <p>
                <label>
                  Person {index + 2} user ID:{" "}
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
                </label>{" "}
                <button
                  type="button"
                  onClick={() => setGroup((current) => current.filter((item) => item.key !== member.key))}
                >
                  Remove
                </button>
              </p>
              <p>Genres they refuse tonight, up to 3.</p>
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
              <p>Genres they want tonight, up to 3.</p>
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
              <label>
                How harsh a critic are they?{" "}
                <select
                  value={member.critic}
                  onChange={(event) => {
                    const critic = event.target.value;
                    setGroup((current) => current.map((item) => (
                      item.key === member.key ? { ...item, critic } : item
                    )));
                  }}
                >
                  <option value="easy">Easy to please</option>
                  <option value="balanced">Balanced</option>
                  <option value="tough">Tough critic</option>
                </select>
              </label>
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
          <p>Pick up to 3 genres to veto.</p>
          <GenreChecks
            genres={genres}
            selected={vetoes}
            prefix="veto"
            onToggle={(genre) => setVetoes((current) => toggleLimited(current, genre, 3))}
          />
          <p>Release era. Leave blank for any year in the catalog (1919–2000).</p>
          {ERAS.map((era) => (
            <label className="choice" key={era.id}>
              <input
                type="checkbox"
                checked={eras.includes(era.id)}
                onChange={() => setEras((current) => toggleLimited(current, era.id, 4))}
              />
              {era.label}
            </label>
          ))}
          <label className="choice">
            <input type="checkbox" checked={englishOnly} onChange={() => setEnglishOnly((value) => !value)} />
            English-speaking countries only
          </label>
        </fieldset>

        <fieldset>
          <legend>Tonight's taste</legend>
          <p>Pick up to 3 genres you want.</p>
          <GenreChecks
            genres={genres}
            selected={tops}
            prefix="top"
            onToggle={(genre) => setTops((current) => toggleLimited(current, genre, 3))}
          />
          <label>
            How harsh a critic are you?{" "}
            <select value={critic} onChange={(event) => setCritic(event.target.value)}>
              <option value="easy">Easy to please</option>
              <option value="balanced">Balanced</option>
              <option value="tough">Tough critic</option>
            </select>
          </label>
          <label>
            Mood{" "}
            <select value={tone} onChange={(event) => setTone(event.target.value)}>
              <option value="either">Either</option>
              <option value="light">Light and fun</option>
              <option value="dark">Dark and intense</option>
            </select>
          </label>{" "}
          <label>
            Pacing{" "}
            <select value={pace} onChange={(event) => setPace(event.target.value)}>
              <option value="either">Either</option>
              <option value="easy">Turn your brain off</option>
              <option value="mind">Mind-bending</option>
            </select>
          </label>{" "}
          <label>
            Scale{" "}
            <select value={scale} onChange={(event) => setScale(event.target.value)}>
              <option value="either">Either</option>
              <option value="blockbuster">Crowd-pleasing blockbuster</option>
              <option value="indie">Indie / hidden gem</option>
            </select>
          </label>
        </fieldset>

        <fieldset>
          <legend>A few movies you know</legend>
          <AnchorChoices
            anchors={anchors}
            onRate={(movieId, rating) => setAnchors((current) => ({ ...current, [movieId]: rating }))}
          />
        </fieldset>

        <button type="submit">Suggest</button>
      </form>
      <div id="suggestion-output">
        {suggestionMessage ? <p>{suggestionMessage}</p> : null}
        {suggestions.length > 0 ? (
          <ol>
            {suggestions.map((movie) => (
              <li key={movie.movie_id}>{formatSuggestion(movie)}</li>
            ))}
          </ol>
        ) : null}
      </div>
    </>
  );
}

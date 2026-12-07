import { useEffect, useRef, useState } from "react";
import { bindIdSelector } from "./bindIdSelector.js";

function formatPrediction(data) {
  const line = (label, value) => `${label}: ${Number(value).toFixed(2)}`;
  if (data.error) return data.error;
  return [
    data.title,
    `genre: ${data.genre || "none"}`,
    `year: ${data.year}`,
    line("user_mean", data.user_mean),
    line("movie_mean", data.movie_mean),
    line("user_all_genres", data.user_all_genres),
    line("user_director", data.user_director),
    line("user_actors", data.user_actors),
    line("user_decade", data.user_decade),
    line("user_tags", data.user_tags),
    line("log_movie_count", data.log_movie_count),
    `${Number(data.predicted_stars).toFixed(2)} stars -> ${data.decision}`,
  ].join("\n");
}

function formatSuggestion(movie) {
  const genre = movie.genre || "none";
  const score = Number(movie.score).toFixed(1);
  const rated = movie.already_rated ? " already rated" : "";
  return `${movie.title}, ${movie.year}, ${genre}, ${score}${rated}`;
}

export default function App() {
  const userRef = useRef(null);
  const movieRef = useRef(null);
  const [output, setOutput] = useState("");
  const [suggestions, setSuggestions] = useState([]);
  const [suggestionMessage, setSuggestionMessage] = useState("");

  useEffect(() => {
    let unbindUser = () => {};
    let unbindMovie = () => {};
    let cancelled = false;

    fetch("/api/ids")
      .then((response) => response.json())
      .then((data) => {
        if (cancelled) return;
        unbindUser = bindIdSelector(userRef.current, data.user_ids || []);
        unbindMovie = bindIdSelector(movieRef.current, data.movie_ids || []);
      })
      .catch(() => {});

    return () => {
      cancelled = true;
      unbindUser();
      unbindMovie();
    };
  }, []);

  async function onSubmit(event) {
    event.preventDefault();
    try {
      const response = await fetch("/api/predict", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          user_id: userRef.current.value,
          movie_id: movieRef.current.value,
        }),
      });
      const data = await response.json();
      setOutput(formatPrediction(data));
    } catch {
      setOutput("Could not load the prediction.");
    }
  }

  async function onSuggest() {
    const userId = userRef.current.value.trim();
    if (!/^-?\d+$/.test(userId)) {
      setSuggestions([]);
      setSuggestionMessage("Enter a valid integer user_id");
      return;
    }
    try {
      const response = await fetch(`/api/suggestions?user_id=${encodeURIComponent(userId)}`);
      const data = await response.json();
      if (!response.ok || data.error) {
        setSuggestions([]);
        setSuggestionMessage(data.error || "Could not load the suggestions.");
        return;
      }
      setSuggestionMessage("");
      setSuggestions(data.suggestions || []);
    } catch {
      setSuggestions([]);
      setSuggestionMessage("Could not load the suggestions.");
    }
  }

  return (
    <>
      <h1>Settled</h1>
      <form id="predict-form" onSubmit={onSubmit}>
        <label>
          User ID: <input ref={userRef} type="number" id="user_id" defaultValue="2747" required />
        </label>{" "}
        <label>
          Movie ID: <input ref={movieRef} type="number" id="movie_id" defaultValue="3175" required />
        </label>{" "}
        <button type="submit">Predict</button>{" "}
        <button type="button" onClick={onSuggest}>Suggest</button>
      </form>
      <p id="prediction-output">{output}</p>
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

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
    line("user_genre_mean", data.user_genre_mean),
    `${Number(data.predicted_stars).toFixed(2)} stars -> ${data.decision}`,
  ].join("\n");
}

export default function App() {
  const userRef = useRef(null);
  const movieRef = useRef(null);
  const [output, setOutput] = useState("");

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

  return (
    <>
      <h1>Check Movie Recommendation</h1>
      <form id="predict-form" onSubmit={onSubmit}>
        <label>
          User ID: <input ref={userRef} type="number" id="user_id" defaultValue="2747" required />
        </label>{" "}
        <label>
          Movie ID: <input ref={movieRef} type="number" id="movie_id" defaultValue="3175" required />
        </label>{" "}
        <button type="submit">Predict</button>
      </form>
      <p id="prediction-output">{output}</p>
    </>
  );
}

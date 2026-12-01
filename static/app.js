"use strict";

const form = document.querySelector("#predict-form");
const output = document.querySelector("#prediction-output");

// Up and down move to the next existing id and wrap at the ends.
// A one-step change is the spinner; a typed id is kept when it exists.
function bindIdSelector(input, ids) {
  if (!ids.length) return;
  let current = ids.includes(Number(input.value)) ? Number(input.value) : ids[0];
  input.value = current;

  function move(direction) {
    const index = ids.indexOf(current);
    current = ids[(index + direction + ids.length) % ids.length];
    input.value = current;
  }

  input.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowUp" && event.key !== "ArrowDown") return;
    event.preventDefault();
    move(event.key === "ArrowUp" ? 1 : -1);
  });

  input.addEventListener("input", () => {
    const next = Number(input.value);
    if (ids.includes(next)) {
      current = next;
      return;
    }
    if (next === current + 1) move(1);
    else if (next === current - 1) move(-1);
  });

  input.addEventListener("change", () => {
    const next = Number(input.value);
    if (ids.includes(next)) {
      current = next;
      return;
    }
    current = ids.reduce((best, id) =>
      Math.abs(id - next) < Math.abs(best - next) ? id : best
    );
    input.value = current;
  });
}

fetch("/api/ids")
  .then((response) => response.json())
  .then((data) => {
    bindIdSelector(document.querySelector("#user_id"), data.user_ids || []);
    bindIdSelector(document.querySelector("#movie_id"), data.movie_ids || []);
  });

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const response = await fetch("/api/predict", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({
        user_id: document.querySelector("#user_id").value,
        movie_id: document.querySelector("#movie_id").value,
      }),
    });
    const data = await response.json();
    const line = (label, value) => `${label}: ${Number(value).toFixed(2)}`;
    output.textContent = data.error
      ? data.error
      : [
          data.title,
          `genre: ${data.genre || "none"}`,
          `year: ${data.year}`,
          line("user_mean", data.user_mean),
          line("movie_mean", data.movie_mean),
          line("user_genre_mean", data.user_genre_mean),
          `${Number(data.predicted_stars).toFixed(2)} stars -> ${data.decision}`,
        ].join("\n");
  } catch (_) {
    output.textContent = "Could not load the prediction.";
  }
});

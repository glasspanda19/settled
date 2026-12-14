import { useRef, useState } from "react";
import { api } from "./api";

function title(text) {
  return text.replace(/^(.+), (The|A|An)$/, "$2 $1");
}

function LogRating({ movie, onSaved }) {
  const [stars, rate] = useState(4),
    [message, say] = useState(""),
    [saving, busy] = useState(false);
  const pending = useRef(false);
  async function save() {
    if (pending.current) return;
    pending.current = true;
    busy(true);
    try {
      const data = await api("rate", {
        movie_id: movie.movie_id,
        rating: stars,
      });
      say("Saved " + data.rating + "★ for " + title(movie.title) + ".");
      onSaved();
    } catch (e) {
      say(e.message);
    } finally {
      pending.current = false;
      busy(false);
    }
  }
  return (
    <div className="panel winner">
      <p className="eyebrow">Tonight’s pick</p>
      <h2>{title(movie.title)}</h2>
      <p>After you watch, save a rating for this browser.</p>
      <div className="line">
        <label>
          Stars{" "}
          <select
            disabled={saving}
            value={stars}
            onChange={(e) => {
              rate(Number(e.target.value));
              say("");
            }}
          >
            {[1, 2, 3, 4, 5].map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
        <button disabled={saving} onClick={save} className="primary">
          {saving ? "Saving…" : "Save rating"}
        </button>
      </div>
      <span role="status">{message}</span>
    </div>
  );
}

export default function Shortlist({ result, room, send, back, busy, onSaved }) {
  const [votes, record] = useState({}),
    [voter, choose] = useState(0),
    [lock, pick] = useState(null);
  const my = room ? room.votes : votes[voter] || {};
  const total = (id) =>
    room
      ? room.totals[id]
      : Object.values(votes).reduce((sum, m) => sum + (m[id] || 0), 0);
  const cards = [...result.suggestions].sort(
    (a, b) => total(b.movie_id) - total(a.movie_id),
  );
  const locked = room ? room.locked : lock;
  const selected = cards.find((m) => m.movie_id === locked);
  const canEdit = !room || room.isHost;
  const localGroup = !room && cards[0]?.members.length > 1;
  function vote(movie_id, value) {
    const next = my[movie_id] === value ? 0 : value;
    if (room) send("vote", { movie_id, vote: next });
    else record({ ...votes, [voter]: { ...my, [movie_id]: next } });
  }
  return (
    <div className="stack" id="shortlist">
      {selected && (
        <LogRating key={locked} movie={selected} onSaved={onSaved} />
      )}
      <div className="section-title">
        <div>
          <h2>Tonight’s shortlist</h2>
          <p className="hint">
            Showing {cards.length} of {result.eligible} eligible films. Votes
            decide the order. Group fit breaks ties.
          </p>
        </div>
        {canEdit && (
          <button disabled={busy} onClick={back}>
            {room ? "Reopen survey" : "Edit survey"}
          </button>
        )}
      </div>
      {localGroup && !locked && (
        <label className="line">
          Voting as{" "}
          <select
            value={voter}
            onChange={(e) => choose(Number(e.target.value))}
          >
            {cards[0].members.map((p, i) => (
              <option key={i} value={i}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
      )}
      {canEdit && (
        <div className="decision">
          {selected ? (
            <button
              disabled={busy}
              onClick={() => (room ? send("unlock") : pick(null))}
            >
              Unlock voting
            </button>
          ) : (
            <button
              className="primary"
              disabled={busy}
              onClick={() =>
                room
                  ? send("lock", { movie_id: cards[0].movie_id })
                  : pick(cards[0].movie_id)
              }
            >
              Lock in {title(cards[0].title)}
            </button>
          )}
        </div>
      )}
      {!canEdit && !locked && (
        <p className="hint">
          Cast your votes. The host can lock in the leading film.
        </p>
      )}
      <ol className="cards">
        {cards.map((m, i) => {
          const id = m.movie_id;
          return (
            <li key={id} className="panel card">
              <div className="number">{String(i + 1).padStart(2, "0")}</div>
              <div className="film">
                <h3>{title(m.title)}</h3>
                <p className="hint">{[m.year, ...m.genres].join(" · ")}</p>
                {m.members.length > 1 && (
                  <div className="line estimates">
                    {m.members.map((p) => (
                      <span key={p.name}>
                        {p.name} · {p.stars.toFixed(1)}★
                      </span>
                    ))}
                  </div>
                )}
                {m.explanation.includes(" • ") && (
                  <p className="reason">
                    {m.explanation.split(" • ").slice(1).join(" / ")}
                  </p>
                )}
                {m.members.length > 1 && (
                  <p className="hint">
                    Average {m.group_average.toFixed(2)} · Lowest{" "}
                    {m.lowest.toFixed(2)}
                  </p>
                )}
                <div
                  className="line"
                  role="group"
                  aria-label={"Vote for " + title(m.title)}
                >
                  {!locked &&
                    [1, -1].map((x) => (
                      <button
                        key={x}
                        disabled={busy}
                        aria-pressed={my[id] === x}
                        onClick={() => vote(id, x)}
                      >
                        {x === 1 ? "Upvote" : "Downvote"}
                      </button>
                    ))}
                  <small>
                    Net votes {total(id) > 0 ? "+" : ""}
                    {total(id)}
                  </small>
                </div>
              </div>
              <div className="score">
                {m.group_stars.toFixed(1)}★
                <small>
                  {m.members.length > 1 ? "Group fit" : "Prediction"}
                </small>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

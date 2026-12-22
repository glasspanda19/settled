import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { filmLabel, filmTitle as title, identifyReleases } from "./filmTitle";

function LogRating({ movie, onSaved }) {
  const [stars, rate] = useState(4),
    [saved, setSaved] = useState(undefined),
    [attempt, retry] = useState(0),
    [message, say] = useState(""),
    [saving, busy] = useState(false);
  const pending = useRef(false);
  useEffect(() => {
    const controller = new AbortController();
    say("");
    api("rate/" + movie.movie_id, undefined, controller.signal)
      .then(({ rating }) => {
        if (controller.signal.aborted) return;
        setSaved(rating);
        rate(rating ?? 4);
      })
      .catch(() => {
        if (!controller.signal.aborted) say("Couldn’t load your rating.");
      });
    return () => controller.abort();
  }, [movie.movie_id, attempt]);

  async function save() {
    if (pending.current || saved === undefined || stars === saved) return;
    pending.current = true;
    busy(true);
    try {
      const data = await api("rate", {
        movie_id: movie.movie_id,
        rating: stars,
      });
      setSaved(data.rating);
      say("");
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
      <h2>{filmLabel(movie)}</h2>
      <p>After you watch, save a rating for this browser.</p>
      {saved === undefined ? (
        <div className="line">
          <span role="status">{message || "Loading your rating…"}</span>
          {message && (
            <button onClick={() => retry((x) => x + 1)}>Retry</button>
          )}
        </div>
      ) : (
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
          <button
            disabled={saving || stars === saved}
            onClick={save}
            className="primary"
          >
            {saving
              ? "Saving…"
              : saved === null
                ? "Save rating"
                : "Update rating"}
          </button>
        </div>
      )}
      {saved !== undefined && (
        <span role="status">
          {message ||
            (saved !== null &&
              "Saved " + saved + "★ for " + filmLabel(movie) + ".")}
        </span>
      )}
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
  const cards = identifyReleases(result.suggestions).sort(
    (a, b) => total(b.movie_id) - total(a.movie_id),
  );
  const locked = room ? room.locked : lock;
  const selected = cards.find((m) => m.movie_id === locked);
  const canEdit = !room || room.isHost;
  const localGroup = !room && cards[0]?.members.length > 1;
  const requestedFrom = useRef(null);
  const list = useRef(null);
  useEffect(() => {
    if (busy || requestedFrom.current == null) return;
    // Only move the viewer who requested more. Votes can change the display
    // order, so locate the appended film by ID after the cards render.
    const first = result.suggestions[requestedFrom.current];
    requestedFrom.current = null;
    if (!first) return;
    const index = cards.findIndex((m) => m.movie_id === first.movie_id);
    const card = list.current?.children[index];
    card?.focus({ preventScroll: true });
    card?.scrollIntoView({ block: "start" });
  }, [busy, result.suggestions, cards]);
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
            {`Showing ${cards.length} ${
              cards.length === 1 ? "film" : "films"
            }${
              result.eligible ? ` · ${result.eligible} matched every filter when voting began` : ""
            }. Votes decide the order. Ties keep the shortlist order.`}
          </p>
          {result.eligible === 0 ? (
            <p className="hint">
              No film matched every filter. These are near matches.
              {result.empty_reason && " " + result.empty_reason}
            </p>
          ) : cards.some((m) => m.relaxed) ? (
            <p className="hint">
              Some titles fall outside the original filters so the list can stay
              full.
            </p>
          ) : null}
          {!locked && room?.matches_without_directors > 0 && (
            <p className="hint">
              <strong>
                {room.matches_without_directors}{" "}
                {room.matches_without_directors === 1 ? "film" : "films"} would
                match without your auto-filled director filter.
              </strong>{" "}
              {room.isHost
                ? "Reopen the survey"
                : "Ask the host to reopen the survey"}
              , then select “Clear auto-filled directors” under Films you liked.
            </p>
          )}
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
      {room?.finalized && (
        <p role="status" className="hint">
          Someone left after the pick was locked. These scores and votes reflect
          the original group.
          {canEdit && " Reopen the survey to vote with the current group."}
        </p>
      )}
      {canEdit && !room?.finalized && (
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
              Lock in {filmLabel(cards[0])}
            </button>
          )}
        </div>
      )}
      {!canEdit && !locked && (
        <p className="hint">
          Cast your votes. The host can lock in the leading film.
        </p>
      )}
      <ol className="cards" ref={list}>
        {cards.map((m, i) => {
          const id = m.movie_id;
          const reasons = m.explanation.split(" • ").slice(1);
          if (m.relaxed_filters?.length)
            reasons[0] = "Near match · " + m.relaxed_filters.join(", ");
          return (
            <li key={id} className="panel card" tabIndex={-1}>
              <div className="number">{String(i + 1).padStart(2, "0")}</div>
              <div className="film">
                <h3>{title(m.title)}</h3>
                <p className="hint">
                  {[m.year, ...m.genres].join(" · ")}
                  {m.ambiguous_title && " · #" + id}
                </p>
                {m.members.length > 1 && (
                  <div className="line estimates">
                    {m.members.map((p) => (
                      <span key={p.name}>
                        {p.name} · {p.stars.toFixed(1)}★
                      </span>
                    ))}
                  </div>
                )}
                {reasons.length > 0 && <p className="reason">{reasons.join(" / ")}</p>}
                {m.members.length > 1 && (
                  <p className="hint">
                    Average {m.group_average.toFixed(2)} · Lowest{" "}
                    {m.lowest.toFixed(2)}
                  </p>
                )}
                <div
                  className="line"
                  role="group"
                  aria-label={"Vote for " + filmLabel(m)}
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
      {result.more && !locked && (
        <div className="line load-more">
          <button
            disabled={busy}
            onClick={() => {
              if (!room) return;
              requestedFrom.current = result.suggestions.length;
              send("more", { shown: result.suggestions.length });
            }}
          >
            Load more results
          </button>
        </div>
      )}
    </div>
  );
}

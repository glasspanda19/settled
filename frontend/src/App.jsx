import { useEffect, useRef, useState } from "react";
import Taste, { fresh, Period } from "./Taste";
import Shortlist from "./Shortlist";
import Room, { NameForm } from "./Room";
import { api } from "./api";

const code = new URLSearchParams(location.search).get("room");
const person = (id) => ({
  key: id,
  name: id === 1 ? "You" : "Person " + id,
  ...fresh(),
});

function Quick({ catalog, onSaved }) {
  const [members, set] = useState(() => [person(1)]),
    [index, choose] = useState(0),
    [reading, importing] = useState(false);
  const [error, report] = useState(""),
    [result, show] = useState(null),
    [busy, wait] = useState(false);
  const key = useRef(1);
  const current = members[index];
  function change(i, values) {
    show(null);
    report("");
    set((list) => list.map((p, n) => (n === i ? { ...p, ...values } : p)));
  }
  async function suggest() {
    wait(true);
    report("");
    show(null);
    try {
      const data = await api("suggestions", {
        ...members[0],
        group: members.slice(1),
      });
      show(data);
      if (data.suggestions.length) window.scrollTo(0, 0);
    } catch (e) {
      report(e.message);
    } finally {
      wait(false);
    }
  }
  if (result?.suggestions.length)
    return (
      <Shortlist
        result={result}
        onSaved={onSaved}
        back={() => {
          show(null);
          window.scrollTo(0, 0);
        }}
      />
    );
  return (
    <div className="stack">
      <fieldset className="stack" disabled={busy || reading}>
        <Period
          eras={catalog.eras}
          englishEras={catalog.english_eras}
          value={members[0]}
          change={(v) => change(0, v)}
        />
        <div className="line pager" role="group" aria-label="Viewers">
          {members.map((p, i) => (
            <button
              key={p.key}
              aria-pressed={i === index}
              onClick={() => choose(i)}
            >
              {p.name || "Viewer " + (i + 1)}
            </button>
          ))}
          {members.length < 12 && (
            <button
              className="add"
              onClick={() => {
                set([...members, person(++key.current)]);
                choose(members.length);
                report("");
                show(null);
              }}
            >
              + Add group member
            </button>
          )}
        </div>
        {members.length > 1 && (
          <div className="line">
            <input
              aria-label="Viewer name"
              placeholder="Display name"
              maxLength={24}
              value={current.name}
              onChange={(e) => change(index, { name: e.target.value })}
            />
            {index > 0 && (
              <button
                onClick={() => {
                  set(members.filter((_, i) => i !== index));
                  choose(0);
                  show(null);
                  report("");
                }}
              >
                Remove
              </button>
            )}
          </div>
        )}
        <Taste
          key={current.key}
          profile={current}
          genres={catalog.genres}
          anchors={catalog.anchors}
          change={(v) => change(index, v)}
          onBusy={importing}
        />
      </fieldset>
      <div className="dock">
        {error ? (
          <span role="alert">{error}</span>
        ) : result ? (
          <span role="status">
            No matches.{" "}
            {result.empty_reason || "Try a wider period or fewer requirements."}
          </span>
        ) : (
          <span>
            Up to 10 picks · {members.length}{" "}
            {members.length > 1 ? "viewers" : "viewer"}
          </span>
        )}
        <button
          className="primary"
          disabled={busy || reading}
          onClick={suggest}
        >
          {busy ? "Finding movies…" : reading ? "Matching…" : "Find movies"}
        </button>
      </div>
    </div>
  );
}

export default function App() {
  const [catalog, set] = useState(null),
    [error, note] = useState(""),
    [host, hosting] = useState(false),
    [busy, wait] = useState(false);
  const [refresh, retry] = useState(0);
  useEffect(() => {
    const c = new AbortController();
    api("genres", undefined, c.signal)
      .then(set)
      .catch((e) => {
        if (!c.signal.aborted) note(e.message);
      });
    return () => c.abort();
  }, [refresh]);
  async function create(name) {
    wait(true);
    note("");
    try {
      const next = await api("rooms", { name });
      location.assign("/?room=" + next.code);
    } catch (e) {
      note(e.message);
      wait(false);
    }
  }
  async function forget() {
    if (
      !window.confirm(
        "Forget saved preferences in this browser? Previous ratings remain in the movie totals.",
      )
    )
      return;
    try {
      await api("forget", {});
      location.reload();
    } catch (e) {
      note(e.message);
    }
  }
  const onSaved = () => set((prev) => ({ ...prev, returning: true }));
  return (
    <main>
      <header>
        <div className="section-title">
          <a className="brand" href="/" aria-label="Settled home">
            <svg
              width="32"
              height="32"
              viewBox="0 0 32 32"
              fill="none"
              aria-hidden="true"
            >
              <circle
                cx="15"
                cy="15"
                r="13"
                stroke="currentColor"
                strokeWidth="2.7"
              />
              <path d="M15 28H31" stroke="currentColor" strokeWidth="2.7" />
              {[
                [15, 8],
                [15, 22],
                [8, 15],
                [22, 15],
              ].map(([x, y]) => (
                <circle
                  key={x + "-" + y}
                  cx={x}
                  cy={y}
                  r="3.4"
                  fill="currentColor"
                />
              ))}
            </svg>
            Settled
          </a>
          {!code && catalog?.returning && (
            <button className="forget" onClick={forget}>
              Forget this profile
            </button>
          )}
        </div>
        {!code && (
          <>
            <h1>
              Movie night, <em>settled.</em>
            </h1>
            <p>Pick a film together. Every viewer gets a say.</p>
            <div
              role="group"
              aria-label="How to watch"
              className="segment switch"
            >
              <button
                aria-pressed={!host}
                onClick={() => {
                  hosting(false);
                  if (catalog) note("");
                }}
              >
                One device
              </button>
              <button
                aria-pressed={host}
                onClick={() => {
                  hosting(true);
                  if (catalog) note("");
                }}
              >
                Host a room
              </button>
            </div>
          </>
        )}
      </header>
      {error && (
        <p role="alert" className="alert">
          {error}{" "}
          {!catalog && (
            <button
              onClick={() => {
                note("");
                retry((x) => x + 1);
              }}
            >
              Retry
            </button>
          )}
        </p>
      )}
      {!catalog ? (
        !error && <p>Loading the catalog…</p>
      ) : code ? (
        <Room code={code} catalog={catalog} onSaved={onSaved} />
      ) : (
        <>
          {host && <NameForm busy={busy} submit={create} />}
          <div hidden={host}>
            <Quick catalog={catalog} onSaved={onSaved} />
          </div>
        </>
      )}
    </main>
  );
}

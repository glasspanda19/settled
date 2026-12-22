import { useEffect, useState } from "react";
import Room, { NameForm } from "./Room";
import { api } from "./api";

const code = new URLSearchParams(location.search).get("room");

export default function App() {
  const [catalog, setCatalog] = useState(null),
    [error, note] = useState(""),
    [busy, wait] = useState(false);
  const [refresh, retry] = useState(0);
  useEffect(() => {
    const c = new AbortController();
    api("genres", undefined, c.signal)
      .then(setCatalog)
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
  const onSaved = () => setCatalog((prev) => ({ ...prev, returning: true }));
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
        <NameForm busy={busy} submit={create} />
      )}
    </main>
  );
}

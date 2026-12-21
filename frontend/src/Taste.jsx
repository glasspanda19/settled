import { useEffect, useState, useRef } from "react";
import { api } from "./api";
import { parseRatings } from "./ratings";
const RATINGS = [
  { id: "loved", label: "Loved it" },
  { id: "liked", label: "Liked it" },
  { id: "meh", label: "Meh" },
  { id: "unseen", label: "Haven't seen" },
];
export function fresh() {
  return {
    top_genres: [],
    veto_genres: [],
    critic: "balanced",
    people: [],
    history: [],
    anchors: [],
    eras: [],
    english_only: false,
  };
}
function toggle(list, item) {
  return list.includes(item) ? list.filter((v) => v !== item) : [...list, item];
}

function People({ values, set }) {
  const [query, search] = useState(""),
    [list, results] = useState([]),
    [msg, note] = useState(""),
    [active, focus] = useState(0);
  const [retry, again] = useState(0);
  const menu = useRef(null);
  useEffect(() => {
    if (!list.length) return;
    // Keyboard focus stays in the input, so the browser does not scroll the option.
    menu.current.scrollIntoView({ block: "nearest" });
    menu.current.children[active]?.scrollIntoView({ block: "nearest" });
  }, [list, active]);
  useEffect(() => {
    const controller = new AbortController();
    const name = query.trim();
    results([]);
    focus(0);
    note("");
    if (name.length < 2) return;
    const timer = setTimeout(async () => {
      note("Searching…");
      try {
        const { people } = await api(
          "people?q=" + encodeURIComponent(name),
          undefined,
          controller.signal,
        );
        if (!controller.signal.aborted) {
          results(people);
          note(people.length ? "" : "No matches in the available credits.");
        }
      } catch {
        if (!controller.signal.aborted) note("Search failed.");
      }
    }, 220);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query, retry]);
  const select = (p) => {
    if (values.length >= 20) {
      note("Choose up to 20 favorites.");
      return;
    }
    if (!values.some((i) => i.name === p.name && i.kind === p.kind))
      set([...values, p]);
    search("");
  };
  return (
    <div
      className="search"
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) search("");
      }}
    >
      <label>
        Favorite actor or director
        <input
          placeholder="Search a name"
          value={query}
          autoComplete="off"
          role="combobox"
          aria-expanded={!!list.length}
          aria-controls="suggested-names"
          aria-autocomplete="list"
          aria-activedescendant={list.length ? "option-" + active : undefined}
          onChange={(e) => search(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") search("");
            if (e.key === "Enter") {
              e.preventDefault();
              if (list[active]) select(list[active]);
            }
            if (list.length && ["ArrowUp", "ArrowDown"].includes(e.key)) {
              e.preventDefault();
              focus(
                (active + list.length + (e.key === "ArrowDown" ? 1 : -1)) %
                  list.length,
              );
            }
          }}
        />
      </label>
      <div
        ref={menu}
        id="suggested-names"
        role="listbox"
        aria-label="People"
        hidden={!list.length}
        className="menu"
      >
        {list.map((p, i) => (
          <button
            key={p.name + p.kind}
            type="button"
            role="option"
            id={"option-" + i}
            aria-selected={i === active}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => select(p)}
          >
            {p.name} · {p.kind}
          </button>
        ))}
      </div>
      {msg && (
        <p role="status">
          {msg}{" "}
          {msg === "Search failed." && (
            <button onClick={() => again((n) => n + 1)}>Retry</button>
          )}
        </p>
      )}
      <div className="line">
        {values.map((p) => (
          <button
            type="button"
            key={p.kind + p.name}
            onClick={() => set(values.filter((x) => x !== p))}
          >
            {p.name} · {p.kind} ×
          </button>
        ))}
      </div>
    </div>
  );
}

function Import({ profile, change, onBusy, inRoom }) {
  const [message, note] = useState(""),
    file = useRef(null);
  async function load(event) {
    const selected = event.target.files?.[0];
    if (!selected) return;
    onBusy(true);
    note("Matching titles…");
    try {
      if (selected.size > 8 * 1024 * 1024)
        throw new Error("Choose a CSV under 8 MB.");
      const { history, invalid, source } = parseRatings(await selected.text());
      const { history: matched, report } = await api("import", { history });
      if (inRoom && matched.length > 2000)
        throw new Error(
          matched.length.toLocaleString() +
            " titles matched. Choose a smaller file with up to 2,000 matches for a room.",
        );
      const summary =
        source +
        " · " +
        report.matched +
        " matched · " +
        report.unmatched +
        " unmatched · " +
        report.duplicates +
        " duplicates · " +
        invalid +
        " invalid";
      if (!matched.length && profile.history.length) {
        note(summary + ". Kept your previous import.");
        return;
      }
      change({ history: matched, summary });
      note("");
    } catch (error) {
      note(
        error.message +
          (profile.history.length ? " Kept your previous import." : ""),
      );
    } finally {
      if (file.current) file.current.value = "";
      onBusy(false);
    }
  }
  return (
    <div className="import">
      <label>
        Import Letterboxd or IMDb ratings
        <input ref={file} type="file" accept=".csv,text/csv" onChange={load} />
      </label>
      <p className="hint">
        We check the year and match by IMDb ID when available, otherwise by
        title. IMDb’s “Your Rating” is divided by two. Your answers below take
        priority.
        {inRoom && " Rooms allow up to 2,000 matched films per person."}
      </p>
      {message && <p role="status">{message}</p>}
      {(profile.summary || profile.history.length > 0) && (
        <div className="line">
          <span role="status">
            {profile.summary || profile.history.length + " matched"}
          </span>
          <button
            onClick={() => {
              change({ history: [], summary: "" });
              note("");
            }}
          >
            Clear import
          </button>
        </div>
      )}
    </div>
  );
}

export function Period({ eras, englishEras, value, change }) {
  const supportsCountry = (id) => !englishEras || englishEras.includes(id);
  const canFilter = eras.some(
    (e) =>
      (!value.eras.length || value.eras.includes(e.id)) &&
      supportsCountry(e.id),
  );
  return (
    <section className="panel">
      <div className="section-title">
        <h2>Release period</h2>
        <small>For everyone</small>
      </div>
      <div className="line" role="group" aria-label="Release period">
        <button
          aria-pressed={!value.eras.length}
          onClick={() => change({ eras: [] })}
        >
          Any year
        </button>
        {eras.map((e) => (
          <button
            key={e.id}
            disabled={
              value.english_only &&
              !supportsCountry(e.id) &&
              !value.eras.includes(e.id)
            }
            aria-pressed={value.eras.includes(e.id)}
            onClick={() => change({ eras: toggle(value.eras, e.id) })}
          >
            {e.label}
          </button>
        ))}
      </div>
      <label className="country">
        <input
          type="checkbox"
          disabled={!canFilter && !value.english_only}
          checked={value.english_only}
          onChange={(e) => change({ english_only: e.target.checked })}
        />
        English-speaking countries only
      </label>
      {!canFilter ? (
        <p className="hint" role="status">
          No film in this period has a matching country on file. Choose another
          period to use this filter.
        </p>
      ) : value.english_only ? (
        <p className="hint">
          Movies with unknown country are excluded. Unavailable periods have no
          films with a matching country on file.
        </p>
      ) : null}
    </section>
  );
}

export default function Taste({
  profile,
  change,
  genres,
  anchors,
  onBusy,
  inRoom,
}) {
  const { veto_genres: veto, top_genres: want } = profile;
  const [kind, setKind] = useState("top_genres");
  const picking = kind === "top_genres",
    current = profile[kind],
    other = picking ? veto : want;
  return (
    <section className="panel">
      <h2>What would you watch?</h2>
      <div
        className="segment modes"
        role="group"
        aria-label="Choose a genre rule"
      >
        <button aria-pressed={picking} onClick={() => setKind("top_genres")}>
          Want · {want.length}/3
        </button>
        <button aria-pressed={!picking} onClick={() => setKind("veto_genres")}>
          Veto · {veto.length}/3
        </button>
      </div>
      <p className="hint">
        {picking
          ? "Each film must match at least one of your picks. Leave blank for any genre."
          : "These genres are off the list for everyone."}
      </p>
      <div
        className={"chips " + (picking ? "" : "veto")}
        role="group"
        aria-label={picking ? "Genres wanted" : "Genres vetoed"}
      >
        {genres.map((g) => (
          <button
            type="button"
            aria-pressed={current.includes(g)}
            key={g}
            disabled={
              other.includes(g) || (current.length >= 3 && !current.includes(g))
            }
            onClick={() => change({ [kind]: toggle(current, g) })}
          >
            {current.includes(g) ? (picking ? "✓ " : "− ") : ""}
            {g}
          </button>
        ))}
      </div>
      {other.length > 0 && (
        <p className="hint">
          {picking ? "Vetoed" : "Wanted"} · {other.join(", ")}. Switch tabs to
          edit.
        </p>
      )}
      <div className="critic">
        <h3>Your rating style</h3>
        <div className="segment" role="group" aria-label="Rating style">
          {Object.entries({
            easy: "Easy to please",
            balanced: "Balanced",
            tough: "Tough critic",
          }).map(([id, label]) => (
            <button
              key={id}
              aria-pressed={profile.critic === id}
              onClick={() => change({ critic: id })}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <details>
        <summary>
          People &amp; rating history <small>Optional</small>
        </summary>
        <p className="hint">
          When an eligible film features a favorite, we include at least one
          such film in the shortlist.
        </p>
        <People values={profile.people} set={(people) => change({ people })} />
        <Import
          profile={profile}
          change={change}
          onBusy={onBusy}
          inRoom={inRoom}
        />
      </details>
      <details>
        <summary>
          Rate familiar films{" "}
          <small>{profile.anchors.length || "Optional"}</small>
        </summary>
        <p className="hint">Films you’ve rated stay out of the shortlist.</p>
        {anchors.map((m) => (
          <div key={m.movie_id} className="anchor">
            <h3>{m.title}</h3>
            <div role="group" aria-label={m.title} className="line">
              {RATINGS.map((r) => (
                <button
                  key={r.id}
                  aria-pressed={
                    (profile.anchors.find((a) => a.movie_id === m.movie_id)
                      ?.rating || "unseen") === r.id
                  }
                  onClick={() => {
                    const anchors = profile.anchors.filter(
                      (a) => a.movie_id !== m.movie_id,
                    );
                    if (r.id !== "unseen")
                      anchors.push({ movie_id: m.movie_id, rating: r.id });
                    change({ anchors });
                  }}
                >
                  {r.label}
                </button>
              ))}
            </div>
          </div>
        ))}
      </details>
    </section>
  );
}

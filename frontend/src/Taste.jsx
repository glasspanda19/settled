import { useEffect, useState, useRef } from "react";
import { api } from "./api";
import { filmLabel, identifyReleases } from "./filmTitle";

export function fresh() {
  return {
    top_genres: [],
    veto_genres: [],
    people: [],
    tags: [],
    history: [],
    anchors: [],
    liked: [],
    year_min: null,
    year_max: null,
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
    const existing = values.find((i) => i.name === p.name && i.kind === p.kind);
    if (existing) {
      // Explicitly choosing a suggested person makes that choice manual.
      if (existing.autofilled)
        set(values.map((item) => (item === existing ? p : item)));
    } else if (values.length >= 20) {
      note("Choose up to 20 favorites.");
      return;
    } else {
      set([...values, p]);
    }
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
            onClick={() => set(values.filter((x) => x !== p), p)}
          >
            {p.name} · {p.kind} ×
          </button>
        ))}
      </div>
    </div>
  );
}

function Tags({ values, set }) {
  const [query, search] = useState(""),
    [list, results] = useState([]),
    [msg, note] = useState(""),
    [active, focus] = useState(0);
  const [retry, again] = useState(0);
  const menu = useRef(null);
  useEffect(() => {
    if (!list.length) return;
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
        const { tags } = await api(
          "tags?q=" + encodeURIComponent(name),
          undefined,
          controller.signal,
        );
        if (!controller.signal.aborted) {
          results(tags);
          note(tags.length ? "" : "No matches in the available tags.");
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
  const select = (tag) => {
    if (values.includes(tag)) {
      // Selecting an existing suggestion also confirms the current choices.
      set(values);
    } else if (values.length >= 20) {
      note("Choose up to 20 tags.");
      return;
    } else {
      set([...values, tag]);
    }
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
        Tags
        <input
          placeholder="Search a tag"
          value={query}
          autoComplete="off"
          role="combobox"
          aria-expanded={!!list.length}
          aria-controls="suggested-tags"
          aria-autocomplete="list"
          aria-activedescendant={list.length ? "tag-" + active : undefined}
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
        id="suggested-tags"
        role="listbox"
        aria-label="Tags"
        hidden={!list.length}
        className="menu"
      >
        {list.map((tag, i) => (
          <button
            key={tag}
            type="button"
            role="option"
            id={"tag-" + i}
            aria-selected={i === active}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => select(tag)}
          >
            {tag}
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
        {values.map((tag) => (
          <button
            type="button"
            key={tag}
            onClick={() => set(values.filter((item) => item !== tag))}
          >
            {tag} ×
          </button>
        ))}
      </div>
    </div>
  );
}

function sameList(left, right) {
  const a = left || [];
  const b = right || [];
  return a.length === b.length && a.every((item, i) => item === b[i]);
}

function samePeople(left, right) {
  const a = left || [];
  const b = right || [];
  return (
    a.length === b.length &&
    a.every(
      (person, i) =>
        person.name === b[i]?.name &&
        person.kind === b[i]?.kind &&
        person.autofilled === b[i]?.autofilled,
    )
  );
}

function sharedNames(films, key) {
  if (films.length < 2) return [];
  const counts = new Map();
  for (const film of films) {
    const seen = new Set();
    for (const raw of film[key] || []) {
      const name = String(raw || "").trim();
      if (!name || seen.has(name)) continue;
      seen.add(name);
      const current = counts.get(name) || { count: 0, order: counts.size };
      counts.set(name, { count: current.count + 1, order: current.order });
    }
  }
  return [...counts.entries()]
    .filter(([, info]) => info.count >= 2)
    .sort((a, b) => b[1].count - a[1].count || a[1].order - b[1].order)
    .map(([name]) => name);
}

function suggestedActors(films, profile) {
  return sharedNames(films, "actors").filter(
    (name) => !profile.dismissed_actors?.includes(name),
  );
}

function suggestionsFrom(films, eras, profile) {
  const genres = new Map();
  const directors = [];
  let earliest = null;
  let latest = null;
  let seen = 0;
  for (const film of films) {
    for (const genre of film.genres || []) {
      const current = genres.get(genre) || { count: 0, order: seen };
      genres.set(genre, { count: current.count + 1, order: current.order });
      seen += 1;
    }
    if (
      !profile.skip_auto_directors &&
      film.director &&
      !profile.dismissed_directors?.includes(film.director) &&
      !directors.includes(film.director)
    )
      directors.push(film.director);
    if (film.year) {
      earliest = earliest == null ? film.year : Math.min(earliest, film.year);
      latest = latest == null ? film.year : Math.max(latest, film.year);
    }
  }
  const top_genres = [...genres.entries()]
    .sort((a, b) => b[1].count - a[1].count || a[1].order - b[1].order)
    .slice(0, 3)
    .map(([genre]) => genre);
  const people = directors.slice(0, 20).map((name) => ({
    name,
    kind: "director",
    autofilled: true,
  }));
  for (const name of suggestedActors(films, profile)) {
    if (people.length >= 20) break;
    if (!people.some((person) => person.name === name && person.kind === "actor"))
      people.push({ name, kind: "actor", autofilled: true });
  }
  const tags = sharedNames(films, "tags").slice(0, 20);
  let year_min = null;
  let year_max = null;
  let eraIds = [];
  if (eras?.length && earliest != null) {
    const [start, end] = [
      eraIndex(eras, earliest, 0),
      eraIndex(eras, latest, eras.length - 1),
    ];
    const any = start === 0 && end === eras.length - 1;
    year_min = any ? null : eras[start].start;
    year_max = any ? null : eras[end].end;
    eraIds = any ? [] : eras.slice(start, end + 1).map((era) => era.id);
  }
  return { top_genres, people, tags, year_min, year_max, eras: eraIds };
}

function autoDirector(person) {
  return person.kind === "director" && person.autofilled === true;
}

function applyLiked(profile, liked, eras, host) {
  const previous = suggestionsFrom(profile.liked || [], eras, profile);
  const next = suggestionsFrom(liked, eras, profile);
  const values = { liked: identifyReleases(liked) };
  const genres = profile.top_genres || [];
  const allowed = (genre) => !(profile.veto_genres || []).includes(genre);
  if (
    !profile.manual_genres &&
    (!genres.length ||
      sameList(genres.filter(allowed), previous.top_genres.filter(allowed)))
  ) {
    values.top_genres = next.top_genres.filter(allowed);
  }
  if (!profile.people?.length || samePeople(profile.people, previous.people)) {
    values.people = next.people;
  } else {
    // A manual choice can have the same name as a shared credit. Only
    // discard suggestions that lost their source when the liked films changed.
    values.people = profile.people.filter(
      (p) =>
        !p.autofilled ||
        next.people.some((q) => q.kind === p.kind && q.name === p.name),
    );
  }
  if (!liked.length) {
    values.skip_auto_directors = false;
    values.dismissed_actors = [];
    values.dismissed_directors = [];
  }
  if (
    !profile.manual_tags &&
    (!profile.tags?.length || sameList(profile.tags, previous.tags))
  )
    values.tags = next.tags;
  if (
    host &&
    !profile.manual_period &&
    ((profile.year_min == null && profile.year_max == null) ||
      (profile.year_min === previous.year_min &&
        profile.year_max === previous.year_max))
  ) {
    values.year_min = next.year_min;
    values.year_max = next.year_max;
    values.eras = next.eras;
  }
  return values;
}

export function LikedFilms({ profile, change, eras, host }) {
  const [query, search] = useState(""),
    [list, results] = useState([]),
    [msg, note] = useState(""),
    [active, focus] = useState(0);
  const [retry, again] = useState(0);
  const menu = useRef(null);
  const clearDirectors = useRef(null);
  const liked = profile?.liked || [];
  const actors = suggestedActors(liked, profile);
  const tags = sharedNames(liked, "tags");
  const directors = (profile.people || []).filter(autoDirector).map((p) => p.name);
  useEffect(() => {
    if (!list.length) return;
    menu.current.scrollIntoView({ block: "nearest" });
    menu.current.children[active]?.scrollIntoView({ block: "nearest" });
  }, [list, active]);
  useEffect(() => {
    const controller = new AbortController();
    const name = query.trim();
    results([]);
    focus(0);
    note("");
    if (!name) return;
    const timer = setTimeout(async () => {
      note("Searching…");
      try {
        const { movies } = await api(
          "movies?q=" + encodeURIComponent(name),
          undefined,
          controller.signal,
        );
        if (!controller.signal.aborted) {
          results(identifyReleases(movies));
          note(movies.length ? "" : "No films match that title.");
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
  const select = (film) => {
    if (liked.length >= 20) {
      note("Choose up to 20 films.");
      return;
    }
    if (!liked.some((item) => item.movie_id === film.movie_id)) {
      change(applyLiked(profile, [...liked, film], eras, host));
      // Keep the new filter visible above the sticky submit bar on phones.
      requestAnimationFrame(() =>
        clearDirectors.current?.scrollIntoView({ block: "nearest" }),
      );
    }
    search("");
  };
  return (
    <section className="panel">
      <div className="section-title">
        <h2>Films you liked</h2>
        <small>Optional</small>
      </div>
      <p className="hint">
        {host
          ? "Pick films to suggest genres, a release period and directors. Two or more films can also suggest shared actors and tags."
          : "Pick films to suggest genres and directors. Two or more films can also suggest shared actors and tags."}
      </p>
      <div
        className="search"
        onBlur={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget)) search("");
        }}
      >
        <label>
          Film title
          <input
            placeholder="Search a film"
            value={query}
            autoComplete="off"
            role="combobox"
            aria-expanded={!!list.length}
            aria-controls="suggested-films"
            aria-autocomplete="list"
            aria-activedescendant={list.length ? "film-" + active : undefined}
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
          id="suggested-films"
          role="listbox"
          aria-label="Films"
          hidden={!list.length}
          className="menu"
        >
          {list.map((film, i) => (
            <button
              key={film.movie_id}
              type="button"
              role="option"
              id={"film-" + i}
              aria-selected={i === active}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => select(film)}
            >
              {filmLabel(film)}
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
        {actors.length || tags.length ? (
          <p className="hint">
            Shared from these films
            {actors.length ? " · actors " + actors.join(", ") : ""}
            {tags.length ? " · tags " + tags.join(", ") : ""}.
          </p>
        ) : null}
        <div className="line">
          {liked.map((film) => (
            <button
              type="button"
              key={film.movie_id}
              onClick={() =>
                change(
                  applyLiked(
                    profile,
                    liked.filter((item) => item.movie_id !== film.movie_id),
                    eras,
                    host,
                  ),
                )
              }
            >
              {filmLabel(film)} ×
            </button>
          ))}
        </div>
      </div>
      {directors.length > 0 && (
        <div className="line director-filter">
          <span className="hint">
            {directors.length !== profile.people.length
              ? "Clear these directors to keep only your other picks"
              : directors.length === 1
                ? "Exact matches must have this director"
                : "Exact matches must have one of these directors"}{" "}
            · <strong>{directors.join(", ")}</strong>
          </span>
          <button
            ref={clearDirectors}
            type="button"
            onClick={() =>
              change({
                people: profile.people.filter((p) => !autoDirector(p)),
                skip_auto_directors: true,
              })
            }
          >
            Clear auto-filled directors
          </button>
        </div>
      )}
      {profile.skip_auto_directors && liked.length > 0 && (
        <p role="status" className="hint">
          Director autofill is off. Your liked films still influence ranking.
        </p>
      )}
    </section>
  );
}

function eraIndex(eras, year, fallback) {
  const index = eras.findIndex((era) => year >= era.start && year <= era.end);
  return index < 0 ? fallback : index;
}

function selectedEras(eras, settings) {
  if (!eras?.length) return [0, 0];
  if (settings?.year_min == null && settings?.year_max == null)
    return [0, eras.length - 1];
  return [
    eraIndex(eras, settings.year_min ?? eras[0].start, 0),
    eraIndex(eras, settings.year_max ?? eras[eras.length - 1].end, eras.length - 1),
  ];
}

export function periodLabel(settings, eras) {
  if (!eras?.length) return "Any era";
  const [start, end] = selectedEras(eras, settings);
  if (start === 0 && end === eras.length - 1) return "Any era";
  return start === end
    ? eras[start].label
    : eras[start].label + " – " + eras[end].label;
}

function periodYears(eras, start, end) {
  if (start === 0 && end === eras.length - 1) return "Silent Era through Modern";
  if (start === end) return eras[start].years;
  const left = start === 0 ? "Before 1927" : String(eras[start].start);
  const right = end === eras.length - 1 ? "present" : String(eras[end].end);
  return left + "–" + right;
}

export function Period({ eras, value, change }) {
  const last = eras.length - 1;
  const [start, end] = selectedEras(eras, value);
  // Keep the same physical thumb under the pointer as it crosses its peer.
  // The submitted bounds and visible range always stay in chronological order.
  const [crossed, setCrossed] = useState(false);
  const [first, second] = crossed ? [end, start] : [start, end];
  const span = Math.max(last, 1);
  const left = (start / span) * 100;
  const right = (end / span) * 100;
  function setRange(nextStart, nextEnd) {
    setCrossed(nextStart > nextEnd);
    const from = Math.min(nextStart, nextEnd);
    const to = Math.max(nextStart, nextEnd);
    const any = from === 0 && to === last;
    change({
      manual_period: true,
      eras: any ? [] : eras.slice(from, to + 1).map((era) => era.id),
      year_min: any ? null : eras[from].start,
      year_max: any ? null : eras[to].end,
    });
  }
  return (
    <section className="panel">
      <div className="section-title">
        <h2>Release period</h2>
        <small>For everyone</small>
      </div>
      <p className="range-value" aria-live="polite">
        {periodLabel(value, eras)}
      </p>
      <p className="hint">{periodYears(eras, start, end)}</p>
      {start === end && <p className="hint">{eras[start].description}</p>}
      <div
        className="range"
        onPointerUp={() => setCrossed(false)}
        onPointerCancel={() => setCrossed(false)}
        onBlur={() => setCrossed(false)}
      >
        <div className="range-track" aria-hidden="true">
          <div
            className="range-fill"
            style={{ left: left + "%", width: right - left + "%" }}
          />
        </div>
        <input
          type="range"
          min={0}
          max={last}
          step={1}
          value={first}
          aria-label={crossed ? "End era" : "Start era"}
          aria-valuemin={0}
          aria-valuemax={last}
          aria-valuenow={first}
          aria-valuetext={eras[first].label}
          onChange={(e) => setRange(Number(e.target.value), second)}
        />
        <input
          type="range"
          min={0}
          max={last}
          step={1}
          value={second}
          aria-label={crossed ? "Start era" : "End era"}
          aria-valuemin={0}
          aria-valuemax={last}
          aria-valuenow={second}
          aria-valuetext={eras[second].label}
          onChange={(e) => setRange(first, Number(e.target.value))}
        />
      </div>
      <div className="range-ends">
        <span>{eras[0].label}</span>
        <span>{eras[last].label}</span>
      </div>
    </section>
  );
}

export default function Taste({ profile, change, genres }) {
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
          ? "Exact matches include at least one of your picks. Leave blank for any genre."
          : "Exact matches exclude these genres for everyone. If there are too few options, a near match may include a vetoed genre."}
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
            onClick={() =>
              change(
                picking
                  ? { top_genres: toggle(current, g), manual_genres: true }
                  : { veto_genres: toggle(current, g) },
              )
            }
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
      <details>
        <summary>
          People &amp; tags <small>Optional</small>
        </summary>
        <p className="hint">
          Exact matches include at least one of your selected actors or
          directors. Tags help rank films when you have liked films or ratings.
        </p>
        <People
          values={profile.people}
          set={(people, removed) => {
            const dismissed = new Set(profile.dismissed_actors || []);
            const directors = new Set(profile.dismissed_directors || []);
            if (
              removed?.kind === "director" &&
              profile.liked?.some((film) => film.director === removed.name)
            )
              directors.add(removed.name);
            if (
              removed?.kind === "actor" &&
              (removed.autofilled ||
                sharedNames(profile.liked || [], "actors").includes(removed.name))
            )
              dismissed.add(removed.name);
            for (const p of people) {
              if (p.kind === "actor") dismissed.delete(p.name);
              if (p.kind === "director") directors.delete(p.name);
            }
            change({
              people,
              dismissed_actors: [...dismissed].slice(-20 * 12),
              dismissed_directors: [...directors].slice(-20),
              skip_auto_directors:
                profile.skip_auto_directors ||
                (profile.people.some(autoDirector) && !people.some(autoDirector)),
            });
          }}
        />
        <Tags
          values={profile.tags || []}
          set={(tags) => change({ tags, manual_tags: true })}
        />
      </details>
    </section>
  );
}

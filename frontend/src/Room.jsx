import { useEffect, useRef, useState } from "react";
import { QRCodeSVG } from "qrcode.react";
import { api } from "./api";
import Taste, { fresh, LikedFilms, Period, periodLabel } from "./Taste";
import Shortlist from "./Shortlist";

function Invite({ code }) {
  const url = location.origin + "/?room=" + code;
  const [notice, set] = useState("");
  const link = useRef(null);
  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      set("Link copied");
    } catch {
      link.current.select();
      set("Select Copy to share the highlighted link.");
    }
  }
  return (
    <div className="invite panel">
      <QRCodeSVG
        value={url}
        size={104}
        marginSize={3}
        title="Scan to join this room"
      />
      <div>
        <h2>Invite your group</h2>
        <p className="hint">
          Open this link on another device. The room lasts 24 hours.
        </p>
        <div className="line">
          <input
            readOnly
            ref={link}
            aria-label="Invitation link"
            value={url}
            onClick={(e) => e.target.select()}
          />
          <button onClick={copy}>Copy link</button>
        </div>
        <span role="status">{notice}</span>
        {["localhost", "127.0.0.1"].includes(location.hostname) && (
          <p className="hint">
            For phones, open Settled via this computer’s Wi-Fi IP first.
            Localhost links only work on this computer.
          </p>
        )}
      </div>
    </div>
  );
}

export function NameForm({ host, submit, busy }) {
  const [name, set] = useState("");
  return (
    <form
      className="panel namebox"
      onSubmit={(e) => {
        e.preventDefault();
        submit(name.trim());
      }}
    >
      <h2>{host ? "Join " + host + "’s room" : "Host a movie night"}</h2>
      <p className="hint">
        {host
          ? "The group sees your name, predicted stars and match reasons. Your liked films stay out of the shared view."
          : "Get a link and QR code so everyone can answer and vote on their own device."}
      </p>
      <label>
        Your name
        <input
          required
          maxLength={24}
          value={name}
          onChange={(e) => set(e.target.value)}
          placeholder="Display name"
        />
      </label>
      <button className="primary" disabled={!name.trim() || busy}>
        {host ? "Join room" : "Create room"}
      </button>
    </form>
  );
}

export default function Room({ code, catalog, onSaved }) {
  const [room, setRoom] = useState(null),
    [error, report] = useState(""),
    [sync, offline] = useState(""),
    [profile, draft] = useState(null),
    [busy, setBusy] = useState(false);
  const current = useRef(null),
    pending = useRef(false),
    uncertainSubmit = useRef(false);
  function accept(next) {
    if (next.unchanged || current.current?.version > next.version) return;
    const submitted =
      next.joined && next.members.some((m) => m.id === next.me && m.ready);
    // A response can be lost even though the survey was saved. Only clear
    // that transport error when the room confirms this viewer's submission.
    if (uncertainSubmit.current && submitted) {
      uncertainSubmit.current = false;
      report("");
    }
    if (
      current.current &&
      !current.current.joined &&
      (next.joined ||
        current.current.phase !== next.phase ||
        current.current.full !== next.full)
    )
      report("");
    // A second tab in the same browser can submit on this viewer's behalf.
    // Keep local edits through unrelated updates from other members.
    if (!next.joined) draft(null);
    else if (
      !current.current?.joined ||
      submitted ||
      next.survey_version !== current.current.survey_version
    )
      draft(next.survey || fresh());
    if (current.current?.joined && current.current.phase !== next.phase)
      window.scrollTo(0, 0);
    current.current = next;
    setRoom(next);
  }
  useEffect(() => {
    let alive = true,
      timer;
    async function poll() {
      if (!alive) return;
      try {
        if (!pending.current) {
          const known = current.current?.joined
            ? "?version=" + current.current.version
            : "";
          const data = await api("rooms/" + code + known);
          if (alive) {
            accept(data);
            offline("");
          }
        }
      } catch (e) {
        if (alive) {
          if (e.status === 404) {
            setRoom(null);
            offline(e.message);
            return;
          }
          offline("Connection interrupted. Retrying…");
        }
      }
      if (alive) timer = setTimeout(poll, 2200);
    }
    poll();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [code]);
  async function send(action, values = {}) {
    if (pending.current) return;
    pending.current = true;
    uncertainSubmit.current = false;
    setBusy(true);
    report("");
    try {
      const next = await api("rooms/" + code, {
        action,
        round: current.current?.round,
        survey_version: ["submit", "edit"].includes(action)
          ? room?.survey_version
          : undefined,
        ...values,
      });
      if (next.closed || action === "leave") {
        location.assign("/");
        return;
      }
      accept(next);
      offline("");
      if (
        ["generate", "reopen", "lock", "join", "edit", "submit"].includes(
          action,
        )
      )
        window.scrollTo(0, 0);
    } catch (e) {
      uncertainSubmit.current = action === "submit" && (!e.status || e.status >= 500);
      report(e.message);
      window.scrollTo(0, 0);
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }
  const status = (
    <>
      {sync && (
        <p role="status" className="alert">
          {sync}
        </p>
      )}
      {error && (
        <p role="alert" className="alert">
          {error}
        </p>
      )}
    </>
  );
  if (!room)
    return (
      <>
        {status}
        {!sync && <p>Opening room…</p>}
        <a href="/">Back to Settled</a>
      </>
    );
  if (!room.joined) {
    const waiting =
      room.phase === "locked"
        ? "The group has already picked a movie."
        : room.phase === "vote"
          ? "Voting is underway."
          : room.full
            ? "This room is full."
            : "";
    return (
      <div className="stack">
        {status}
        {waiting ? (
          <section role="status" className="panel waiting">
            <h2>{room.host}’s room</h2>
            <p>
              {waiting}{" "}
              {room.phase === "survey"
                ? "You can join when a spot opens."
                : "Ask the host to reopen the survey."}
            </p>
            <p className="hint">This page updates automatically.</p>
          </section>
        ) : (
          <NameForm
            host={room.host}
            busy={busy}
            submit={(name) => send("join", { name })}
          />
        )}
        <a href="/">Back to Settled</a>
      </div>
    );
  }
  const me = room.members.find((m) => m.id === room.me);
  const ready = room.members.every((m) => m.ready);
  const editing = room.phase === "survey";
  const change = (values) => draft((prev) => ({ ...prev, ...values }));

  return (
    <div className="stack">
      <div className="section-title">
        <span className="eyebrow">
          {room.host}’s room · {room.count}{" "}
          {room.count === 1 ? "viewer" : "viewers"}
        </span>
        <button
          disabled={busy}
          onClick={() => {
            if (
              window.confirm(
                room.isHost
                  ? "Close this room for everyone?"
                  : room.phase === "vote"
                    ? "Leave this room? Voting will reset for everyone."
                    : "Leave this room?",
              )
            )
              send(room.isHost ? "close" : "leave");
          }}
        >
          {room.isHost ? "End room" : "Leave room"}
        </button>
      </div>
      {status}
      {editing ? (
        <>
          {room.eligible === 0 && (
            <p className="alert" role="status">
              No matches.{" "}
              {room.empty_reason || "Try a wider period or fewer requirements."}{" "}
              Select Edit answers to try again.
            </p>
          )}
          {room.isHost && <Invite code={code} />}
          <section className="panel">
            <h2>Who's in?</h2>
            {room.members.map((m) => (
              <div className="member" key={m.id}>
                <b>
                  {m.name}
                  {m.id === room.me ? " (you)" : ""}
                </b>
                <div className="line">
                  <small>{m.ready ? "✓ Ready" : "Filling out survey"}</small>
                  {room.isHost && room.me !== m.id && (
                    <button
                      disabled={busy}
                      onClick={() => send("remove", { id: m.id })}
                    >
                      Remove
                    </button>
                  )}
                </div>
              </div>
            ))}
            {!room.isHost && (
              <p className="hint">
                Period ·{" "}
                {periodLabel(room.settings, catalog.eras)}
              </p>
            )}
          </section>
          <fieldset disabled={busy || me.ready} className="stack">
            <LikedFilms
              profile={profile || fresh()}
              change={change}
              eras={catalog.eras}
              host={room.isHost}
            />
            {room.isHost && (
              <Period
                eras={catalog.eras}
                value={profile || fresh()}
                change={change}
              />
            )}
            <Taste
              genres={catalog.genres}
              profile={profile}
              change={change}
            />
          </fieldset>
          <div className="dock">
            {!me.ready ? (
              <button
                className="primary"
                disabled={busy}
                onClick={() => send("submit", { survey: profile })}
              >
                Submit survey
              </button>
            ) : (
              <>
                <span role="status" className="ready">
                  ✓ Submitted{!room.isHost ? " · Waiting for host" : ""}
                </span>
                <button disabled={busy} onClick={() => send("edit")}>
                  Edit answers
                </button>
              </>
            )}
            {room.isHost && (
              <button
                className="primary"
                disabled={busy || !ready}
                onClick={() => send("generate")}
              >
                {!ready ? "Waiting for answers" : "Find movies"}
              </button>
            )}
          </div>
        </>
      ) : (
        <Shortlist
          result={room}
          room={room}
          send={send}
          busy={busy}
          onSaved={onSaved}
          back={() => {
            if (window.confirm("Reopen surveys and clear all votes?"))
              send("reopen");
          }}
        />
      )}
    </div>
  );
}

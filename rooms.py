"""Invite-only movie nights, one row and one serialized writer per room."""

import secrets

from flask import g, jsonify, request
from psycopg2.extras import Json

ROOM_CAPACITY = 12
ERA_RANGES = {
    "silent": (1870, 1926),
    "golden": (1927, 1959),
    "new_hollywood": (1960, 1979),
    "80s": (1980, 1989),
    "90s": (1990, 1999),
    "2000s": (2000, 2009),
    "2010s": (2010, 2019),
    "modern": (2020, 2100),
    "2020s": (2020, 2029),
    "older": (1870, 1989),
}
ERA_IDS = set(ERA_RANGES)


def shared_years(shared):
    year_min, year_max = shared.get("year_min"), shared.get("year_max")
    if year_min is not None or year_max is not None:
        return year_min, year_max
    ranges = [ERA_RANGES[era] for era in shared.get("eras") or [] if era in ERA_RANGES]
    if not ranges:
        return None, None
    return min(low for low, _ in ranges), max(high for _, high in ranges)


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def viewer_name(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 24:
        raise Problem("Enter a name with 1 to 24 characters.")
    return value.strip()


def validate_survey(raw):
    if not isinstance(raw, dict):
        raise Problem("Check the survey format.")

    def items(key, limit):
        values = raw.get(key, [])
        if not isinstance(values, list) or len(values) > limit:
            raise Problem(f"Check {key.replace('_', ' ')}. Limit: {limit}.")
        return values

    clean = {}
    for key, max_n in [("eras", 8), ("veto_genres", 3), ("top_genres", 3)]:
        values = items(key, max_n)
        if any(not isinstance(x, str) or not x.strip() or len(x) > 60 for x in values):
            raise Problem("Invalid selection.")
        clean[key] = list(dict.fromkeys(value.strip() for value in values))
    if set(clean["eras"]) - ERA_IDS:
        raise Problem("Choose a listed release period.")
    # A deliberate empty selection looks just like an untouched field.
    for key in ("manual_period", "manual_genres", "manual_tags"):
        if raw.get(key) is True:
            clean[key] = True
    for key in ("year_min", "year_max"):
        value = raw.get(key)
        if value is None:
            clean[key] = None
        elif type(value) is int and 1870 <= value <= 2100:
            clean[key] = value
        else:
            raise Problem("Choose a release year from the catalog.")
    if (
        clean["year_min"] is not None
        and clean["year_max"] is not None
        and clean["year_min"] > clean["year_max"]
    ):
        raise Problem("The start year must be on or before the end year.")
    if set(clean["veto_genres"]) & set(clean["top_genres"]):
        raise Problem("A genre cannot be both required and vetoed.")
    clean["tags"] = []
    for tag in items("tags", 20):
        if not isinstance(tag, str) or not tag.strip() or len(tag) > 80:
            raise Problem("Check the selected tags.")
        name = tag.strip()
        if name not in clean["tags"]:
            clean["tags"].append(name)
    clean["people"] = []
    for p in items("people", 20):
        if (
            not isinstance(p, dict)
            or p.get("kind") not in ("director", "actor")
            or not isinstance(p.get("name"), str)
            or not p["name"].strip()
            or len(p["name"]) > 160
        ):
            raise Problem("Choose an actor or director from the list.")
        person = {"name": p["name"], "kind": p["kind"]}
        if p.get("autofilled") is True:
            person["autofilled"] = True
        clean["people"].append(person)
    if raw.get("skip_auto_directors") is True:
        clean["skip_auto_directors"] = True
    # Each of 20 liked films can supply 12 actors and one director.
    for key, limit in (("dismissed_actors", 240), ("dismissed_directors", 20)):
        dismissed = items(key, limit)
        if any(
            not isinstance(n, str) or not n.strip() or len(n) > 160 for n in dismissed
        ):
            raise Problem("Check the dismissed names.")
        if dismissed:
            clean[key] = list(dict.fromkeys(n.strip() for n in dismissed))
    clean["anchors"] = []
    for a in items("anchors", 20):
        if (
            not isinstance(a, dict)
            or type(a.get("movie_id")) is not int
            or a.get("rating") not in ("loved", "liked", "meh", "unseen")
        ):
            raise Problem("Check your movie answers.")
        clean["anchors"].append(dict(movie_id=a["movie_id"], rating=a["rating"]))
    clean["liked"] = []
    seen_liked = set()
    for film in items("liked", 20):
        if not isinstance(film, dict) or type(film.get("movie_id")) is not int:
            raise Problem("Choose a film from the search list.")
        movie_id = film["movie_id"]
        if movie_id in seen_liked:
            continue
        seen_liked.add(movie_id)
        entry = {"movie_id": movie_id}
        if film.get("ambiguous_title") is True:
            entry["ambiguous_title"] = True
        if isinstance(film.get("title"), str) and film["title"].strip():
            entry["title"] = film["title"].strip()[:256]
        if type(film.get("year")) is int:
            entry["year"] = film["year"]
        if isinstance(film.get("genres"), list):
            entry["genres"] = [
                g.strip()
                for g in film["genres"]
                if isinstance(g, str) and g.strip()
            ][:8]
        if isinstance(film.get("director"), str) and film["director"].strip():
            entry["director"] = film["director"].strip()[:160]
        for key, limit, width in (("actors", 12, 160), ("tags", 12, 80)):
            if isinstance(film.get(key), list):
                names = []
                for value in film[key]:
                    if isinstance(value, str) and value.strip():
                        name = value.strip()[:width]
                        if name not in names:
                            names.append(name)
                    if len(names) >= limit:
                        break
                entry[key] = names
        clean["liked"].append(entry)
    clean["history"] = []
    for h in items("history", 20000):
        if (
            not isinstance(h, dict)
            or type(h.get("rating")) not in (int, float)
            or not 0.5 <= h["rating"] <= 5
            or (h["rating"] * 2) % 1
        ):
            raise Problem("Check the rating scale in your file.")
        if type(h.get("movie_id")) is int:
            clean["history"].append(dict(movie_id=h["movie_id"], rating=h["rating"]))
        elif isinstance(h.get("title"), str) and type(h.get("year")) is int:
            entry = {
                "title": h["title"][:256],
                "year": h["year"],
                "rating": h["rating"],
            }
            if "imdb_id" in h:
                entry["imdb_id"] = h["imdb_id"]
            clean["history"].append(entry)
        else:
            raise Problem("Check the title and year in your file.")
    return clean


def member(name):
    return dict(
        id=secrets.token_urlsafe(8),
        viewer=g.viewer,
        name=viewer_name(name),
        survey=None,
        ready=False,
        votes={},
    )


def totals(state):
    return {
        str(m["movie_id"]): sum(
            p["votes"].get(str(m["movie_id"]), 0) for p in state["members"]
        )
        for m in state["suggestions"]
    }


def public(code, state):
    people = state["members"]
    me = next((p for p in people if p["viewer"] == g.viewer), None)
    # No other member's session key, survey, CSV history or individual ballot is exposed.
    info = dict(
        code=code,
        host=people[0]["name"],
        phase=state["phase"],
        version=state["version"],
        joined=bool(me),
        count=len(people),
        full=len(people) >= ROOM_CAPACITY,
    )
    if me:
        info.update(
            isHost=me == people[0],
            me=me["id"],
            survey=me["survey"],
            survey_version=me.get("survey_version", 0),
            votes=me["votes"],
            members=[
                dict(name=p["name"], id=p["id"], ready=p["ready"]) for p in people
            ],
            suggestions=state["suggestions"],
            eligible=state.get("eligible"),
            more=bool(state.get("more")),
            locked=state["locked"],
            totals=state.get("final_totals") or totals(state),
            finalized="final_totals" in state,
            round=state["round"],
        )
        if info["eligible"] == 0:
            info["empty_reason"] = state.get("empty_reason")
            if state["phase"] == "vote":
                count = state.get("director_options", {}).get(me["id"])
                if count:
                    info["matches_without_directors"] = count
        shared = people[0]["survey"] or {}
        year_min, year_max = shared_years(shared)
        info["settings"] = dict(year_min=year_min, year_max=year_max)
    return jsonify(info)


def reopen(state):
    state.pop("final_totals", None)
    state.pop("director_options", None)
    state.pop("empty_reason", None)
    state.update(phase="survey", suggestions=[], locked=None, eligible=None, more=False)
    state["round"] += 1
    for person in state["members"]:
        person["votes"] = {}
        person["ready"] = False


def act(cur, state, data, recommend, guest_id):
    action = data.get("action")
    people = state["members"]
    me = next((p for p in people if p["viewer"] == g.viewer), None)
    if action == "join":
        if me:
            return
        if state["phase"] != "survey":
            raise Problem("The host needs to reopen the survey first.", 409)
        if len(people) >= ROOM_CAPACITY:
            raise Problem("The room is full.")
        new = member(data.get("name"))
        if any(p["name"].casefold() == new["name"].casefold() for p in people):
            raise Problem("Someone already uses that name. Try another.")
        people.append(new)
        state["eligible"] = None
        return
    if not me:
        raise Problem("Join the room first.", 403)
    if (
        action in ("remove", "generate", "lock", "unlock", "reopen", "close")
        and me != people[0]
    ):
        raise Problem("Only the host can do that.", 403)
    if data.get("round") != state["round"]:
        raise Problem("The room changed. Refresh and try again.", 409)
    phase = state["phase"]
    # Only this member's saved answers invalidate their other open tabs.
    revision = me.get("survey_version", 0)
    if action in ("submit", "edit") and phase == "survey":
        if data.get("survey_version", revision) != revision or (
            action == "submit" and me["ready"]
        ):
            raise Problem(
                "Answers changed in another tab. Review them before editing.", 409
            )
    if action == "close":
        return "delete"
    if action == "reopen":
        reopen(state)
    elif action == "leave":
        if me == people[0]:
            raise Problem("The host can end the room.")
        # Keep the original result after departure without retaining the
        # departing member's survey, browser identifier or individual ballot.
        if phase == "locked" and "final_totals" not in state:
            state["final_totals"] = totals(state)
        people.remove(me)
        if phase == "vote":
            reopen(state)
        elif phase == "survey":
            state["eligible"] = None
    elif action == "remove" and phase == "survey":
        target = next((p for p in people[1:] if p["id"] == data.get("id")), None)
        if not target:
            raise Problem("Member not found.")
        people.remove(target)
        state["eligible"] = None
    elif action == "edit" and phase == "survey":
        me["ready"] = False
        state["eligible"] = None
    elif action == "submit" and phase == "survey":
        survey = validate_survey(data.get("survey"))
        if any("movie_id" not in h for h in survey["history"]):
            raise Problem("Preview the import before submitting.")
        if len(survey["history"]) > 2000:
            raise Problem("Use up to 2,000 matched ratings in a shared room.")
        me["survey"] = survey
        me["survey_version"] = revision + 1
        me["ready"] = True
        state["eligible"] = None
    elif action == "generate" and phase == "survey":
        if not all(p["ready"] for p in people):
            raise Problem("Wait for everyone to submit their survey.", 409)
        work = [
            dict(
                id=p["id"], name=p["name"], survey=p["survey"],
                uid=guest_id(cur, p["viewer"]),
            )
            for p in people
        ]
        result = recommend(cur, work, people[0]["survey"])
        state.update(result)
        # A full list of near matches can hide a direct Want/Veto conflict.
        if result["eligible"] == 0 and result["suggestions"]:
            surveys = [p["survey"] for p in people]
            vetoes = {g for s in surveys for g in s.get("veto_genres", [])}
            if any(
                s.get("top_genres") and set(s["top_genres"]) <= vetoes for s in surveys
            ):
                state["empty_reason"] = (
                    "One viewer’s preferred genres were all vetoed. "
                    "The host can reopen the survey so the group can adjust a Want or Veto."
                )
        state["round"] += 1
        if result["suggestions"]:
            state["phase"] = "vote"
    elif action == "more" and phase == "vote":
        current = len(state["suggestions"])
        shown = data.get("shown", current)
        if type(shown) is not int or not 0 < shown <= current:
            raise Problem("Check the displayed film count.")
        if shown < current:
            # Another viewer already loaded this page while we waited for the lock.
            return "unchanged"
        if not state.get("more"):
            raise Problem("No more films to show.")
        work = [
            dict(
                id=p["id"], name=p["name"], survey=p["survey"],
                uid=guest_id(cur, p["viewer"]),
            )
            for p in people
        ]
        result = recommend(cur, work, people[0]["survey"], limit=current + 10)
        # Saving a rating after locking a film can change its rank. Keep the
        # current ballot intact and append only new films, in recommendation order.
        shown = {m["movie_id"] for m in state["suggestions"]}
        extra = [m for m in result["suggestions"] if m["movie_id"] not in shown]
        if not extra:
            raise Problem("No more films to show.")
        state["suggestions"].extend(extra[:10])
        state["more"] = result["more"]
    elif action == "vote" and phase == "vote":
        movie = str(data.get("movie_id"))
        vote = data.get("vote")
        if (
            type(vote) is not int
            or vote not in (-1, 0, 1)
            or movie not in totals(state)
        ):
            raise Problem("Choose a shortlisted movie and vote.")
        me["votes"][movie] = vote
    elif action == "lock" and phase == "vote":
        scores = totals(state)
        leader = max(scores, key=scores.get)
        if str(data.get("movie_id")) != leader:
            raise Problem("The lead changed. Check the top pick and try again.", 409)
        state.update(phase="locked", locked=int(leader))
        state["round"] += 1
    elif action == "unlock" and phase == "locked":
        if "final_totals" in state:
            raise Problem("The group changed. Reopen the survey to vote again.", 409)
        state.update(phase="vote", locked=None)
        state["round"] += 1
    else:
        raise Problem("That action is unavailable in this round.", 409)


def register_rooms(app, transaction, payload, recommend, guest_id):
    @app.post("/api/rooms")
    def create_room():
        state = dict(
            phase="survey",
            members=[member(payload().get("name"))],
            suggestions=[],
            locked=None,
            version=1,
            round=1,
        )
        code = secrets.token_urlsafe(16)
        with transaction() as cur:
            cur.execute("DELETE FROM watch_rooms WHERE expires_at<=now()")
            cur.execute(
                "INSERT INTO watch_rooms(code,state) VALUES(%s,%s)", (code, Json(state))
            )
        return public(code, state), 201

    @app.route("/api/rooms/<code>", methods=["GET", "POST"])
    def room(code):
        write = request.method == "POST"
        with transaction() as cur:
            statement = (
                "SELECT state FROM watch_rooms WHERE code=%s AND expires_at>now()"
            )
            cur.execute(statement + (" FOR UPDATE" if write else ""), (code,))
            row = cur.fetchone()
            if not row:
                raise Problem("This room has expired or was closed.", 404)
            state = row[0]
            if write:
                outcome = act(cur, state, payload(), recommend, guest_id)
                if outcome == "unchanged":
                    return public(code, state)
                if outcome == "delete":
                    cur.execute("DELETE FROM watch_rooms WHERE code=%s", (code,))
                    return jsonify(closed=True)
                state["version"] += 1
                cur.execute(
                    "UPDATE watch_rooms SET state=%s WHERE code=%s", (Json(state), code)
                )
            elif request.args.get("version") == str(state["version"]) and any(
                p["viewer"] == g.viewer for p in state["members"]
            ):
                return jsonify(unchanged=True)
        return public(code, state)

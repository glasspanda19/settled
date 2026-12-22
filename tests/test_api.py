"""Exercise the public API on an isolated sample database."""

import math
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import (
    app,
    apply_taste,
    catalog_index,
    group_score,
    predicted_stars,
    read_survey,
    resolve_history,
)
from model.rating_model import (
    ACTOR_EMPHASIS,
    DIRECTOR_EMPHASIS,
    emphasize,
    predict_rating,
    smooth_mean,
)
from tests.local_pg import ROOT, temporary_database


@pytest.fixture(scope="module")
def db():
    with temporary_database() as conn:
        with conn, conn.cursor() as cur:
            cur.execute((ROOT / "upgrade.sql").read_text())
            cur.execute(
                """UPDATE movies SET actors='Tim Allen|Sigourney Weaver',
                   country='USA', imdb_id='177789' WHERE movie_id=3175"""
            )
        yield conn


@pytest.fixture
def client(db):
    return app.test_client()


def suggest(client, **data):
    response = client.post("/api/suggestions", json=data)
    assert response.status_code == 200, response.json
    return response.json["suggestions"]


@pytest.mark.parametrize(
    "data,expected",
    [
        (dict(top_genres=["Comedy", "Horror"]), {3175, 3361, 3535, 1985}),
        (dict(top_genres=["Comedy"], group=[dict(top_genres=["Horror"])]), {3535}),
        (
            dict(top_genres=["Comedy"], group=[dict(veto_genres=["Horror"])]),
            {3175, 3361},
        ),
        (dict(top_genres=["Comedy"], group=[dict(veto_genres=["Comedy"])]), set()),
        (dict(year_min=2000, year_max=2009), {3535}),
        (dict(eras=["2000s"]), {3535}),
        (dict(year_min=2020, year_max=2023), set()),
        (dict(year_min=1990, year_max=1999, top_genres=["Comedy"]), {3175}),
        (dict(year_min=1990, year_max=2009, top_genres=["Comedy"]), {3175, 3535}),
        (
            dict(top_genres=["Horror"], anchors=[dict(movie_id=1985, rating="liked")]),
            {3535},
        ),
        (
            dict(
                top_genres=["Horror"],
                group=[dict(history=[dict(movie_id=3535, rating=0.5)])],
            ),
            {1985},
        ),
        (dict(top_genres=["Comedy"], user_id=2747), {3535, 3361}),
    ],
)
def test_eligibility(client, data, expected):
    response = client.post("/api/suggestions", json=data)
    assert response.status_code == 200, response.json
    result = response.json["suggestions"]
    ids = [m["movie_id"] for m in result]
    assert len(result) == 10
    assert response.json["eligible"] == len(expected)
    assert set(ids[: len(expected)]) == expected
    if expected:
        assert all(not m["relaxed"] for m in result[: len(expected)])
        assert all(m["relaxed"] for m in result[len(expected) :])
    else:
        assert all(m["relaxed"] for m in result)


def test_shortlist_fills_after_seen_matches(client):
    result = client.post(
        "/api/suggestions",
        json={
            "year_min": 2000,
            "year_max": 2009,
            "history": [{"movie_id": 3535, "rating": 4}],
        },
    ).json
    ids = [m["movie_id"] for m in result["suggestions"]]
    assert result["eligible"] == 0
    assert len(ids) == 10
    assert ids[-1] == 3535
    assert result["suggestions"][-1]["relaxed"]
    assert result["suggestions"][-1]["relaxed_filters"] == ["already seen"]
    assert all(m["relaxed_filters"] == ["release period"] for m in result["suggestions"][:-1])


@pytest.mark.parametrize(
    "data",
    [
        {"top_genres": ["Horror"], "veto_genres": ["Horror"]},
        {"eras": ["future"]},
        {"year_min": "soon"},
        {"year_min": 2000, "year_max": 1990},
        {"veto_genres": ["A", "B", "C", "D"]},
        {"group": [{"name": "You"}]},
        {"group": [{}] * 12},
        {"user_id": -2},
        {"history": [{"movie_id": 1, "rating": 6}]},
    ],
)
def test_invalid_survey(client, data):
    assert client.post("/api/suggestions", json=data).status_code == 400


def test_available_periods_and_familiar_films(client):
    catalog = client.get("/api/genres").json
    assert [era["id"] for era in catalog["eras"]] == [
        "silent",
        "golden",
        "new_hollywood",
        "80s",
        "90s",
        "2000s",
        "2010s",
        "modern",
    ]
    assert catalog["eras"][0]["label"] == "Silent Era"
    assert catalog["eras"][-1]["years"] == "2020–present"
    assert len(catalog["anchors"]) == 8
    assert {m["movie_id"] for m in catalog["anchors"]} <= set(
        client.get("/api/ids").json["movie_ids"]
    )


def test_movie_search_titles_and_literal_characters(client, db):
    rows = [
        ("Matrix, The", 1999),
        ("Beautiful Mind, A", 2001),
        ("Education, An", 2009),
        ("Incredibles, The (Alternate title)", 2004),
        ("100% Real", 1998),
        ("1000 Real", 1990),
        ("X_Y", 1988),
        ("XAY", 1989),
        (r"X\Y", 1987),
    ] + [(f"The Matrix sequel {i}", 2020) for i in range(10)]
    with db, db.cursor() as cur:
        cur.executemany(
            "INSERT INTO movies(movie_id,title,year,external_count) VALUES(%s,%s,%s,%s)",
            [(92000 + i, title, year, i) for i, (title, year) in enumerate(rows)],
        )

    def search(q):
        response = client.get("/api/movies", query_string={"q": q})
        assert response.status_code == 200
        return [r["movie_id"] for r in response.json["movies"]]

    try:
        for q in ["the Matrix", "   tHe    MATRIX ", "Matrix"]:
            ids = search(q)
            assert ids[0] == 92000
            assert len(set(ids)) == len(ids) == 8
        assert search("Matrix, The") == [92000]
        assert search("A Beautiful M") == [92001]
        assert search("An Education") == [92002]
        assert search("The Incredibles") == [92003]
        assert search("The Incredibles (Alternate title)") == [92003]
        assert search("100%") == [92004]
        assert search("X_") == [92006]
        assert search(r"X\Y") == [92008]
        assert search(" M ") == []
    finally:
        with db, db.cursor() as cur:
            cur.execute("DELETE FROM movies WHERE movie_id BETWEEN 92000 AND 92018")


def test_movie_search_parentheses_spaces_and_remakes(client, db):
    titles = [
        "Human Centipede II (Full Sequence), The",
        "Man Escaped, A (Un  condamné à mort)",
        "Good Job:  Stories of the FDNY, A",
        "Example (Part Two), The (Alternate title)",
        "LEGO House –\u00a0Home of the Brick",
    ] + ["Box, The"] * 10
    with db, db.cursor() as cur:
        cur.executemany(
            "INSERT INTO movies(movie_id,title,year) VALUES(%s,%s,%s)",
            [(93000 + i, title, 1990 + i) for i, title in enumerate(titles)],
        )

    def ids(query):
        res = client.get("/api/movies", query_string={"q": query})
        assert res.status_code == 200
        return {movie["movie_id"] for movie in res.json["movies"]}

    try:
        assert ids("The Human Centipede II (Full Sequence)") == {93000}
        assert ids("The Human Centipede II (Full") == {93000}
        assert ids("A Man Escaped (Un condamné à mort)") == {93001}
        assert ids("A Good Job: Stories of the FDNY") == {93002}
        assert ids("The Example (Part Two) (Alternate title)") == {93003}
        assert ids("LEGO House – Home of the Brick") == {93004}
        assert ids("The Box") == set(range(93005, 93015))
        assert len(ids("The Bo")) == 8
    finally:
        with db, db.cursor() as cur:
            cur.execute("DELETE FROM movies WHERE movie_id BETWEEN 93000 AND 93014")


def test_movie_search_separators_single_letters_and_years(client, db):
    rows = [
        ("WALL·E", 2008), ("Spider-Man", 2002), ("M", 1931), ("M", 1951),
        ("Lion King, The", 1994), ("The Lion King", 2019),
        ("Blade Runner 2049", 2017), ("Blade Runner", 1982), ("1984", 1984),
        ("Spider Man Returns", 2018), ("Spider-Man: Homecoming", 2017),
        ("Godzilla 2000 (Gojira ni-sen mireniamu)", 1999), ("Godzilla Returns", 2000),
        ("Schindler's List", 1993), ("Ocean’s Eleven", 2001),
        ("Misérables, Les", 2012), ("Pokémon: Detective Pikachu", 2019),
        ("Leon: The Professional", 1994), ("Mariachi, El", 1992),
    ]
    with db, db.cursor() as cur:
        cur.executemany(
            "INSERT INTO movies(movie_id,title,year) VALUES(%s,%s,%s)",
            [(94000 + i, title, year) for i, (title, year) in enumerate(rows)],
        )

    def search(q):
        response = client.get("/api/movies", query_string={"q": q})
        assert response.status_code == 200
        return [r["movie_id"] for r in response.json["movies"]]

    try:
        for q in ("WALL-E", "Wall E", "WALL·E", "WALL–E"):
            assert search(q) == [94000]
        assert search("Spider Man")[0] == 94001
        assert search("Spider Man Homecoming") == [94010]
        assert set(search(" m ")) == {94002, 94003}
        assert search("M (1931)") == [94002]
        for suffix in (" (1994)", "(1994)", "（1994）", " （ 1994 ）"):
            assert search("The Lion King" + suffix) == [94004]
        assert search("Schindler’s List") == [94013]
        assert search("Ocean's Eleven(2001)") == [94014]
        for q in ("Les Misérables", "Les Miserables", "Misérables, Les"):
            assert search(q + " (2012)") == [94015]
        assert search("Les Miserables (2019)") == []
        assert search("Pokemon Detective Pikachu") == [94016]
        assert search("Léon: The Professional") == [94017]
        assert search("El Mariachi") == [94018]
        assert search("The Lion King 2019") == [94005]
        assert search("The Lion King (2001)") == []
        assert search("Blade Runner 2049") == [94006]
        assert search("Blade Runner 2049 (2017)") == [94006]
        assert search("Godzilla 2000") == [94011]
        assert search("Godzilla (2000)") == [94012]
        assert search("1984") == [94008]
        assert search(" ") == search("%") == search("_") == []
    finally:
        with db, db.cursor() as cur:
            cur.execute("DELETE FROM movies WHERE movie_id BETWEEN 94000 AND 94018")


def test_people(client):
    person = {"name": "Sigourney Weaver", "kind": "actor"}
    assert person in client.get("/api/people?q=weaver").json["people"]
    assert not client.get("/api/people?q=w").json["people"]
    result = suggest(client, people=[person])
    assert [m["movie_id"] for m in result if "Weaver" in m["explanation"]] == [3175]


def test_favorite_slot_respects_hard_requirements(client, db):
    with db, db.cursor() as cur:
        cur.execute("""INSERT INTO movies(movie_id,title,year,genre,actors)
                       VALUES(90001,'Extra',2000,'Comedy','Someone Special')""")
        cur.execute(
            """UPDATE movies SET external_count=100,external_sum=50 WHERE movie_id=90001"""
        )
    try:
        people = [dict(name="Someone Special", kind="actor")]
        assert 90001 not in {m["movie_id"] for m in suggest(client)}
        picked = suggest(client, people=people)
        assert picked[0]["movie_id"] == 90001
        assert not picked[0]["relaxed"]
        assert 90001 not in {
            m["movie_id"]
            for m in suggest(client, people=people, veto_genres=["Comedy"])
        }
    finally:
        with db, db.cursor() as cur:
            cur.execute("DELETE FROM movies WHERE movie_id=90001")


def test_group_penalty():
    assert group_score([2.0]) == (2, 2, 2, False)
    assert group_score([3.0, 4.0]) == (3.5, 3, 3.5, False)
    assert group_score([2, 4]) == (3, 2, 2, True)


def test_dropped_controls_do_not_change_the_list(client):
    plain = suggest(client)
    assert suggest(client, english_only=True, critic="tough") == plain
    assert (
        client.post("/api/suggestions", json={"critic": "unknown"}).status_code
        == 200
    )


def test_preview_deduplicates_and_matches_articles(client):
    preview = client.post(
        "/api/import",
        json={
            "history": [
                dict(title="The Transformers: The Movie", year=1986, rating=2),
                dict(title="Transformers: The Movie, The", year=1986, rating=4.5),
                dict(title="Missing", year=2000, rating=4),
            ]
        },
    ).json
    assert preview == dict(
        history=[dict(movie_id=1205, rating=4.5)],
        report=dict(matched=1, duplicates=1, unmatched=1),
    )


def test_imdb_import_checks_year_id_and_fallback(client):
    movie = {"title": "Galaxy Quest", "year": 1999, "rating": 2, "imdb_id": "tt0177789"}
    preview = client.post(
        "/api/import",
        json={
            "history": [
                dict(movie, title="银河追缉令"),
                dict(movie, year=1998),
                dict(movie, imdb_id="tt9999999"),
                dict(movie, imdb_id=["invalid"]),
                dict(movie, rating=3.5),
                {
                    "title": "The Transformers: The Movie",
                    "year": 1986,
                    "rating": 4,
                    "imdb_id": "tt0092106",
                },
            ]
        },
    ).json
    assert preview["history"] == [
        {"movie_id": 3175, "rating": 3.5},
        {"movie_id": 1205, "rating": 4},
    ]
    assert preview["report"] == {"matched": 2, "unmatched": 3, "duplicates": 1}
    rated = suggest(
        client,
        year_min=1990,
        year_max=1999,
        top_genres=["Comedy"],
        history=[dict(movie, title="银河追缉令")],
    )
    assert len(rated) == 10
    assert rated[-1]["movie_id"] == 3175


def test_ambiguous_imdb_id_does_not_pick_a_title():
    catalog, by_id = catalog_index(
        [
            (1, "Alpha", 1995, None, None, None, None, "tt0001234"),
            (2, "Beta", 1995, None, None, None, None, "1234"),
        ]
    )
    matched, report = resolve_history(
        [{"title": "Alpha", "year": 1995, "rating": 5, "imdb_id": "tt0001234"}],
        catalog,
        by_id,
    )
    assert not matched and report["unmatched"] == 1


def test_anchor_overrides_import_once():
    profile = read_survey(
        dict(
            history=[dict(movie_id=4, rating=4.5)] * 2,
            anchors=[dict(movie_id=4, rating="meh")],
        )
    )
    apply_taste(
        profile,
        {4: {"Horror"}},
        catalog_index([(4, "Sample", 1995, None, "A|B", None, None)]),
    )
    assert profile["seeds"]["genres"] == {"Horror": (1, 2)}
    assert profile["seeds"]["actors"] == {"A": (1, 2), "B": (1, 2)}
    assert not profile["seeds"]["directors"]


def test_saved_rating_uses_same_browser_and_forget(client, db):
    assert client.get("/api/rate/3175").json == {"rating": None}
    for rating in [3, 5]:
        assert (
            client.post(
                "/api/rate", json=dict(movie_id=3175, rating=rating, user_id=2747)
            ).status_code
            == 200
        )
        assert client.get("/api/rate/3175").json == {"rating": rating}
        assert app.test_client().get("/api/rate/3175?user_id=2747").json == {
            "rating": None
        }
    assert client.get("/api/genres").json["returning"]
    mine = suggest(client)
    assert mine[-1]["movie_id"] == 3175
    assert 3175 in {m["movie_id"] for m in suggest(app.test_client())}
    with db, db.cursor() as cur:
        cur.execute(
            "SELECT rating,gender FROM ratings JOIN users USING(user_id) WHERE user_id<0 AND movie_id=3175"
        )
        assert cur.fetchall() == [(5, None)]
        cur.execute("SELECT rating FROM ratings WHERE user_id=2747 AND movie_id=3175")
        assert cur.fetchone() == (5,)
    client.post("/api/forget", json={})
    assert client.get("/api/rate/3175").json == {"rating": None}
    assert not client.get("/api/genres").json["returning"]
    assert 3175 in {m["movie_id"] for m in suggest(client)}


@pytest.mark.parametrize("stars", [0, 6, 3.5, True, None])
def test_invalid_rating(client, stars):
    assert (
        client.post("/api/rate", json=dict(movie_id=3175, rating=stars)).status_code
        == 400
    )


def test_room(client):
    host, guest = client, app.test_client()
    room = host.post("/api/rooms", json=dict(name="Host"))
    assert room.status_code == 201
    url = "/api/rooms/" + room.json["code"]
    assert not guest.get(url).json["joined"]

    def action(c, op, status=200, round=1, **fields):
        response = c.post(url, json=dict(action=op, round=round, **fields))
        assert response.status_code == status, response.json
        return response.json

    action(guest, "join", 400, name="Host")
    action(guest, "join", name="Guest")
    action(host, "submit", survey=dict(top_genres=["Comedy"]))
    action(host, "generate", 409)
    guest_survey = dict(history=[dict(movie_id=1985, rating=2.5)])
    action(guest, "submit", survey=guest_survey)
    action(guest, "edit")
    action(host, "generate", 409)
    action(guest, "submit", survey=guest_survey)
    action(guest, "generate", 403)
    shared = action(host, "generate")
    assert shared["phase"] == "vote" and shared["round"] == 2
    assert not shared["survey"]["history"] and all(
        "survey" not in p and "viewer" not in p for p in shared["members"]
    )
    assert host.get(url + "?version=" + str(shared["version"])).json == {
        "unchanged": True
    }
    assert guest.get(url).json["survey"]["history"] == guest_survey["history"]
    first, second = [m["movie_id"] for m in shared["suggestions"][:2]]

    def vote(c):
        return action(c, "vote", round=2, movie_id=second, vote=1)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(vote, [host, guest]))
    assert host.get(url).json["totals"][str(second)] == 2
    action(guest, "vote", round=2, movie_id=second, vote=0)
    assert host.get(url).json["votes"][str(second)] == 1
    action(guest, "lock", 403, round=2, movie_id=second)
    action(host, "lock", 409, round=2, movie_id=first)
    assert action(host, "lock", round=2, movie_id=second)["locked"] == second
    action(guest, "vote", 409, round=2, movie_id=first, vote=1)
    action(host, "unlock", round=3)
    opened = action(host, "reopen", round=4)
    assert (
        opened["phase"] == "survey"
        and not opened["votes"]
        and not opened["suggestions"]
    )
    assert all(not p["ready"] for p in opened["members"])
    assert guest.get(url).json["survey"]["history"] == guest_survey["history"]
    action(host, "submit", round=5, survey={"top_genres": ["Comedy"]})
    action(guest, "leave", round=5)
    assert not guest.get(url).json["joined"]
    assert host.get(url).json["members"][0]["ready"]
    action(host, "close", round=5)
    assert host.get(url).status_code == 404


@pytest.mark.parametrize(
    "auto,extra,other,expected",
    [
        (True, [], {}, 1),
        (False, [], {}, None),
        (True, [{"name": "Another", "kind": "actor"}], {}, None),
        (True, [], {"veto_genres": ["Action"]}, None),
        (True, [], {"people": [{"name": "Another", "kind": "director"}]}, None),
    ],
)
def test_director_hint_only_for_the_affected_viewer(client, auto, extra, other, expected):
    guest = app.test_client()
    url = "/api/rooms/" + client.post("/api/rooms", json={"name": "Host"}).json["code"]
    guest.post(url, json={"action": "join", "name": "Guest"})
    # Bad Boys is the only unseen 90s Action film after the period filter.
    host_survey = dict(year_min=1990, year_max=1999, **other)
    survey = dict(
        liked=[dict(movie_id=3175, director="Sample")],
        top_genres=["Action"],
        people=[dict(name="Sample", kind="director", autofilled=auto), *extra],
    )
    for viewer, answers in [(client, host_survey), (guest, survey)]:
        res = viewer.post(url, json=dict(action="submit", round=1, survey=answers))
        assert res.status_code == 200
    host = client.post(url, json=dict(action="generate", round=1)).json
    assert host["eligible"] == 0 and len(host["suggestions"]) == 10
    assert "matches_without_directors" not in host and "director_options" not in host
    assert guest.get(url).json.get("matches_without_directors") == expected
    opened = client.post(url, json=dict(action="reopen", round=2)).json
    assert opened["phase"] == "survey"
    assert "matches_without_directors" not in guest.get(url).json


def test_room_remembers_manual_period_and_actor_origin(client):
    url = "/api/rooms/" + client.post("/api/rooms", json={"name": "Host"}).json["code"]
    answers = {
        "manual_period": True,
        "manual_genres": True,
        "manual_tags": True,
        "dismissed_actors": ["Skipped"],
        "dismissed_directors": ["Another"],
        "people": [
            {"kind": "actor", "name": "Auto", "autofilled": True},
            {"kind": "actor", "name": "Manual"},
        ],
    }
    response = client.post(url, json=dict(action="submit", round=1, survey=answers))
    assert response.status_code == 200
    saved = client.get(url).json["survey"]
    assert saved["year_min"] is None and saved["year_max"] is None
    assert saved["manual_period"] is True
    assert saved["manual_genres"] is saved["manual_tags"] is True
    assert saved["people"] == answers["people"]
    assert saved["dismissed_actors"] == ["Skipped"]
    assert saved["dismissed_directors"] == ["Another"]


def test_stale_survey_cannot_replace_another_tabs_answers(client):
    url = "/api/rooms/" + client.post("/api/rooms", json={"name": "Host"}).json["code"]

    def submit(genre, version):
        return client.post(
            url,
            json=dict(
                action="submit", round=1, survey_version=version,
                survey={"top_genres": [genre]},
            ),
        )

    saved = submit("Comedy", 0)
    assert saved.status_code == 200
    assert submit("Action", 0).status_code == 409
    assert client.post(url, json=dict(action="edit", round=1)).status_code == 200
    assert submit("Action", 0).status_code == 409
    assert client.get(url).json["survey"]["top_genres"] == ["Comedy"]
    assert submit("Drama", saved.json["survey_version"]).status_code == 200


def test_room_checks_dismissed_actors(client):
    url = "/api/rooms/" + client.post("/api/rooms", json={"name": "Host"}).json["code"]
    for invalid in ("Skipped", [None], [" "], ["x" * 161], ["x"] * 241):
        survey = {"dismissed_actors": invalid}
        response = client.post(url, json=dict(action="submit", round=1, survey=survey))
        assert response.status_code == 400


def test_room_conflict_and_recovery(client):
    guest = app.test_client()
    url = "/api/rooms/" + client.post("/api/rooms", json={"name": "Host"}).json["code"]
    guest.post(url, json={"action": "join", "name": "Alex"})
    client.post(
        url, json={"action": "submit", "round": 1, "survey": {"top_genres": ["Comedy"]}}
    )
    guest.post(
        url,
        json={"action": "submit", "round": 1, "survey": {"veto_genres": ["Comedy"]}},
    )
    conflict = client.post(url, json={"action": "generate", "round": 1}).json
    assert conflict["phase"] == "vote" and conflict["eligible"] == 0
    assert "vetoed" in conflict["empty_reason"]
    assert len(conflict["suggestions"]) == 10
    assert all(m["relaxed"] for m in conflict["suggestions"])
    for movie in conflict["suggestions"]:
        expected = "vetoed genre" if "Comedy" in movie["genres"] else "wanted genre"
        assert movie["relaxed_filters"] == [expected]
    opened = client.post(url, json={"action": "reopen", "round": 2}).json
    assert opened["phase"] == "survey" and not opened["suggestions"]
    client.post(
        url, json={"action": "submit", "round": 3, "survey": {"top_genres": ["Comedy"]}}
    )
    guest.post(url, json={"action": "submit", "round": 3, "survey": {}})
    result = client.post(url, json={"action": "generate", "round": 3}).json
    assert result["phase"] == "vote" and "empty_reason" not in result


@pytest.mark.parametrize("locked", [False, True])
def test_departure_during_vote_or_after_lock(client, db, locked):
    guest, third = app.test_client(), app.test_client()
    code = client.post("/api/rooms", json={"name": "Host"}).json["code"]
    url = "/api/rooms/" + code
    for c, name in [(guest, "Guest"), (third, "Third")]:
        c.post(url, json={"action": "join", "name": name})
    for c in (client, guest, third):
        c.post(url, json={"action": "submit", "round": 1, "survey": {}})
    room = client.post(url, json={"action": "generate", "round": 1}).json
    mid = room["suggestions"][1]["movie_id"]
    vote = guest.post(
        url, json={"action": "vote", "round": 2, "movie_id": mid, "vote": 1}
    ).json
    if locked:
        assert (
            client.post(
                url, json={"action": "lock", "round": 2, "movie_id": mid}
            ).status_code
            == 200
        )
    left = guest.post(url, json={"action": "leave", "round": 3 if locked else 2}).json
    assert not left["joined"] and "suggestions" not in left
    now = client.get(url).json
    assert now["count"] == 2
    if locked:
        assert now["phase"] == "locked" and now["locked"] == mid
        assert now["totals"] == vote["totals"] and now["finalized"]
        assert (
            client.post(url, json={"action": "unlock", "round": 3}).status_code == 409
        )
        third.post(url, json={"action": "leave", "round": 3})
        assert client.get(url).json["totals"][str(mid)] == 1
        with db, db.cursor() as cur:
            cur.execute("SELECT state FROM watch_rooms WHERE code=%s", (code,))
            assert len(cur.fetchone()[0]["members"]) == 1
        now = client.post(url, json={"action": "reopen", "round": 3}).json
    assert now["phase"] == "survey" and not now["finalized"]
    assert not now["totals"] and not now["suggestions"] and now["locked"] is None
    assert all(not m["ready"] for m in now["members"])


def test_expiry(client, db):
    code = client.post("/api/rooms", json=dict(name="Host")).json["code"]
    with db, db.cursor() as cur:
        cur.execute(
            "UPDATE watch_rooms SET expires_at=now()-interval '1 minute' WHERE code=%s",
            (code,),
        )
    assert client.get("/api/rooms/" + code).status_code == 404
    client.post("/api/rooms", json=dict(name="New"))
    with db, db.cursor() as cur:
        cur.execute("SELECT count(*) FROM watch_rooms WHERE code=%s", (code,))
        assert cur.fetchone() == (0,)


@pytest.mark.parametrize(
    "stored,imported",
    [
        ("Beautiful Mind, A", "A Beautiful Mind"),
        ("Education, An", "An Education"),
        ("Spirited Away (Sen to Chihiro no kamikakushi)", "Spirited Away"),
        ("Amelie (Fabuleux destin d'Amélie Poulain, Le)", "Amélie"),
        ("Alias (a.k.a. Other Name)", "Other Name"),
        ("It's a Movie", "It’s a   Movie"),
    ],
)
def test_title_variants_keep_year(stored, imported):
    catalog, by_id = catalog_index([(4, stored, 2001, None, None, None, None)])
    ratings, report = resolve_history(
        [dict(title=imported, year=y, rating=3.5) for y in [2001, 2002]], catalog, by_id
    )
    assert ratings == {4: 3.5} and report["unmatched"] == 1


def test_ambiguous_alias_is_not_a_match():
    catalog, by_id = catalog_index(
        [
            (4, "Title (Other)", 1998, None, None, None, None),
            (7, "Other", 1998, None, None, None, None),
        ]
    )
    ratings, report = resolve_history(
        [dict(title="Other", year=1998, rating=4)], catalog, by_id
    )
    assert ratings == {} and report["unmatched"] == 1


def test_available_genres(client):
    data = client.get("/api/genres").json
    assert "english_eras" not in data
    assert "Comedy" in data["genres"] and "Musical" not in data["genres"]


def test_history_precedence_and_frozen_model():
    catalog = catalog_index(
        [
            (1, "One", 1993, "D", "A|B", "T", None),
            (2, "Two", 1997, "D", "A|C", "T", None),
        ]
    )
    survey = read_survey(
        dict(
            history=[dict(movie_id=1, rating=3.5)],
            anchors=[dict(movie_id=1, rating="loved")],
        )
    )
    apply_taste(survey, {1: {"Comedy"}, 2: {"Comedy"}}, catalog, {1: 1, 2: 2})
    assert survey["seen_ids"] == {1, 2}
    assert survey["seeds"]["actors"]["A"] == (2, 7.0)
    assert survey["seeds"]["actors"]["B"] == (1, 5.0)
    assert survey["seeds"]["directors"]["D"] == (2, 7.0)
    features = dict(
        user_mean=smooth_mean(3, 2),
        movie_mean=smooth_mean(365, 100),
        user_all_genres=smooth_mean(7, 2),
        user_director=emphasize(smooth_mean(7, 2), DIRECTOR_EMPHASIS),
        user_actors=emphasize(
            (smooth_mean(7, 2) + smooth_mean(2, 1)) / 2, ACTOR_EMPHASIS
        ),
        user_decade=smooth_mean(7, 2),
        user_tags=smooth_mean(7, 2),
        log_movie_count=math.log1p(100),
    )
    # The frozen training equation and the serving mix are separate contracts.
    assert predict_rating(**features) == pytest.approx(3.666126405379229)
    # All seven signals in docs/model.md are active here. The app uses the
    # magnitude of the viewer coefficient and omits the intercept and log count.
    weights = {
        "movie_mean": 0.745067,
        "user_mean": 0.336828,
        "user_all_genres": 0.755415,
        "user_director": 0.382744,
        "user_actors": 0.475224,
        "user_decade": 0.386325,
        "user_tags": 0.602552,
    }
    expected = sum(features[k] * w for k, w in weights.items()) / sum(weights.values())
    actual = predicted_stars(
        catalog[1][2], ["Comedy"], (smooth_mean(365, 100), math.log1p(100)), survey
    )
    assert actual == pytest.approx(expected)


def test_room_capacity_and_simultaneous_ballots(client):
    clients = [client] + [app.test_client() for _ in range(11)]
    url = (
        "/api/rooms/"
        + client.post("/api/rooms", json={"name": "Viewer 0"}).json["code"]
    )

    def run(i, action, round=1, **data):
        out = clients[i].post(url, json=dict(action=action, round=round, **data))
        assert out.status_code == 200, out.json
        return out.json

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda i: run(i, "join", name=f"Viewer {i}"), range(1, 12)))
        assert app.test_client().get(url).json["full"]
        assert (
            app.test_client()
            .post(url, json=dict(action="join", name="One more"))
            .status_code
            == 400
        )
        list(pool.map(lambda i: run(i, "submit", survey={}), range(12)))
        room = run(0, "generate")
        assert room["count"] == 12 and len(room["suggestions"][0]["members"]) == 12
        movie = room["suggestions"][0]["movie_id"]
        for mode, expected in [("yes", 12), ("split", 0), ("clear", 0)]:

            def cast(i, mode=mode):
                return run(
                    i,
                    "vote",
                    round=room["round"],
                    movie_id=movie,
                    vote=0
                    if mode == "clear"
                    else (1 if mode == "yes" or i % 2 else -1),
                )

            list(pool.map(cast, range(12)))
            assert client.get(url).json["totals"][str(movie)] == expected
        assert all(c.get(url).json["votes"][str(movie)] == 0 for c in clients)
    run(0, "close", round=room["round"])


def test_load_more_appends_ranked_films(client, db):
    with db, db.cursor() as cur:
        for movie_id in range(91001, 91006):
            cur.execute(
                """INSERT INTO movies(movie_id,title,year,genre)
                   VALUES(%s,%s,2001,'Drama')""",
                (movie_id, f"Extra {movie_id}"),
            )
    try:
        first = client.post("/api/suggestions", json={}).json
        assert len(first["suggestions"]) == 10 and first["more"]
        wider = client.post("/api/suggestions", json={"limit": 20}).json
        assert len(wider["suggestions"]) == 15 and not wider["more"]
        assert [m["movie_id"] for m in wider["suggestions"][:10]] == [
            m["movie_id"] for m in first["suggestions"]
        ]

        host = client
        url = "/api/rooms/" + host.post("/api/rooms", json={"name": "Host"}).json["code"]
        host.post(url, json={"action": "submit", "round": 1, "survey": {}})
        room = host.post(url, json={"action": "generate", "round": 1}).json
        assert len(room["suggestions"]) == 10 and room["more"]
        movie = room["suggestions"][0]["movie_id"]
        host.post(
            url, json={"action": "vote", "round": 2, "movie_id": movie, "vote": 1}
        )
        expanded = host.post(url, json={"action": "more", "round": 2}).json
        assert len(expanded["suggestions"]) == 15 and not expanded["more"]
        assert expanded["votes"][str(movie)] == 1
        duplicate = host.post(url, json=dict(action="more", round=2, shown=10))
        assert duplicate.status_code == 200
        assert duplicate.json == expanded
        assert (
            host.post(url, json={"action": "more", "round": 2}).status_code == 400
        )
    finally:
        with db, db.cursor() as cur:
            cur.execute("DELETE FROM movies WHERE movie_id BETWEEN 91001 AND 91005")


def test_more_keeps_votes_after_rating_and_unlock(client, db):
    with db, db.cursor() as cur:
        cur.execute("""INSERT INTO movies(movie_id,title,year,genre)
                       SELECT i, 'Extra ' || i, 1999, 'Extra genre'
                       FROM generate_series(95001,95025) AS i""")
    try:
        guest = app.test_client()
        url = "/api/rooms/" + client.post("/api/rooms", json={"name": "Jo"}).json["code"]

        def action(viewer, verb, turn, **data):
            result = viewer.post(url, json=dict(action=verb, round=turn, **data))
            assert result.status_code == 200, result.json
            return result.json

        action(guest, "join", 1, name="Sam")
        for user in (client, guest):
            action(user, "submit", 1, survey={"top_genres": ["Extra genre"]})
        first = action(client, "generate", 1)["suggestions"]
        mid = first[1]["movie_id"]
        for user in (client, guest):
            action(user, "vote", 2, movie_id=mid, vote=1)
        action(client, "lock", 2, movie_id=mid)
        rating = guest.post("/api/rate", json={"movie_id": mid, "rating": 4})
        assert rating.status_code == 200
        action(client, "unlock", 3)
        expanded = action(guest, "more", 4)
        assert expanded["suggestions"][:10] == first
        assert len({m["movie_id"] for m in expanded["suggestions"]}) == 20
        for user in (client, guest):
            saved = user.get(url).json
            assert saved["totals"][str(mid)] == 2
            assert saved["votes"][str(mid)] == 1
        action(client, "lock", 4, movie_id=mid)
        reopened = action(client, "reopen", 5)
        assert not reopened["votes"] and not reopened["suggestions"]
    finally:
        with db, db.cursor() as cur:
            cur.execute("DELETE FROM ratings WHERE movie_id BETWEEN 95001 AND 95025")
            cur.execute("DELETE FROM movies WHERE movie_id BETWEEN 95001 AND 95025")


def test_database_error_and_recovery(client, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setenv("DATABASE_URL", "invalid connection setting")
        for path in ["/api/sample", "/api/genres", "/api/ids", "/api/people?q=weaver"]:
            response = client.get(path)
            assert response.status_code == 503
            assert response.json == {
                "error": "Database unavailable. Try again shortly."
            }
    assert client.get("/api/genres").status_code == 200
    assert client.get("/api/people", query_string={"q": "__"}).json == {"people": []}

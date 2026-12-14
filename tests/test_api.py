"""Exercise the public API on an isolated sample database."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from app import app, group_score, read_survey, apply_taste, catalog_index
from tests.local_pg import temporary_database, ROOT


@pytest.fixture(scope="module")
def db():
    with temporary_database() as conn:
        with conn, conn.cursor() as cur:
            cur.execute((ROOT / "upgrade.sql").read_text())
            cur.execute(
                "UPDATE movies SET actors='Tim Allen|Sigourney Weaver',country='USA' WHERE movie_id=3175"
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
        (dict(eras=["2000s"]), {3535}),
        (dict(eras=["2020s"]), set()),
        (dict(eras=["1990s"], top_genres=["Comedy"]), {3175}),
        (dict(eras=["2000s", "1990s"], top_genres=["Comedy"]), {3175, 3535}),
        (dict(english_only=True), {3175}),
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
    result = suggest(client, **data)
    assert len(result) == len(expected)
    assert {m["movie_id"] for m in result} == expected


@pytest.mark.parametrize(
    "data",
    [
        {"top_genres": ["Horror"], "veto_genres": ["Horror"]},
        {"eras": ["future"]},
        {"veto_genres": ["A", "B", "C", "D"]},
        {"group": [{"name": "You"}]},
        {"group": [{}] * 12},
        {"critic": "unknown"},
        {"user_id": -2},
        {"history": [{"movie_id": 1, "rating": 6}]},
    ],
)
def test_invalid_survey(client, data):
    assert client.post("/api/suggestions", json=data).status_code == 400


def test_available_periods_and_familiar_films(client):
    catalog = client.get("/api/genres").json
    assert catalog["eras"][0] == dict(id="2000s", label="2000")
    assert len(catalog["anchors"]) == 8
    assert {m["movie_id"] for m in catalog["anchors"]} <= set(
        client.get("/api/ids").json["movie_ids"]
    )


def test_people(client):
    person = {"name": "Sigourney Weaver", "kind": "actor"}
    assert person in client.get("/api/people?q=weaver").json["people"]
    assert not client.get("/api/people?q=w").json["people"]
    result = suggest(client, people=[person])
    assert [m["movie_id"] for m in result if "Weaver" in m["explanation"]] == [3175]


def test_favorite_slot_respects_hard_requirements(client, db):
    with db, db.cursor() as cur:
        cur.execute("""INSERT INTO movies(movie_id,title,year,actors)
                       VALUES(90001,'Extra',2000,'Someone Special')""")
        cur.execute(
            """INSERT INTO movie_genres SELECT 90001, genre_id FROM genres WHERE name='Comedy'"""
        )
        cur.execute(
            """UPDATE movies SET external_count=100,external_sum=50 WHERE movie_id=90001"""
        )
    try:
        people = [dict(name="Someone Special", kind="actor")]
        assert 90001 not in {m["movie_id"] for m in suggest(client)}
        assert suggest(client, people=people)[-1]["movie_id"] == 90001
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


def test_rating_style(client):
    def scores(style):
        return {r["movie_id"]: r["group_stars"] for r in suggest(client, critic=style)}

    easy, tough = scores("easy"), scores("tough")
    assert max(easy.values()) < 5
    for movie_id in easy:
        assert easy[movie_id] - tough[movie_id] == pytest.approx(0.4)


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
    for rating in [3, 5]:
        assert (
            client.post(
                "/api/rate", json=dict(movie_id=3175, rating=rating, user_id=2747)
            ).status_code
            == 200
        )
    assert client.get("/api/genres").json["returning"]
    assert 3175 not in {m["movie_id"] for m in suggest(client)}
    assert 3175 in {m["movie_id"] for m in suggest(app.test_client())}
    with db, db.cursor() as cur:
        cur.execute(
            "SELECT rating,gender FROM ratings JOIN users USING(user_id) WHERE user_id<0 AND movie_id=3175"
        )
        assert cur.fetchall() == [(5, None)]
        cur.execute("SELECT rating FROM ratings WHERE user_id=2747 AND movie_id=3175")
        assert cur.fetchone() == (5,)
    client.post("/api/forget", json={})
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
    action(guest, "leave", round=5)
    assert not guest.get(url).json["joined"]
    action(host, "close", round=6)
    assert host.get(url).status_code == 404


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

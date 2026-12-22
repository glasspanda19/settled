"""Run the production build in isolated browser sessions with temporary PostgreSQL."""

import os
from threading import Thread

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from app import app
from tests.local_pg import temporary_database


def click(page, label):
    page.get_by_role("button", name=label, exact=True).click()


def walkthrough(base, screens=None):
    with sync_playwright() as pw:
        engine = os.getenv("TEST_BROWSER", "chromium")
        browser = getattr(pw, engine).launch(
            executable_path=os.getenv("CHROMIUM_PATH") if engine == "chromium" else None
        )
        errors = []

        def page(w, h):
            p = browser.new_context(viewport={"width": w, "height": h}).new_page()
            p.route(
                "**/*",
                lambda r: (
                    r.continue_() if r.request.url.startswith(base + "/") else r.abort()
                ),
            )
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.set_default_timeout(9000)
            return p

        # A liked movie should be easy to find and its auto-filled director
        # should be removable without losing the movie or a manual pick.
        viewer = page(375, 844)
        viewer.goto(base)
        viewer.get_by_label("Your name").fill("Sam")
        click(viewer, "Create room")
        films = viewer.get_by_placeholder("Search a film")
        films.fill("The Matrix")
        expect(viewer.get_by_role("option").first).to_have_text("The Matrix · 1999")
        films.press("Enter")
        clear = viewer.get_by_role("button", name="Clear auto-filled directors")
        expect(clear).to_be_in_viewport(ratio=1)
        viewer.wait_for_function(
            """() => document.querySelector('.director-filter button').getBoundingClientRect().bottom
                <= document.querySelector('.dock').getBoundingClientRect().top"""
        )
        click(viewer, "Submit survey")
        click(viewer, "Find movies")
        expect(viewer.locator(".card")).to_have_count(10)
        expect(viewer.locator(".reason").first).to_contain_text("Near match")
        viewer.get_by_text("1 film would match", exact=False).wait_for()
        viewer.once("dialog", lambda dlg: dlg.accept())
        click(viewer, "Reopen survey")
        viewer.reload()
        viewer.get_by_text("People & tags", exact=False).click()
        viewer.get_by_placeholder("Search a name").fill("Alex")
        viewer.get_by_role("option", name="Alex 1 · actor").click()
        clear.click()
        expect(viewer.get_by_text("Alex 1 · actor ×")).to_be_visible()
        expect(viewer.get_by_text("The Matrix · 1999 ×")).to_be_visible()
        expect(viewer.get_by_text("Sample · director ×")).to_have_count(0)
        click(viewer, "Alex 1 · actor ×")
        click(viewer, "Submit survey")
        click(viewer, "Find movies")
        viewer.get_by_text("1 matched every filter", exact=False).wait_for()
        expect(viewer.locator(".card h3").first).to_have_text("Bad Boys")
        assert viewer.evaluate("document.documentElement.scrollWidth") == 375
        viewer.close()

        # A manual actor can also be the only actor shared by two liked films.
        # Reopening a submitted survey must preserve the user's choices.
        editor = page(390, 844)
        editor.goto(base)
        editor.get_by_label("Your name").fill("Jo")
        click(editor, "Create room")
        field = editor.get_by_placeholder("Search a film")
        actor = editor.get_by_text("Alex 1 · actor ×", exact=True)

        def like(title):
            field.fill(title)
            editor.get_by_role("option", name=f"{title} · 1999", exact=True).click()

        def choose_actor():
            editor.get_by_placeholder("Search a name").fill("Alex 1")
            editor.get_by_role("option", name="Alex 1 · actor", exact=True).click()

        like("The Matrix")
        # Drag the overlapping thumbs slowly left. The untouched end stays put.
        editor.locator(".range").evaluate("el => el.scrollIntoView({block:'center'})")
        track = editor.get_by_label("End era").bounding_box()
        left, step = track["x"] + 11, (track["width"] - 22) / 7
        y = track["y"] + track["height"] / 2
        editor.mouse.move(left + 4 * step, y)
        editor.mouse.down()
        editor.mouse.move(left + step, y, steps=24)
        editor.mouse.up()
        expect(editor.locator(".range-value")).to_have_text("Golden Age – 90s")
        expect(editor.get_by_label("End era")).to_have_value("4")
        click(editor, "Clear auto-filled directors")
        click(editor, "✓ Action")
        editor.get_by_text("People & tags", exact=False).click()
        editor.get_by_placeholder("Search a tag").fill("adventure")
        editor.get_by_role("option", name="adventure", exact=True).click()
        like("Galaxy Quest")
        expect(editor.get_by_role("button", name="Want · 0/3")).to_be_visible()
        expect(actor).to_be_visible()
        click(editor, "Galaxy Quest · 1999 ×")
        expect(editor.get_by_text("adventure ×", exact=True)).to_be_visible()
        expect(actor).to_have_count(0)
        choose_actor()
        editor.get_by_label("End era").press("End")
        editor.get_by_label("Start era").press("Home")
        expect(editor.locator(".range-value")).to_have_text("Any era")
        like("Galaxy Quest")
        expect(editor.locator(".range-value")).to_have_text("Any era")
        click(editor, "Submit survey")
        editor.get_by_role("button", name="Edit answers").wait_for()
        editor.reload()
        click(editor, "Edit answers")
        click(editor, "Galaxy Quest · 1999 ×")
        editor.get_by_text("People & tags", exact=False).click()
        expect(actor).to_be_visible()
        expect(editor.get_by_text("adventure ×", exact=True)).to_be_visible()
        expect(editor.get_by_role("button", name="Want · 0/3")).to_be_visible()
        expect(editor.locator(".range-value")).to_have_text("Any era")

        # Explicitly selecting a suggested actor should pin a single copy.
        click(editor, "Alex 1 · actor ×")
        like("Galaxy Quest")
        expect(actor).to_be_visible()
        choose_actor()
        click(editor, "Galaxy Quest · 1999 ×")
        expect(actor).to_be_visible()
        click(editor, "adventure ×")
        like("Galaxy Quest")
        expect(editor.get_by_text("adventure ×", exact=True)).to_have_count(0)
        for year in (1931, 1951):
            field.fill("M")
            editor.get_by_role("option", name=f"M · {year}", exact=True).click()
        click(editor, "M · 1951 ×")
        expect(editor.get_by_text("M · 1931 ×", exact=True)).to_be_visible()
        editor.close()

        # Dismiss a shared credit, save, and edit again with a same-year namesake.
        editor = page(375, 844)
        editor.goto(base)
        editor.get_by_label("Your name").fill("Sam")
        click(editor, "Create room")
        field = editor.get_by_placeholder("Search a film")
        like("The Matrix")
        like("Galaxy Quest")
        click(editor, "Clear auto-filled directors")
        editor.get_by_text("People & tags", exact=False).click()
        click(editor, "Alex 1 · actor ×")
        field.fill("Twin（2001）")
        twin = "Twin · 2001 · Drama · #97002"
        expect(editor.get_by_role("option")).to_have_text(
            ["Twin · 2001 · Sam Sample · #97001", twin]
        )
        editor.get_by_role("option", name=twin, exact=True).click()
        expect(editor.get_by_text("Alex 1 · actor ×")).to_have_count(0)
        click(editor, "Submit survey")
        editor.get_by_role("button", name="Edit answers").wait_for()
        editor.reload()
        click(editor, "Edit answers")
        expect(editor.get_by_text(twin + " ×", exact=True)).to_be_visible()
        click(editor, twin + " ×")
        editor.get_by_text("People & tags", exact=False).click()
        expect(editor.get_by_text("Alex 1 · actor ×")).to_have_count(0)
        choose_actor()
        click(editor, "Galaxy Quest · 1999 ×")
        expect(editor.get_by_text("Alex 1 · actor ×")).to_be_visible()
        click(editor, "Alex 1 · actor ×")
        click(editor, "The Matrix · 1999 ×")
        click(editor, "Submit survey")
        click(editor, "Find movies")
        click(editor, "Load more results")
        group = editor.get_by_role("group", name="Vote for " + twin, exact=True)
        group.get_by_text("Upvote", exact=True).click()
        click(editor, "Lock in " + twin)
        expect(editor.locator(".winner h2")).to_have_text(twin)
        click(editor, "Save rating")
        expect(editor.locator(".winner")).to_contain_text("Saved 4★ for " + twin)
        editor.close()

        # Dropping one director must survive both a lost reply and later film changes.
        editor = page(375, 844)
        editor.goto(base)
        editor.get_by_label("Your name").fill("Jo")
        click(editor, "Create room")
        field = editor.get_by_placeholder("Search a film")
        like("The Matrix")
        field.fill("Twin")
        other = "Twin · 2001 · Sam Sample · #97001"
        editor.get_by_role("option", name=other, exact=True).click()
        editor.get_by_text("People & tags", exact=False).click()
        click(editor, "Sample · director ×")

        def lose_reply(route):
            if route.request.method == "POST":
                assert route.fetch().ok
                route.abort()
            else:
                route.continue_()

        editor.route("**/api/rooms/*", lose_reply)
        click(editor, "Submit survey")
        expect(editor.get_by_role("button", name="Edit answers")).to_be_visible()
        expect(editor.get_by_role("alert")).to_have_count(0)
        editor.unroute("**/api/rooms/*", lose_reply)
        editor.reload()
        click(editor, "Edit answers")
        click(editor, other + " ×")
        like("Galaxy Quest")
        editor.get_by_text("People & tags", exact=False).click()
        expect(editor.get_by_text("Sample · director ×", exact=True)).to_have_count(0)
        editor.get_by_placeholder("Search a name").fill("Sample")
        editor.get_by_role("option", name="Sample · director", exact=True).click()
        expect(editor.get_by_text("Sample · director ×", exact=True)).to_be_visible()
        editor.close()

        host = page(1366, 920)
        guest = page(390, 844)
        host.goto(base)
        host.get_by_text("Host a movie night").wait_for()
        if screens:
            host.screenshot(path=screens / "home.png")
        host.get_by_label("Your name").fill("Maya")
        click(host, "Create room")
        link = host.get_by_label("Invitation link").input_value()
        assert link.startswith(base + "/?room=")
        if screens:
            host.screenshot(path=screens / "host.png")
        guest.goto(link)
        guest.get_by_label("Your name").fill("Alex")
        click(guest, "Join room")
        guest.get_by_text("What would you watch?").wait_for()
        if screens:
            guest.screenshot(path=screens / "mobile.png")
        for width in (320, 375, 390, 430, 768):
            guest.set_viewport_size({"width": width, "height": 844})
            assert guest.evaluate("document.documentElement.scrollWidth") == width
        guest.set_viewport_size({"width": 390, "height": 844})
        host.get_by_text("People & tags", exact=False).click()
        click(host, "Comedy")
        click(host, "Submit survey")
        # Same profile, two tabs. Once one submits, the other must show those answers.
        sibling = guest.context.new_page()
        sibling.route(
            "**/*",
            lambda r: (
                r.continue_() if r.request.url.startswith(base + "/") else r.abort()
            ),
        )
        sibling.goto(link)
        sibling.get_by_text("What would you watch?").wait_for(timeout=9000)
        click(guest, "Comedy")
        click(guest, "Submit survey")
        expect(
            sibling.get_by_role("button", name="✓ Comedy", exact=True)
        ).to_be_disabled(timeout=8000)
        sibling.close()
        expect(
            host.get_by_role("button", name="Find movies", exact=True)
        ).to_be_enabled()
        click(guest, "Edit answers")
        expect(
            host.get_by_role("button", name="Waiting for answers", exact=True)
        ).to_be_disabled()
        click(guest, "Submit survey")
        click(host, "Find movies")
        guest.locator(".card").first.wait_for()
        assert (
            guest.locator(".card h3").all_inner_texts()
            == host.locator(".card h3").all_inner_texts()
        )
        assert guest.locator(".card").count() == 10
        late = page(320, 720)
        late.goto(link)
        late.get_by_text("Voting is underway.", exact=False).wait_for()
        expect(late.get_by_role("button", name="Join room")).to_have_count(0)
        if screens:
            guest.screenshot(path=screens / "vote.png")
        guest.locator(".card").nth(1).get_by_text("Upvote", exact=True).click()
        host.get_by_text("Net votes +1").first.wait_for()
        guest.reload()
        expect(guest.locator(".card").first.get_by_text("Upvote")).to_have_attribute(
            "aria-pressed", "true"
        )
        expect(host.locator(".card").first.get_by_text("Upvote")).to_have_attribute(
            "aria-pressed", "false"
        )
        host.locator(".card").first.get_by_text("Upvote", exact=True).click()
        guest.get_by_text("Net votes +2").first.wait_for()
        host.locator(".decision button").click()
        guest.get_by_text("Save rating").wait_for()
        late.get_by_text("already picked a movie", exact=False).wait_for()
        assert guest.evaluate("document.documentElement.scrollWidth") == 390
        assert guest.locator(".card button").count() == 0
        guest.reload()
        guest.get_by_label("Stars").select_option("2")
        click(guest, "Save rating")
        guest.get_by_text("Saved 2★", exact=False).wait_for()
        guest.route("**/api/rate/*", lambda route: route.abort(), times=1)
        guest.reload()
        guest.get_by_text("Couldn’t load your rating.").wait_for()
        expect(guest.locator(".winner select")).to_have_count(0)
        click(guest, "Retry")
        expect(guest.get_by_label("Stars")).to_have_value("2")
        expect(guest.get_by_role("button", name="Update rating")).to_be_disabled()
        guest.get_by_label("Stars").select_option("5")
        click(guest, "Update rating")
        guest.get_by_text("Saved 5★", exact=False).wait_for()
        guest.reload()
        expect(guest.get_by_label("Stars")).to_have_value("5")
        host.reload()
        expect(host.get_by_label("Stars")).to_have_value("4")
        expect(host.get_by_role("button", name="Save rating")).to_be_enabled()
        click(host, "Unlock voting")
        guest.locator(".card button").first.wait_for()
        click(guest, "Load more results")
        expect(guest.locator(".card").nth(10)).to_be_focused()
        expect(guest.locator(".card").nth(10)).to_be_in_viewport()
        expect(host.locator(".card")).to_have_count(15)
        expect(host.get_by_role("group", name="Vote for " + twin)).to_be_visible()
        expect(host.locator(".decision button")).to_be_in_viewport()
        expect(host.get_by_text("Net votes +2")).to_be_visible()
        host.locator(".decision button").click()
        guest.get_by_text("Saved 5★", exact=False).wait_for()
        winner = host.locator(".winner h2").inner_text()
        assert winner.endswith(" · " + host.locator(".film .hint").first.inner_text()[:4])
        guest.once("dialog", lambda dlg: dlg.accept())
        click(guest, "Leave room")
        guest.get_by_text("Host a movie night").wait_for()
        host.get_by_text("Someone left after the pick", exact=False).wait_for()
        expect(host.locator(".winner h2")).to_have_text(winner)
        expect(host.get_by_text("Net votes +2")).to_be_visible()
        expect(host.get_by_role("button", name="Unlock voting")).to_have_count(0)
        host.once("dialog", lambda dlg: dlg.accept())
        click(host, "Reopen survey")
        late.get_by_label("Your name").fill("Lou")
        click(late, "Join room")
        late.get_by_text("What would you watch?").wait_for()
        late.get_by_text("People & tags", exact=False).click()
        search = late.get_by_placeholder("Search a name")
        search.fill("Alex")
        last = late.get_by_role("option").last
        expect(last).to_have_text("Alex 8 · actor")
        search.press("ArrowUp")
        expect(last).to_have_attribute("aria-selected", "true")
        expect(last).to_be_in_viewport(ratio=0.99)
        search.press("Enter")
        expect(late.get_by_role("button", name="Alex 8 · actor ×")).to_be_visible()
        host.once("dialog", lambda dlg: dlg.accept())
        click(host, "End room")
        late.get_by_text("This room has expired or was closed.").wait_for()
        assert not errors, errors
        browser.close()


def test_browser():
    with temporary_database() as db:
        with db, db.cursor() as cur:
            cur.execute(
                """UPDATE movies SET imdb_id='0177789', actors=%s, tags='adventure'
                   WHERE movie_id=3175""",
                ("|".join(f"Alex {i}" for i in range(1, 9)),),
            )
            cur.execute(
                """INSERT INTO movies(movie_id,title,year,genre,director,actors,tags)
                   VALUES (2571,'Matrix, The',1999,'Action','Sample','Alex 1','adventure'),
                          (1260,'M',1931,'Drama',NULL,NULL,NULL),
                          (82015,'M',1951,'Drama',NULL,NULL,NULL),
                          (97001,'Twin',2001,'Drama','Sam Sample',NULL,NULL),
                          (97002,'Twin',2001,'Drama',NULL,NULL,NULL)"""
            )
        server = make_server("127.0.0.1", 0, app, threaded=True)
        t = Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            walkthrough("http://127.0.0.1:" + str(server.server_port))
        finally:
            server.shutdown()
            t.join()
            server.server_close()

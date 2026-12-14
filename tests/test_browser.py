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

        host = page(1366, 920)
        guest = page(390, 844)
        host.goto(base)
        host.get_by_text("Release period").wait_for()
        if screens:
            host.screenshot(path=screens / "home.png")
        click(host, "Horror")
        click(host, "Veto · 0/3")
        expect(host.get_by_role("button", name="Horror", exact=True)).to_be_disabled()
        click(host, "Find movies")
        host.locator(".card").first.wait_for()
        assert all(
            "Horror" in meta
            for meta in host.locator(".film .hint:first-of-type").all_inner_texts()
        )
        if screens:
            host.screenshot(path=screens / "list.png")
        click(host, "Edit survey")
        host.get_by_text("People & rating history", exact=False).click()
        host.locator("input[type=file]").set_input_files(
            {
                "name": "ratings.csv",
                "mimeType": "text/csv",
                "buffer": (
                    "Const,Title,Year,Your Rating\n"
                    "tt0177789,银河追缉令,1999,6\n"
                    ",Galaxy Quest,1999,7\n"
                    "tt9999999,Galaxy Quest,1999,6"
                ).encode(),
            }
        )
        host.get_by_text(
            "1 matched · 1 unmatched · 1 duplicates", exact=False
        ).wait_for()
        host.locator("input[type=file]").set_input_files(
            {"name": "invalid.csv", "mimeType": "text/csv", "buffer": b"Bad file"}
        )
        host.get_by_text("Kept your previous import.", exact=False).wait_for()
        expect(host.get_by_text("1 matched · 1 unmatched", exact=False)).to_be_visible()
        click(host, "Clear import")
        click(host, "+ Add group member")
        click(host, "Veto · 0/3")
        click(host, "Horror")
        click(host, "Find movies")
        host.get_by_text("picks were vetoed", exact=False).wait_for()
        click(host, "Remove")
        click(host, "Host a room")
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
        assert guest.locator(".card").count() >= 2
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
        host.locator(".decision button").click()
        guest.get_by_text("Saved 5★", exact=False).wait_for()
        winner = host.locator(".winner h2").inner_text()
        guest.once("dialog", lambda dlg: dlg.accept())
        click(guest, "Leave room")
        guest.get_by_text("Release period").wait_for()
        host.get_by_text("Someone left after the pick", exact=False).wait_for()
        expect(host.locator(".winner h2")).to_have_text(winner)
        expect(host.get_by_text("Net votes +2")).to_be_visible()
        expect(host.get_by_role("button", name="Unlock voting")).to_have_count(0)
        host.once("dialog", lambda dlg: dlg.accept())
        click(host, "Reopen survey")
        late.get_by_label("Your name").fill("Lou")
        click(late, "Join room")
        late.get_by_text("What would you watch?").wait_for()
        late.get_by_text("People & rating history", exact=False).click()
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
                "UPDATE movies SET imdb_id='0177789', actors=%s WHERE movie_id=3175",
                ("|".join(f"Alex {i}" for i in range(1, 9)),),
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

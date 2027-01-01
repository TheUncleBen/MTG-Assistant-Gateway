from __future__ import annotations

import re

from mtg_gateway import notify, summary

from .conftest import ANDROID_BROWSER_UA, Stack, stack_with
from .test_notify_app import APP_UA
from .test_old_pages_keep_newer_values import _form
from .test_watchlist import TOKEN, Clock, _browser, _opt_in, _options, _post

N = "/account/details/notifications"
stack_options = stack_with(_options(ntfy_url="https://ntfy.test", ntfy_token=TOKEN))


def _card(page: str, card_id: str) -> str:
    return page.split(f"id='{card_id}'", 1)[1].split("</section>", 1)[0]


def _orange(html: str) -> int:
    return len(re.findall(r"class='primary'|class='btn-primary'", html))


async def test_each_card_has_one_orange_button_and_every_tick_its_own_row(stack: Stack) -> None:
    b = await _browser(stack)
    try:
        b.http.headers["User-Agent"] = ANDROID_BROWSER_UA
        page = (await b.http.get(N)).text
        notes, summ = _card(page, "notifications"), _card(page, "summary")
        assert "ui-lbl green" not in notes and "Send test" not in notes
        assert (
            "<span class='lbl'>Push notifications</span><span class='val' title='Off'>Off</span>"
            in (await b.http.get("/account/details")).text
        )
        await _opt_in(b)
        page = (await b.http.get(N)).text
        notes, summ = _card(page, "notifications"), _card(page, "summary")
        assert "<h1>Push notifications</h1>" in page and "<h2 id='n-h'>" not in page
        assert "aria-label='Push notifications'><div class='gh'><span class='ui-lbl green'>" in notes
        assert "On</span>" in notes
        assert (
            "<span class='lbl'>Push notifications</span><span class='val' title='On'>On</span>"
            in (await b.http.get("/account/details")).text
        )
        assert "id='summary'" not in notes and page.index("id='notifications'") < page.index("id='summary'")
        assert _orange(notes) == 1 and "Save push notifications" in notes
        assert _orange(summ) == 1 and "Save summary" in summ
        assert "<div class='ui-checks master'><label><input type='checkbox' name='ntfy_on'" in notes
        assert "<fieldset class='nf-kinds'><legend>Each type of alert</legend>" in notes
        assert "class='check'" not in notes
        assert "<h3>Your phones</h3>" in notes and "/install?for=android" in notes
        assert "<button class='btn-plain'>Send test</button>" in notes
        assert "<button class='btn-plain' aria-describedby='n-disc'>Disconnect my phones</button>" in notes
        assert (
            "Disconnect my phones: your phones stop getting push notifications until each one is "
            "connected again." in notes
        )
        assert "title='Your phones stop" not in page
    finally:
        await b.aclose()


async def test_in_the_app_get_notifications_on_this_phone_is_plain(stack: Stack) -> None:
    b = await _browser(stack)
    b.http.headers["user-agent"] = APP_UA
    try:
        await _opt_in(b)
        notes = _card((await b.http.get(N)).text, "notifications")
        button = re.search(r"<button[^>]*data-native='startNotifications'[^>]*>", notes).group(0)
        assert "class='btn-plain'" in button and "primary" not in button
        assert _orange(notes) == 1
        assert "<h3>This phone</h3>" in notes and "<h3>Your phones</h3>" not in notes
    finally:
        await b.aclose()


async def test_send_it_now_sends_the_summary_the_card_shows(stack: Stack, monkeypatch) -> None:
    Clock(monkeypatch)
    b = await _browser(stack)
    try:
        await _opt_in(b)
        assert "Send it now" not in _card((await b.http.get(N)).text, "summary")
        await _post(b, "/account", {"action": "summary_save", "summary_every": "daily"})
        summ = _card((await b.http.get(N)).text, "summary")
        assert "<h3>Today</h3><pre class='sum-text'>Summary for Oct 11 to Oct 12." in summ
        assert "value='summary_send'" in summ and "Send it now</button>" in summ
        assert "as your daily summary would. Like Send test, once a minute." in summ
        sent = len(stack.ntfy.messages)
        r = await _post(b, "/account", {"action": "summary_send"})
        assert r.headers["location"] == f"{N}?ok=summary_sent#summary"
        assert len(stack.ntfy.messages) == sent + 1
        msg = stack.ntfy.messages[-1]
        assert msg["title"] == "Summary · Daily, Oct 12" and msg["click"].startswith(
            "https://mtg.test/notifications/open/"
        )
        aid = int(msg["click"].rsplit("/", 1)[1])
        assert stack.gw.db.gateway_alert("user-1", aid)["path"] == f"{N}#summary"
        assert msg["message"] == summary.short_text(stack.gw.summaries.build("user-1", "day"))
        r = await _post(b, "/account", {"action": "summary_send"})
        assert r.headers["location"] == f"{N}?err=summary_send_wait#summary"
        assert len(stack.ntfy.messages) == sent + 1
        r = await _post(b, "/account", {"action": "notify_test"})
        assert r.headers["location"] == f"{N}?ok=notify_test_sent#notifications"
        stack.gw.notifier._last_summary.clear()
        r = await _post(b, "/account", {"action": "summary_send"})
        assert r.headers["location"] == f"{N}?ok=summary_sent#summary"
        stack.gw.notifier._last_summary.clear()
        await _post(b, "/account", {"action": "summary_save", "summary_every": "weekly"})
        summ = _card((await b.http.get(N)).text, "summary")
        assert "<h3>The last 7 days</h3>" in summ and "as your weekly summary would." in summ
        await _post(b, "/account", {"action": "summary_send"})
        assert stack.ntfy.messages[-1]["title"].startswith("Summary · Weekly, ")
        stack.gw.notifier._last_summary.clear()
        stack.ntfy.status = 403
        r = await _post(b, "/account", {"action": "summary_send"})
        assert r.headers["location"] == f"{N}?err=summary_send_failed#summary"
    finally:
        await b.aclose()


async def test_send_it_now_waits_for_notifications_and_a_choice(stack: Stack) -> None:
    b = await _browser(stack)
    try:
        await _opt_in(b)
        await _post(b, "/account", {"action": "summary_save", "summary_every": "daily"})
        await _post(b, "/account", {"action": "notify_save"})
        summ = _card((await b.http.get(N)).text, "summary")
        button = re.search(r"<button[^>]*>[^<]*<svg[^>]*>.*?</svg>Send it now", summ).group(0)
        assert " disabled" in button and "Push notifications are off" in summ
        sent = len(stack.ntfy.messages)
        r = await _post(b, "/account", {"action": "summary_send"})
        assert r.headers["location"] == f"{N}?err=summary_send_failed#summary"
        await _opt_in(b)
        await _post(b, "/account", {"action": "summary_save", "summary_every": "off"})
        r = await _post(b, "/account", {"action": "summary_send"})
        assert r.headers["location"] == f"{N}?err=summary_send_failed#summary"
        assert len(stack.ntfy.messages) == sent
    finally:
        await b.aclose()


async def test_notices_show_inside_the_card_they_came_from(stack: Stack) -> None:
    b = await _browser(stack)
    try:
        await _opt_in(b)
        page = (await b.http.get(f"{N}?ok=summary_sent")).text
        top = page.split("id='notifications'", 1)[0]
        assert notify.ACCOUNT_OK["summary_sent"] not in top
        assert (
            "<div class='notice ok' role='status'>The summary is sent. Each phone you connected should show "
            "it.</div>" in _card(page, "summary")
        )
        page = (await b.http.get(f"{N}?err=notify_test_wait")).text
        assert notify.ACCOUNT_ERR["notify_test_wait"] in _card(page, "notifications")
        assert notify.ACCOUNT_ERR["notify_test_wait"] not in page.split("id='notifications'", 1)[0]
        page = (await b.http.get(f"{N}?err=summary_send_wait")).text
        assert (
            "A summary was just sent. The gateway sends one a minute, so wait before sending another."
            in _card(page, "summary")
        )
        r = await b.http.get("/account/details?ok=summary_sent")
        assert r.status_code == 303 and r.headers["location"] == f"{N}?ok=summary_sent#notifications"
        r = await b.http.get("/account/details?ok=notify_saved&connect=1")
        assert r.headers["location"] == f"{N}?ok=notify_saved&connect=1#notifications"
        page = (await b.http.get("/account/details/choices?err=confirm_forget")).text
        assert page.index("Nothing was forgotten.") < page.index("id='choices'")
        r = await b.http.get("/account/details?err=confirm_forget")
        assert r.headers["location"] == "/account/details/choices?err=confirm_forget#choices"
    finally:
        await b.aclose()


def test_the_summary_dates_read_like_the_pages_dates() -> None:
    base = {"cards": [], "decks": [], "reports_finished": [], "proposals_waiting": 0, "proposals_applied": 0}
    s = {**base, "period": "day", "from_day": "2026-10-18", "to_day": "2026-10-19"}
    assert summary.text(s).startswith("Summary for Oct 18 to Oct 19.\n")
    s = {**base, "period": "week", "from_day": "2025-12-29", "to_day": "2026-01-05"}
    assert summary.text(s).startswith("Summary for Dec 29, 2025 to Jan 5.\n")


async def test_view_choices_asks_in_a_box_and_delete_my_data_puts_the_tick_above_the_button(
    stack: Stack,
) -> None:
    b = await _browser(stack)
    try:
        page = (await b.http.get("/account/details/choices")).text
        choices = page.split("id='choices'", 1)[1].split("</form>", 1)[0]
        assert (
            "data-box-open='forget-choices'" in choices
            and "name='confirm'" not in choices.split("<div class='ui-box", 1)[0]
        )
        box = page.split("id='forget-choices' role='dialog'", 1)[1].split("</div></div>", 1)[0]
        assert "<input type='hidden' name='confirm' value='yes'>" in box
        assert "<button type='button' class='btn-plain' data-cancel>Keep them</button>" in box
        assert "<button type='submit' class='danger' form='forgetf'>Forget my view choices</button>" in box
        page = (await b.http.get("/account/details")).text
        assert "<a class='yrow ydanger' href='/account/details?delete=1'" in page
        delete = page.split("id='delete' role='dialog'", 1)[1].split("</form>", 1)[0]
        assert "<input type='checkbox' id='delete-tick' name='confirm' value='yes' required>" in delete
        assert "<span id='delete-tick-why'>Yes, delete my data from this gateway</span></label>" in delete
        assert "<section class='ygrp' data-g='1' id='apps'><h2 class='ui-group'>Assistant</h2>" in page
        assert "<a class='yrow' href='/account/assistants'>" in page
    finally:
        await b.aclose()


async def test_a_missed_weekly_summary_is_sent_the_next_day_and_is_kept_once(stack: Stack) -> None:
    b = await _browser(stack)
    try:
        await _opt_in(b)
        await _post(b, "/account", {"action": "summary_save", "summary_every": "weekly"})
        due = stack.gw.summaries.send_due

        def kept() -> int:
            return stack.gw.db._conn.execute(
                "SELECT COUNT(*) FROM gateway_alerts WHERE event = 'summary'"
            ).fetchone()[0]

        assert await due("2026-10-14") == 0
        assert await due("2026-10-19") == 1
        assert await due("2026-10-20") == 0 and await due("2026-10-25") == 0
        assert await due("2026-10-27") == 1
        assert await due("2026-10-28") == 0 and kept() == 2
        await _post(b, "/account", {"action": "notify_save", "ntfy_on": "1", "deliver_summary": "list"})
        for day in ("2026-11-02", "2026-11-03", "2026-11-04"):
            assert await due(day) == 0
        assert kept() == 3
        await _post(b, "/account", {"action": "notify_save", "ntfy_on": "1", "deliver_summary": "push"})
        stack.ntfy.status = 403
        assert await due("2026-11-09") == 0 and await due("2026-11-10") == 0
        assert kept() == 4
    finally:
        await b.aclose()


async def test_push_choices_saved_elsewhere_are_not_put_back(stack: Stack) -> None:
    b = await _browser(stack)
    db = stack.h.db

    async def save(form: dict[str, str], **typed: str) -> str:
        r = await b.http.post("/account", data={**form, **typed})
        return r.headers["location"]

    def held() -> tuple[bool, str, str]:
        p = notify.prefs(db, "user-1")
        return bool(p["ntfy_on"]), p["deliver"]["summary"], p["summary_every"]

    try:
        await _opt_in(b)
        old = await _form(b, N, action="notify_save")
        assert old["ntfy_on"] == "1" and old["deliver_summary"] != "off"
        off = {k: v for k, v in old.items() if k != "ntfy_on"}
        assert "ok=notify" in await save(off)
        assert "ok=notify" in await save(old, deliver_summary="off")
        assert held()[:2] == (False, "off")
        other = "list" if old["deliver_summary"] == "push" else "push"
        assert "err=notify_changed" in await save(old, deliver_summary=other)
        assert held()[:2] == (False, "off")
        page = (await b.http.get(N + "?err=notify_changed")).text
        assert "changed in another place after this page was" in page
        old = await _form(b, N, action="summary_save")
        assert "ok=" in await save(old, summary_every="weekly")
        assert "err=summary_changed" in await save(old, summary_every="daily")
        assert held()[2] == "weekly"
    finally:
        await b.aclose()

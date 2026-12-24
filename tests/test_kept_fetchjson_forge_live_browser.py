from __future__ import annotations

import json
from collections.abc import Iterator
from urllib.parse import parse_qs, urlsplit

import pytest

from .test_kept_feedback_2_browser import KitServer, chrome, kit, tab
from .waits import open_page, poll

pytest.importorskip("playwright")

__all__ = ["chrome", "kit"]

SIGNED_OUT = {"ok": False, "error": "unauthenticated"}


@pytest.fixture
def plain(chrome, kit: KitServer) -> Iterator:
    url = kit.add_page("plain", "<p>page</p>")
    with tab(chrome, kit) as (page, errors):
        open_page(page, url + "?tab=2&q=a%26b")
        yield page
        assert errors == []


def refuse(page) -> None:
    page.route("**/kept-api", lambda r: r.fulfill(status=401, json=SIGNED_OUT))


def test_sign_in_from_the_signed_out_note_comes_back_to_the_same_page_and_query(plain) -> None:
    refuse(plain)
    plain.evaluate("fetch('/kept-api').then(() => null)")
    link = plain.locator(".session-toast a", has_text="Sign in")
    link.wait_for(timeout=5000)
    back = parse_qs(urlsplit(link.get_attribute("href")).query)["next"]
    assert back == ["/kept/plain?tab=2&q=a%26b"]


def test_a_request_whose_caller_shows_the_words_puts_up_no_page_wide_note(plain) -> None:
    refuse(plain)
    said = plain.evaluate("window.MtgFetch.answer('/kept-api').then(d => d.message)")
    assert said
    assert plain.locator(".session-toast").count() == 0
    plain.evaluate("fetch('/kept-api').then(() => null)")
    plain.locator(".session-toast").wait_for(timeout=5000)


def test_a_plain_fetch_that_followed_a_redirect_to_the_sign_in_side_counts_as_signed_out(plain) -> None:
    plain.context.clear_cookies()
    landed = plain.evaluate("fetch('/kept-gone').then(r => [r.redirected, r.status])")
    assert landed == [True, 200]
    plain.locator(".session-toast a", has_text="Sign in").wait_for(timeout=5000)


def test_a_request_with_no_answer_never_shows_the_browsers_own_words(plain) -> None:
    plain.route("**/kept-api", lambda r: r.abort())
    raw, got = plain.evaluate(
        "Promise.all([fetch('/kept-api', {redirect: 'manual'}).catch(e => e.message),"
        " window.MtgFetch.answer('/kept-api', {what: 'the card was not added'})])"
    )
    assert raw and raw not in got["message"]
    assert got["message"] == "No connection; the card was not added."
    assert got["noConnection"] is True


def test_a_request_its_own_script_aborts_is_rejected_not_answered(plain) -> None:
    plain.route("**/kept-api", lambda r: None)
    outcome = plain.evaluate("""() => {
      const c = new AbortController();
      const p = window.MtgFetch.answer('/kept-api', {signal: c.signal})
        .then(d => 'answered ' + d.message, e => e.name);
      c.abort();
      return p;
    }""")
    assert outcome == "AbortError"


@pytest.mark.parametrize(
    ("answer", "links"),
    [
        ({"ok": False, "error": "signed_out"}, ["Sign in"]),
        ({"ok": False, "status": 401}, ["Sign in"]),
        ({"ok": False, "error": "server", "message": "The gateway broke."}, []),
        ({"ok": False, "noConnection": True}, []),
    ],
    ids=["signed-out", "status-401", "server", "no-connection"],
)
def test_only_a_signed_out_problem_brings_a_sign_in_button(plain, answer, links) -> None:
    got = plain.evaluate("a => window.MtgFetch.problem(a).actions.map(n => n.textContent)", answer)
    assert got == links


def test_pressing_a_busy_button_again_does_nothing(plain) -> None:
    got = plain.evaluate("""() => {
      const b = document.createElement('button');
      document.body.appendChild(b);
      let runs = 0;
      const finish = [];
      const work = () => { runs += 1; return new Promise(done => finish.push(done)); };
      const first = window.MtgFetch.press(b, work);
      const second = window.MtgFetch.press(b, work);
      finish.forEach(done => done());
      return first.then(() => {
        window.MtgFetch.press(b, work);
        return [second === null, runs];
      });
    }""")
    assert got == [True, 2]


KEEP_ME = """(() => {
  const real = window.fetch;
  window.__looks = [];
  window.__looked = 0;
  window.fetch = function (input, init) {
    const p = real.call(this, input, init);
    if (String(input) === '/api/v1/me') {
      const counted = () => setTimeout(() => { window.__looked += 1; }, 0);
      p.then(r => window.__looks.push(r), () => {}).finally(counted);
    }
    return p;
  };
})();"""


@pytest.fixture
def looking(chrome, kit: KitServer) -> Iterator:
    url = kit.add_page("looking", "<p>page</p>")
    with tab(chrome, kit) as (page, errors):
        page.add_init_script(KEEP_ME)
        open_page(page, url)
        page.route("**/kept-api", lambda r: r.abort())
        yield page
        assert errors == []


def send(page, method: str) -> None:
    before = page.evaluate("window.__looked")
    page.evaluate("m => fetch('/kept-api', {method: m}).catch(() => null)", method)
    page.wait_for_function("n => window.__looked > n", arg=before, timeout=5000)


def test_the_look_at_the_gateway_lets_its_unread_body_go(looking) -> None:
    send(looking, "GET")
    assert looking.evaluate("window.__looks.map(r => [r.status, r.bodyUsed])") == [[200, True]]


def test_a_read_that_got_no_answer_says_nothing_and_a_change_says_no_connection(looking) -> None:
    looking.route("**/api/v1/me", lambda r: r.abort())
    send(looking, "GET")
    assert looking.locator(".offline-toast").count() == 0
    send(looking, "POST")
    looking.locator(".offline-toast").wait_for(timeout=5000)


PICK = (
    "<div class='field filepick'><label class='filebtn'><input id='file' type='file' data-fill='text' "
    "data-kind='kind'><span class='btn'>Choose a file</span></label><span class='fname'></span></div>"
    "<select id='kind'><option value='list'>List</option><option value='csv'>CSV</option>"
    "<option value='json'>JSON</option></select><textarea id='text'></textarea>"
)


@pytest.fixture
def picker(chrome, kit: KitServer) -> Iterator:
    url = kit.add_page("pick", PICK, head="<script src='/static/filepick.js' defer></script>")
    with tab(chrome, kit) as (page, errors):
        open_page(page, url)
        yield page
        assert errors == []


def choose(page, name: str, data: bytes) -> None:
    page.set_input_files("#file", files=[{"name": name, "mimeType": "text/plain", "buffer": data}])


def test_a_file_that_cannot_be_taken_is_said_in_the_field_itself_never_in_an_alert_box(picker) -> None:
    boxes: list[str] = []
    picker.on("dialog", lambda d: (boxes.append(d.message), d.dismiss()))
    choose(picker, "big.txt", b"x" * 4_000_001)
    said = picker.locator(".filepick .fname[role=alert]")
    said.wait_for(timeout=5000)
    assert "larger than 4 MB" in said.inner_text()
    assert picker.input_value("#text") == ""
    assert boxes == []


@pytest.mark.parametrize(("name", "kind"), [("a.CSV", "csv"), ("a.json", "json"), ("a.txt", "list")])
def test_the_kind_list_follows_the_chosen_files_extension(picker, name: str, kind: str) -> None:
    picker.evaluate("k => { document.getElementById('kind').value = k; }", "csv" if kind != "csv" else "json")
    choose(picker, name, b"1 Sol Ring")
    picker.wait_for_function("() => document.getElementById('text').value === '1 Sol Ring'")
    assert picker.input_value("#kind") == kind


def card(step: str, extra: str = "Fifteen seconds so far") -> str:
    return f"<h2>Forge</h2><p class='step'>{step}</p> and <p class='so-far'>{extra}</p>"


LIVE_CARD = (
    "<section id='rv-progress' data-forge-live aria-live='polite' data-report-id='r1'>"
    f"{card('Game 1 of 3')}</section>"
)


class Forge:
    def __init__(self) -> None:
        self.asked = 0
        self.step = "Game 1 of 3"
        self.extra = "Fifteen seconds so far"

    def answer(self, route) -> None:
        self.asked += 1
        fresh = (
            "<section id='rv-progress' data-forge-live aria-live='polite' data-report-id='r1'>"
            f"{card(self.step, self.extra)}</section>"
        )
        route.fulfill(body=json.dumps({"ok": True, "progress_html": fresh}), content_type="application/json")


@pytest.fixture
def forge(chrome, kit: KitServer) -> Iterator:
    url = kit.add_page("forge", LIVE_CARD, head="<script src='/static/forge-live.js' defer></script>")
    with tab(chrome, kit) as (page, errors):
        fake = Forge()
        page.route("**/api/v1/reports/r1/forge", fake.answer)
        page.clock.install()
        open_page(page, url, idle=False)
        yield page, fake
        assert errors == []


def next_poll(page, fake: Forge, ms: int) -> None:
    before = fake.asked
    with page.expect_response("**/api/v1/reports/r1/forge", timeout=5000):
        page.clock.run_for(ms)
    assert fake.asked == before + 1


def test_a_finished_game_shows_within_eight_seconds_with_forge_asked_every_three(forge) -> None:
    page, fake = forge
    gateway_asks_forge_ms = 3000
    fake.step = "Game 2 of 3"
    next_poll(page, fake, 8000 - gateway_asks_forge_ms)
    page.locator(".step", has_text="Game 2 of 3").wait_for(timeout=5000)


WATCH = """() => {
  window.__seen = [];
  new MutationObserver(ms => ms.forEach(m => {
    const at = m.target.nodeType === 1 ? m.target : m.target.parentElement;
    window.__seen.push(at.className || at.id);
  })).observe(document.getElementById('rv-progress'), {childList: true, subtree: true, characterData: true});
}"""


def test_a_poll_touches_only_what_changed_so_the_live_region_says_only_the_news(forge) -> None:
    page, fake = forge
    page.evaluate(WATCH)
    next_poll(page, fake, 5000)
    fake.step = "Game 2 of 3"
    next_poll(page, fake, 5000)
    page.locator(".step", has_text="Game 2 of 3").wait_for(timeout=5000)
    assert page.evaluate("window.__seen") == ["step"]


HIDE = """hidden => {
  Object.defineProperty(document, 'hidden', {configurable: true, get: () => hidden});
  document.dispatchEvent(new Event('visibilitychange'));
}"""


def test_a_hidden_tab_asks_nothing_and_asks_again_once_shown(forge) -> None:
    page, fake = forge
    page.evaluate(HIDE, True)
    page.clock.run_for(60_000)
    poll(page, lambda: page.evaluate("document.hidden"))
    assert fake.asked == 0
    page.evaluate(HIDE, False)
    next_poll(page, fake, 5000)

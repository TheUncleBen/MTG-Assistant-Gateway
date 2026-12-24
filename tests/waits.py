from __future__ import annotations

SETTLED_JS = (
    "() => !document.querySelector('.mtgbox-scrim:not(.in):not(.out)')"
    " && document.getAnimations().every(a => a.playState !== 'running'"
    " || !a.effect || a.effect.getComputedTiming().iterations === Infinity)"
)

QUIET_JS = (
    "() => !(window.MtgLayers && window.MtgLayers.backPending())"
    " && !document.querySelector('.mtgbox-scrim.out')"
    " && document.getAnimations().every(a => a.playState !== 'running'"
    " || !a.effect || a.effect.getComputedTiming().iterations === Infinity)"
)


def settled(page, timeout: float = 5000, scripts: bool = True) -> None:
    if scripts:
        page.wait_for_function(SETTLED_JS, timeout=timeout)
    else:
        poll(page, lambda: page.evaluate(SETTLED_JS), timeout=timeout)


def quiet(page, timeout: float = 5000) -> None:
    page.wait_for_function(QUIET_JS, timeout=timeout)


READY_JS = """() => {
  const probe = document.createElement('div');
  probe.innerHTML = '<noscript><b></b></noscript>';
  const scripts = probe.firstChild.children.length === 0;
  return document.readyState === 'complete'
    && !document.querySelector('[data-late]')
    && [...document.querySelectorAll('link[rel=stylesheet]')].every(l => l.sheet)
    && (!scripts || !document.documentElement.classList.contains('preload'));
}"""

PAGE_MS = 30_000


def page_ready(page, *, timeout: float = PAGE_MS, idle: bool = False) -> None:
    import time

    from playwright.sync_api import Error

    end = time.monotonic() + timeout / 1000

    def left() -> float:
        return max(1.0, (end - time.monotonic()) * 1000)

    def ready() -> bool:
        try:
            return bool(page.evaluate(READY_JS))
        except Error as exc:
            text = str(exc)
            if "context was destroyed" in text or "navigat" in text.lower():
                page.wait_for_load_state("load", timeout=left())
                return False
            raise

    page.wait_for_load_state("load", timeout=left())
    poll(page, ready, timeout=left())
    if idle:
        page.wait_for_load_state("networkidle", timeout=left())


def _final_document(page, go):
    docs = []

    def seen(resp) -> None:
        try:
            if resp.frame == page.main_frame and resp.request.is_navigation_request():
                docs.append(resp)
        except Exception:
            pass

    page.on("response", seen)
    try:
        first = go()
    finally:
        page.remove_listener("response", seen)
    return docs[-1] if docs else first


def open_page(page, url: str, *, timeout: float = PAGE_MS, idle: bool = True, **goto_kw):
    goto_kw.pop("wait_until", None)

    def go():
        r = page.goto(url, wait_until="load", timeout=timeout, **goto_kw)
        page_ready(page, timeout=timeout, idle=idle)
        return r

    return _final_document(page, go)


def reload_page(page, *, timeout: float = PAGE_MS, idle: bool = True, **kw):
    kw.pop("wait_until", None)

    def go():
        r = page.reload(wait_until="load", timeout=timeout, **kw)
        page_ready(page, timeout=timeout, idle=idle)
        return r

    return _final_document(page, go)


def back_page(page, *, timeout: float = PAGE_MS, idle: bool = True, **kw):
    kw.pop("wait_until", None)

    def go():
        r = page.go_back(wait_until="load", timeout=timeout, **kw)
        page_ready(page, timeout=timeout, idle=idle)
        return r

    return _final_document(page, go)


def expect(*args, **kwargs):
    from playwright.sync_api import expect as _expect

    return _expect(*args, **kwargs)


def frame(page) -> None:
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(() => r())))")


LIFT_WATCH = (
    "() => { window.__lifted = false; document.addEventListener('pointerup',"
    " () => { window.__lifted = true; }, {once: true, capture: true}); }"
)


def lifted(page, timeout: float = 5000) -> None:
    page.wait_for_function("() => window.__lifted === true", timeout=timeout)


def form_aged(page, timeout: float = 5000) -> None:
    from mtg_gateway.clickguard import MIN_FORM_AGE

    page.wait_for_function(
        "(ms) => { const s = [...document.querySelectorAll('input[name=shown]')];"
        " return s.length > 0 && s.every(i => Date.now() - parseInt(i.value, 10) >= ms); }",
        arg=MIN_FORM_AGE * 1000,
        timeout=timeout,
    )


def bell_read(page, timeout: float = 5000) -> None:
    page.evaluate("() => new Promise(r => requestIdleCallback(() => r(), {timeout: 2000}))")
    page.wait_for_function(
        "() => { try { const k = JSON.parse(sessionStorage.getItem('mtg-bell') || 'null');"
        " return !!k && Date.now() - k.at < 60000; } catch (e) { return false; } }",
        timeout=timeout,
    )


def poll(page, check, timeout: float = 5000, every: float = 25) -> None:
    import time

    end = time.monotonic() + timeout / 1000
    while not check():
        if time.monotonic() >= end:
            raise AssertionError(f"not true within {timeout} ms: {check}")
        page.wait_for_timeout(every)


SCROLL_WATCH = (
    "() => { window.__scrolled = false; document.addEventListener('scrollend',"
    " () => { window.__scrolled = true; }, {once: true, capture: true}); }"
)


def scrolled(page, timeout: float = 5000) -> None:
    page.wait_for_function("() => window.__scrolled === true", timeout=timeout)
    frame(page)


STILL_JS = """() => {
  const probe = document.createElement('div');
  probe.innerHTML = '<noscript><b></b></noscript>';
  if (probe.firstChild.children.length) return;
  return new Promise((done, fail) => {
    const all = {attributes: true, childList: true, characterData: true, subtree: true};
    let calm = 0, left = 90;
    const watch = new MutationObserver(() => { calm = 0; });
    watch.observe(document, all);
    const next = () => {
      if (++calm <= 3 && --left > 0) return requestAnimationFrame(next);
      watch.disconnect();
      if (calm > 3) done(); else fail(new Error('the page was still changing after 90 frames'));
    };
    requestAnimationFrame(next);
  });
}"""


def sized(js: str) -> str:
    js = js.strip()
    change = js if "=>" in js.split("\n", 1)[0] else f"() => {{ {js}; }}"
    return f"async (given) => {{ await ({change})(given); await ({STILL_JS})(); }}"


def still(page) -> None:
    page.evaluate(STILL_JS)


def styled(page, css: str) -> None:
    page.add_style_tag(content=css)
    still(page)


def resize(page, size: dict[str, int]) -> None:
    page.set_viewport_size(size)
    still(page)


def redrawn(page) -> None:
    frame(page)
    settled(page)


def history_step(page, js: str = "() => history.forward()") -> None:
    page.evaluate(
        "() => { if (!window.__popWatch) { window.__popWatch = true;"
        " addEventListener('popstate', () => { window.__popCount++; }); } window.__popCount = 0; }"
    )
    page.evaluate(js)
    page.wait_for_function("() => window.__popCount >= 1")
    quiet(page)


SIDEWAYS_JS = "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"


def sideways(page) -> int:
    settled(page, scripts=False)
    return page.evaluate(SIDEWAYS_JS)
